#!/usr/bin/env python3
"""抖音竖屏短视频自动剪辑流水线。

用法:
    python scripts/build_videos.py --spec spec.json

流程: 读 spec.json -> edge-tts 配音 -> 按配音时长切素材镜头 ->
      拼字幕(ASS) -> 可选混 BGM -> output/<name>.mp4
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

try:
    import edge_tts
except ImportError:  # pragma: no cover
    print("缺少依赖 edge-tts，请先运行: pip install -r requirements.txt", file=sys.stderr)
    raise SystemExit(1)

WIDTH, HEIGHT, FPS = 1080, 1920, 30
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
IMAGE_MOTIONS = ("in", "out", "left", "right", "none")


def find_tool(name: str, env_name: str) -> str:
    explicit = os.environ.get(env_name)
    if explicit:
        return explicit
    found = shutil.which(name)
    if found:
        return found
    raise SystemExit(
        f"找不到 {name}：请安装 FFmpeg 并加入 PATH，或设置环境变量 {env_name}"
    )


FFMPEG = find_tool("ffmpeg", "FFMPEG")
FFPROBE = find_tool("ffprobe", "FFPROBE")


def run(args, cwd=None) -> bytes:
    proc = subprocess.run(
        [str(a) for a in args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=cwd,
    )
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace")[-3000:]
        raise RuntimeError("命令执行失败:\n" + " ".join(map(str, args)) + "\n" + tail)
    return proc.stdout


def probe_duration(path) -> float:
    out = run([FFPROBE, "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path])
    return float(out.decode().strip())


def prepare_image(src: Path, out_png: Path, fit, background: str = "#FFFFFF") -> str:
    """把任意图片整理成 1080x1920 的定格画布，返回实际使用的 fit。

    fit="cover"   铺满裁切（适合照片/视频截图）
    fit="contain" 完整放入并居中，两侧/上下留背景色（适合透明产品抠图）
    有透明通道的图片，未指定 fit 时自动用 contain。
    """
    from PIL import Image, ImageColor, ImageOps
    try:
        im = ImageOps.exif_transpose(Image.open(src))
        im.load()
    except Exception as exc:
        raise SystemExit(f"图片打不开: {src}: {exc}")
    has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    if not fit:
        fit = "contain" if has_alpha else "cover"
    if fit == "cover":
        out = ImageOps.fit(im.convert("RGB"), (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    elif fit == "contain":
        try:
            bg = ImageColor.getrgb(background)[:3]
        except ValueError:
            raise SystemExit(f"background 不是合法颜色值: {background!r}（可用 #FFFFFF 或 white）")
        out = Image.new("RGB", (WIDTH, HEIGHT), bg)
        im = im.convert("RGBA")
        im.thumbnail((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
        out.paste(im, ((WIDTH - im.width) // 2, (HEIGHT - im.height) // 2), im)
    else:
        raise SystemExit(f"fit 只能是 cover 或 contain，现在是 {fit!r}")
    out.save(out_png)
    return fit


def build_image_clip(src: Path, dur: float, out_path: Path, *, motion: str = "in",
                     fit=None, background: str = "#FFFFFF") -> str:
    """用一张图片生成带缓慢运镜的竖屏镜头（zoompan）。返回实际使用的 fit。"""
    if motion not in IMAGE_MOTIONS:
        raise SystemExit(f"motion 只能是 {' / '.join(IMAGE_MOTIONS)}，现在是 {motion!r}")
    still = out_path.with_name(out_path.stem + "_still.png")
    used_fit = prepare_image(src, still, fit, background)
    n = max(1, round(dur * FPS))
    den = max(1, n - 1)
    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"
    if motion == "in":
        z, x, y = f"1+0.08*on/{den}", cx, cy
    elif motion == "out":
        z, x, y = f"1.08-0.08*on/{den}", cx, cy
    elif motion == "right":
        z, x, y = "1.08", f"(iw-iw/zoom)*on/{den}", cy
    elif motion == "left":
        z, x, y = "1.08", f"(iw-iw/zoom)*(1-on/{den})", cy
    else:
        z, x, y = "1", cx, cy
    vf = (
        f"zoompan=z='{z}':x='{x}':y='{y}':d={n}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        "setsar=1,format=yuv420p"
    )
    run([
        FFMPEG, "-v", "error", "-y", "-i", still, "-frames:v", str(n), "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
        "-r", str(FPS), out_path,
    ])
    return used_fit


def ass_time(t: float) -> str:
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return "%d:%02d:%05.2f" % (h, m, s)


def srt_time(t: float) -> str:
    ms = int(round(max(0.0, t) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return "%02d:%02d:%02d,%03d" % (h, m, s, ms)


def hex_to_ass_bgr(color: str) -> str:
    """把 #RRGGBB / #RGB 颜色转成 ASS 的 BBGGRR 片段。"""
    s = str(color).strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        raise SystemExit(f"brand.color 需要是 #RRGGBB 或 #RGB，现在是 {color!r}")
    try:
        r, g, b = (int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        raise SystemExit(f"brand.color 不是合法颜色值: {color!r}")
    return f"{b:02X}{g:02X}{r:02X}"


def build_srt(video: dict, slots, total: float, out_path: Path) -> None:
    """按和 ASS 一样的时间轴导出一份 SRT 字幕（方便拖进剪映二次编辑）。"""
    lines = []
    t = 0.0
    for i, (beat, slot) in enumerate(zip(video["beats"], slots), 1):
        end = total if i == len(slots) else t + slot
        text = str(beat["sub"]).replace("\r\n", "\n").replace("\r", "\n").strip()
        lines += [str(i), f"{srt_time(t)} --> {srt_time(end)}", text, ""]
        t += slot
    out_path.write_text("\n".join(lines), encoding="utf-8-sig")


async def synth_tts(text: str, voice: str, rate: str, mp3: Path) -> None:
    last = None
    for attempt in range(4):
        try:
            comm = edge_tts.Communicate(
                text, voice, rate=rate, receive_timeout=45, max_retries=2
            )
            await comm.save(str(mp3))
            return
        except Exception as exc:  # 网络抖动时重试
            last = exc
            print(f"  TTS 重试 {attempt + 1}/4: {type(exc).__name__}", flush=True)
            await asyncio.sleep(2)
    raise RuntimeError(f"TTS 生成失败: {last!r}")


def tts_cache_paths(base: Path, voice: str, rate: str, text: str):
    """同样的 音色+语速+文字 复用同一个配音文件，裂变多条时不用重复请求 TTS。"""
    key = hashlib.sha1((voice + "\n" + rate + "\n" + text).encode("utf-8")).hexdigest()[:20]
    cache_dir = base / "work" / "_tts_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / (key + ".mp3"), cache_dir / (key + ".wav")


async def get_tts_wav(base: Path, voice: str, rate: str, text: str) -> Path:
    """返回这句文字的 22050Hz 单声道 wav（带缓存，不存在就合成）。"""
    mp3, wav = tts_cache_paths(base, voice, rate, text)
    if not mp3.exists() or mp3.stat().st_size < 1000:
        await synth_tts(text, voice, rate, mp3)
    if not wav.exists() or wav.stat().st_mtime < mp3.stat().st_mtime:
        run([
            FFMPEG, "-v", "error", "-y", "-i", mp3,
            "-ar", "22050", "-ac", "1", "-c:a", "pcm_s16le", wav,
        ])
    return wav


def read_wav(path):
    with wave.open(str(path), "rb") as w:
        return w.getparams(), w.readframes(w.getnframes())


def build_ass(spec: dict, video: dict, durs, slots, total: float, out_path: Path,
              full_total: float | None = None) -> None:
    full_total = total if full_total is None else full_total
    tag = video.get("tag")
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        "PlayResX: 1080",
        "PlayResY: 1920",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        "Style: Default,Microsoft YaHei,74,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,5,1,2,60,60,330,1",
        "Style: Tag,Microsoft YaHei,42,&H0000D7FF,&H000000FF,&H00000000,&H00000000,-1,0,0,0,100,100,4,0,1,3,0,8,40,40,110,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if tag:
        lines.append(
            "Dialogue: 0,0:00:00.00,%s,Tag,,0,0,0,,%s" % (ass_time(full_total), tag)
        )
    brand = video.get("brand")
    if isinstance(brand, str):
        brand = {"text": brand}
    if brand and brand.get("text"):
        position = str(brand.get("position", "top_right")).lower().replace("_", "-")
        anchors = {
            "top-left": (7, 48, 44), "top-right": (9, 1032, 44),
            "bottom-left": (1, 48, 1680), "bottom-right": (3, 1032, 1680),
        }
        if position not in anchors:
            raise SystemExit(
                f"brand.position 只能是 {' / '.join(anchors)}，现在是 {position!r}"
            )
        an, px, py = anchors[position]
        size = int(brand.get("size", 44))
        opacity = max(0.0, min(1.0, float(brand.get("opacity", 0.85))))
        alpha = "%02X" % round((1.0 - opacity) * 255)
        bgr = hex_to_ass_bgr(brand.get("color", "#FFFFFF"))
        text = str(brand["text"]).replace("\n", "\\N")
        lines.append(
            "Dialogue: 1,%s,%s,Default,,0,0,0,,{\\an%d\\pos(%d,%d)\\fs%d\\bord3\\shad1"
            "\\c&H%s&\\alpha&H%s&\\fad(120,120)}%s"
            % (ass_time(0), ass_time(full_total), an, px, py, size, bgr, alpha, text)
        )
    t = 0.0
    for i, beat in enumerate(video["beats"]):
        end = total if i == len(video["beats"]) - 1 else t + slots[i]
        text = beat["sub"].replace("\n", "\\N")
        lines.append(
            "Dialogue: 0,%s,%s,Default,,0,0,0,,{\\fad(120,80)}%s"
            % (ass_time(t), ass_time(end), text)
        )
        t += slots[i]
    out_path.write_text("\n".join(lines), encoding="utf-8-sig")


async def build_video(spec: dict, video: dict, base: Path) -> Path:
    name = video["name"]
    work = base / "work" / name
    work.mkdir(parents=True, exist_ok=True)
    (base / "output").mkdir(parents=True, exist_ok=True)

    tts_cfg = spec.get("tts", {})
    voice = tts_cfg.get("voice", "zh-CN-XiaoxiaoNeural")
    rate = tts_cfg.get("rate", "+6%")
    gap = float(tts_cfg.get("gap", 0.18))
    tail = float(tts_cfg.get("tail", 0.5))
    crop = video.get("crop", spec.get("crop"))

    beats = video["beats"]
    sources = video.get("sources", {})
    if not beats:
        raise SystemExit(f"{name}: beats 不能为空")

    # 片尾封面（可选）：在正片结束后追加一张封面/结束卡
    end_cfg = video.get("end_card")
    end_dur = 0.0
    if end_cfg:
        if isinstance(end_cfg, str):
            end_cfg = {"image": end_cfg}
        if not end_cfg.get("image"):
            raise SystemExit(f"{name}: end_card 需要 image 字段")
        end_dur = float(end_cfg.get("duration", 2.0))
        if end_dur <= 0:
            raise SystemExit(f"{name}: end_card.duration 必须大于 0")

    # 1) 配音
    wavs, durs = [], []
    for i, beat in enumerate(beats, 1):
        print(f"[{name}] TTS {i}/{len(beats)}: {beat['say'][:24]}...", flush=True)
        wav = await get_tts_wav(base, voice, rate, beat["say"])
        wavs.append(wav)
        durs.append(probe_duration(wav))

    slots = [d + (tail if i == len(durs) - 1 else gap) for i, d in enumerate(durs)]
    speech_total = round(sum(slots), 3)
    total = round(speech_total + end_dur, 3)
    if end_dur:
        print(
            f"[{name}] 总时长约 {total:.2f}s（正片 {speech_total:.2f}s + 片尾封面 {end_dur:.2f}s），共 {len(beats)} 个分镜",
            flush=True,
        )
    else:
        print(f"[{name}] 总时长约 {total:.2f}s，共 {len(beats)} 个分镜", flush=True)

    # 2) 拼旁白 wav（句间留静音）
    params0, _ = read_wav(wavs[0])
    if params0.nchannels != 1 or params0.sampwidth != 2:
        raise RuntimeError("TTS 输出格式异常（需要 16bit 单声道 wav）")
    sr = params0.framerate

    def silence(sec):
        return b"\x00\x00" * int(round(sec * sr))

    narration = work / "narration.wav"
    with wave.open(str(narration), "wb") as outw:
        outw.setnchannels(1)
        outw.setsampwidth(2)
        outw.setframerate(sr)
        for i, w in enumerate(wavs):
            _, frames = read_wav(w)
            outw.writeframes(frames)
            outw.writeframes(silence(tail if i == len(wavs) - 1 else gap))
        if end_dur > 0:
            outw.writeframes(silence(end_dur))

    # 3) 切镜头
    src_dur_cache: dict[str, float] = {}
    clips = []
    for i, (beat, slot) in enumerate(zip(beats, slots), 1):
        key = beat.get("source") or beat.get("src")
        if key not in sources:
            raise SystemExit(f"{name}: beat {i} 的 source={key!r} 不在 sources 里")
        src = (base / sources[key]).resolve()
        if not src.exists():
            raise SystemExit(f"素材不存在: {src}")
        clip = work / f"clip_{i:02d}.mp4"

        # 图片素材：生成缓慢运镜的镜头（图生视频）
        if src.suffix.lower() in IMAGE_EXTS:
            motion = beat.get("motion", video.get("image_motion", "in"))
            fit = beat.get("fit", video.get("image_fit"))
            background = beat.get("background", video.get("image_background", "#FFFFFF"))
            used_fit = build_image_clip(
                src, slot, clip, motion=motion, fit=fit, background=background
            )
            clips.append(clip)
            print(
                f"[{name}] image clip {i}: {src.name} motion={motion} fit={used_fit} +{slot:.2f}s",
                flush=True,
            )
            continue

        skey = str(src)
        if skey not in src_dur_cache:
            src_dur_cache[skey] = probe_duration(src)
        sd = src_dur_cache[skey]
        start = float(beat.get("start", 0))
        dur = slot
        if dur > sd:
            raise SystemExit(f"素材 {src.name} 太短（{sd:.1f}s），不够放这一句（需要 {dur:.1f}s）")
        if start + dur > sd - 0.02:
            start = max(0.0, sd - dur - 0.02)

        vf = []
        if crop:
            vf.append("crop=" + crop)
        vf += [f"scale={WIDTH}:{HEIGHT}:flags=lanczos", f"fps={FPS}", "setsar=1"]
        run([
            FFMPEG, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", src,
            "-an", "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "veryfast",
            "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS), clip,
        ])
        clips.append(clip)
        print(f"[{name}] clip {i}: {src.name} @ {start:.2f}s +{dur:.2f}s", flush=True)

    if end_cfg:
        end_img = (base / end_cfg["image"]).resolve()
        if not end_img.exists():
            raise SystemExit(f"{name}: 片尾封面不存在: {end_img}")
        end_clip = work / "clip_end.mp4"
        end_motion = end_cfg.get("motion", "none")
        used_fit = build_image_clip(
            end_img, end_dur, end_clip, motion=end_motion,
            fit=end_cfg.get("fit"), background=end_cfg.get("background", "#FFFFFF"),
        )
        clips.append(end_clip)
        print(
            f"[{name}] end_card: {end_img.name} motion={end_motion} fit={used_fit} +{end_dur:.2f}s",
            flush=True,
        )

    # 4) concat + 字幕
    concat_list = work / "concat.txt"
    concat_list.write_text(
        "".join("file '%s'\n" % str(c).replace("\\", "/") for c in clips), encoding="utf-8"
    )
    base_video = work / "base_video.mp4"
    run([FFMPEG, "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", concat_list, "-c", "copy", base_video])

    subs = work / "subs.ass"
    # 片尾封面通常自带设计文字：tag / brand 默认只显示到正片结束，避免叠在封面上。
    # 需要延伸到片尾的话，在 end_card 里写 "keep_overlays": true。
    overlay_total = total if (end_cfg and end_cfg.get("keep_overlays")) else speech_total
    build_ass(spec, video, durs, slots, speech_total, subs, full_total=overlay_total)

    srt_path = base / "output" / f"{name}.srt"
    build_srt(video, slots, speech_total, srt_path)
    print(f"[{name}] 字幕 -> {srt_path}", flush=True)

    # 5) 终混（可选 BGM）
    bgm = video.get("bgm")
    bgm_path = base / bgm["file"] if bgm and bgm.get("file") else None
    outmp4 = base / "output" / f"{name}.mp4"

    if bgm_path and bgm_path.exists():
        bgm_vol = float(bgm.get("volume", 0.12))
        bgm_off = float(bgm.get("offset", 0))
        fade_in = max(0.0, float(bgm.get("fade_in", 0.6)))
        fade_out = max(0.0, float(bgm.get("fade_out", 1.0)))
        bgm_filters = [f"volume={bgm_vol:.3f}"]
        if fade_in > 0:
            bgm_filters.append(f"afade=t=in:st=0:d={fade_in:.2f}")
        if fade_out > 0:
            fade_out = min(fade_out, total)
            bgm_filters.append(f"afade=t=out:st={max(0.0, total - fade_out):.2f}:d={fade_out:.2f}")
        print(
            f"[{name}] BGM: volume={bgm_vol:.3f} fade_in={fade_in:.2f}s fade_out={fade_out:.2f}s",
            flush=True,
        )
        bgm_chain = "[2:a]" + ",".join(bgm_filters) + "[bgm]"
        fc = (
            "[0:v]ass=subs.ass[v];"
            "[1:a]volume=1.0[voice];"
            + bgm_chain
            + ";[voice][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[a]"
        )
        run([
            FFMPEG, "-v", "error", "-y", "-i", base_video, "-i", narration,
            "-ss", f"{bgm_off:.2f}", "-t", f"{total:.3f}", "-i", bgm_path,
            "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest", outmp4,
        ], cwd=work)
    else:
        if bgm:
            print(f"[{name}] 提示：BGM 文件不存在，跳过混音: {bgm_path}", flush=True)
        fc = "[0:v]ass=subs.ass[v];[1:a]anull[a]"
        run([
            FFMPEG, "-v", "error", "-y", "-i", base_video, "-i", narration,
            "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest", outmp4,
        ], cwd=work)

    print(f"[{name}] 完成 -> {outmp4} ({probe_duration(outmp4):.2f}s)", flush=True)
    return outmp4


async def amain(spec_path: Path) -> None:
    spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    base = spec_path.resolve().parent
    videos = spec.get("videos") or []
    if not videos:
        raise SystemExit("spec.json 里没有 videos")
    for video in videos:
        await build_video(spec, video, base)
    print("全部完成。")


def main() -> None:
    parser = argparse.ArgumentParser(description="抖音竖屏短视频自动剪辑流水线")
    parser.add_argument("--spec", default="spec.json", help="配置文件路径（默认 spec.json）")
    args = parser.parse_args()
    spec_path = Path(args.spec)
    if not spec_path.exists():
        raise SystemExit(f"找不到配置文件: {spec_path}")
    try:
        asyncio.run(amain(spec_path))
    except RuntimeError as exc:
        print(f"出错了：{exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
