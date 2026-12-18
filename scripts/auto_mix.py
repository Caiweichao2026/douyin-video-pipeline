#!/usr/bin/env python3
"""按标签智能配镜头的批量裂变器（build_videos.py 的上层封装）。

用法:
    python scripts/auto_mix.py --config mix.json

输入一份 mix.json（示例见 mix.example.json）：
- materials: 素材（{标签: 路径/文件夹} 或 文件夹；文件夹里的子文件夹名 = 标签）
- hooks: 钩子库（每条从里面抽一个）
- body: 正文句子（每句带 tag），按原顺序使用
- cta: 结尾句
- count / seed: 要几条、随机种子（同样 seed 结果可复现）

每条视频的镜头只会从「文案标签 = 素材标签」的候选镜头里抽；同一条内尽量
不重复同一个镜头块，并尽量避开连续同一素材。标签找不到时默认退回任意镜头
并打印警告（可用 "strict_tags": true 改成报错）。
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import random
import re
import subprocess
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_videos as bv  # noqa: E402

VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".ts", ".avi"}


@dataclass
class Shot:
    file: Path
    tag: str
    start: float = 0.0
    end: float = 0.0
    image: bool = False

    @property
    def uid(self) -> str:
        return f"{self.tag}|{self.file}|{self.start:.3f}|{self.end:.3f}"

    def short(self) -> str:
        if self.image:
            return f"{self.file.name}（图片）"
        return f"{self.file.name}@{self.start:.2f}s"


def norm_beat(x, default_tag: str) -> dict:
    if isinstance(x, str):
        return {"say": x, "sub": x, "tag": default_tag}
    if not isinstance(x, dict):
        raise SystemExit(f"beat 只能是字符串或对象：{x!r}")
    b = dict(x)
    if not str(b.get("say", "")).strip():
        raise SystemExit(f"beat 缺少 say：{x!r}")
    b.setdefault("sub", b["say"])
    b.setdefault("tag", default_tag)
    return b


def media_files(target: Path):
    if target.is_file():
        return [target]
    return sorted(
        p for p in target.rglob("*")
        if p.is_file() and p.suffix.lower() in (bv.IMAGE_EXTS | VIDEO_EXTS)
    )


def detect_cuts(path: Path, threshold: float) -> list[float]:
    """用 FFmpeg 的场景切换检测取出镜头切点（内部切点，不含 0 和结尾）。"""
    cmd = [
        bv.FFMPEG, "-hide_banner", "-nostats", "-i", str(path), "-an",
        "-vf", f"select='gt(scene,{threshold})',showinfo", "-f", "null", "-",
    ]
    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if p.returncode != 0:
        tail = p.stderr.decode("utf-8", "replace")[-800:]
        raise SystemExit(f"镜头检测失败 {path.name}: {tail}")
    dur = bv.probe_duration(path)
    cuts = []
    for line in p.stderr.decode("utf-8", "replace").splitlines():
        if "pts_time:" in line:
            m = re.search(r"pts_time:([0-9.]+)", line)
            if m:
                t = float(m.group(1))
                if 0.05 < t < dur - 0.05:
                    cuts.append(t)
    return sorted(set(round(t, 3) for t in cuts))


def load_pools(materials, base: Path, threshold: float, min_shot: float):
    """扫描素材，返回 {标签: [Shot]}。"""
    entries = []
    if isinstance(materials, str):
        root = (base / materials).resolve()
        if not root.exists():
            raise SystemExit(f"素材路径不存在: {root}")
        if root.is_file():
            entries.append(("any", root))
        else:
            # 子文件夹名 = 标签；根目录散文件 = any
            for child in sorted(root.iterdir()):
                if child.is_dir():
                    for f in media_files(child):
                        entries.append((child.name, f))
                elif child.is_file() and child.suffix.lower() in (bv.IMAGE_EXTS | VIDEO_EXTS):
                    entries.append(("any", child))
    elif isinstance(materials, dict):
        for tag, val in materials.items():
            paths = val if isinstance(val, list) else [val]
            for p in paths:
                target = (base / p).resolve()
                if not target.exists():
                    raise SystemExit(f"素材路径不存在（标签 {tag}）: {target}")
                for f in media_files(target):
                    entries.append((str(tag), f))
    else:
        raise SystemExit("materials 需要是 文件夹路径 或 {标签: 路径/文件夹} 对象")

    pools = defaultdict(list)
    seen = set()
    for tag, f in entries:
        key = (tag, str(f.resolve()))
        if key in seen:
            continue
        seen.add(key)
        ext = f.suffix.lower()
        if ext in bv.IMAGE_EXTS:
            pools[tag].append(Shot(f, tag, image=True))
        elif ext in VIDEO_EXTS:
            cuts = [0.0] + detect_cuts(f, threshold) + [bv.probe_duration(f)]
            pieces = 0
            for a, b in zip(cuts, cuts[1:]):
                if b - a >= min_shot:
                    pools[tag].append(Shot(f, tag, round(a, 3), round(b, 3)))
                    pieces += 1
            if pieces == 0:
                d = bv.probe_duration(f)
                if d >= min_shot:
                    pools[tag].append(Shot(f, tag, 0.0, round(d, 3)))
                    pieces = 1
            print(f"[auto_mix] 拆镜头 {tag}/{f.name}: {len(cuts) - 1} 段 -> {pieces} 个可用块", flush=True)
        else:
            continue
    return dict(pools)


def hook_schedule(n: int, count: int, rng: random.Random) -> list[int]:
    """从 n 个钩子中抽 count 次；尽量每轮都用到不同钩子，并避免相邻重复。"""
    order, prev = [], None
    while len(order) < count:
        cyc = list(range(n))
        rng.shuffle(cyc)
        if n > 1 and cyc[0] == prev:
            cyc[0], cyc[-1] = cyc[-1], cyc[0]
        for j in cyc:
            if len(order) >= count:
                break
            order.append(j)
            prev = j
    return order


def pick_shot(pool, dur, rng, used, last_file, all_shots, strict, tag):
    """在标签池里挑一个能覆盖 dur 秒的镜头块；返回 (shot, 是否降级)。"""
    if tag != "any":
        pool = list(pool)
    else:
        pool = list(all_shots)
    eligible = [s for s in pool if s.image or (s.end - s.start) >= dur - 0.01]
    if not eligible:
        if strict and tag != "any":
            raise SystemExit(f"标签 {tag!r} 没有足够长的镜头块（需要 {dur:.2f}s）")
        all_eligible = [s for s in all_shots if s.image or (s.end - s.start) >= dur - 0.01]
        if not all_eligible:
            raise SystemExit(f"素材里没有任何一个镜头块够 {dur:.2f}s 长（标签 {tag}）")
        eligible = all_eligible
        fallback = True
    else:
        fallback = tag == "any" or bool(pool is all_shots)
    fresh = [s for s in eligible if s.uid not in used]
    choices = fresh or eligible
    different_file = [s for s in choices if s.file != last_file]
    if different_file:
        choices = different_file
    return rng.choice(choices), fallback


def rel(p: Path, base: Path) -> str:
    try:
        return str(p.resolve().relative_to(base.resolve())).replace("\\", "/")
    except ValueError:
        return str(p.resolve()).replace("\\", "/")


async def amain(cfg_path: Path, count_override=None, seed_override=None, dry_run=False):
    cfg = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    base = cfg_path.resolve().parent
    name = cfg.get("name")
    if not name:
        raise SystemExit("mix.json 缺少 name")
    count = int(count_override if count_override is not None else cfg.get("count", 5))
    if count < 1:
        raise SystemExit("count 需要 >=1")
    seed = int(seed_override if seed_override is not None else cfg.get("seed", 20261218))
    rng = random.Random(seed)
    strict = bool(cfg.get("strict_tags", False))

    hooks = [norm_beat(h, "hook") for h in (cfg.get("hooks") or [])]
    body = [norm_beat(b, "any") for b in (cfg.get("body") or [])]
    cta = norm_beat(cfg.get("cta"), "cta") if cfg.get("cta") else None
    if not hooks:
        raise SystemExit("mix.json 缺少 hooks")
    if not body:
        raise SystemExit("mix.json 缺少 body")

    tts = cfg.get("tts", {})
    voice = tts.get("voice", "zh-CN-XiaoxiaoNeural")
    rate = tts.get("rate", "+6%")
    gap = float(tts.get("gap", 0.18))
    tail = float(tts.get("tail", 0.5))

    threshold = float(cfg.get("scene_threshold", 0.32))
    min_shot = float(cfg.get("min_shot", 1.0))
    print(f"[auto_mix] 扫描素材（scene_threshold={threshold}, min_shot={min_shot}）...", flush=True)
    pools = load_pools(cfg.get("materials", ""), base, threshold, min_shot)
    if not pools:
        raise SystemExit("没有索引到任何素材（检查 materials 路径及扩展名）")
    all_shots = [s for shots in pools.values() for s in shots]
    print("[auto_mix] 标签与镜头块数: " + ", ".join(
        f"{k}={len(v)}" for k, v in sorted(pools.items(), key=lambda kv: str(kv[0]))
    ) + f"  | 合计 {len(all_shots)}", flush=True)

    # 给所有要念的句子量时长（TTS 有缓存，重复文案不会重新请求）
    texts = []
    for b in hooks + body + ([cta] if cta else []):
        if b["say"] not in texts:
            texts.append(b["say"])
    dur_map = {}
    for i, text in enumerate(texts, 1):
        wav = await bv.get_tts_wav(base, voice, rate, text)
        dur_map[text] = bv.probe_duration(wav)
        print(f"[auto_mix] TTS 计时 {i}/{len(texts)}: {dur_map[text]:.2f}s  {text[:26]}", flush=True)

    schedule = hook_schedule(len(hooks), count, rng)
    videos, manifest = [], []
    fallback_warned = set()
    for k in range(1, count + 1):
        h_idx = schedule[k - 1]
        hook = hooks[h_idx]
        body_for_variant = list(body)
        if cfg.get("shuffle_body"):
            rng.shuffle(body_for_variant)
        tpl_beats = [hook] + body_for_variant + ([cta] if cta else [])
        durs = [dur_map[b["say"]] for b in tpl_beats]
        slots = [d + (tail if j == len(durs) - 1 else gap) for j, d in enumerate(durs)]

        used, assignments, sources, out_beats = set(), [], {}, []
        last_file = None
        for j, (b, slot) in enumerate(zip(tpl_beats, slots), 1):
            tag = str(b.get("tag") or "any")
            shot, fellback = pick_shot(pools.get(tag, []), slot, rng, used, last_file,
                                       all_shots, strict, tag)
            used.add(shot.uid)
            last_file = shot.file
            key = f"s{j}"
            sources[key] = rel(shot.file, base)
            ob = {"say": b["say"], "sub": b["sub"], "source": key}
            if shot.image:
                if b.get("motion"):
                    ob["motion"] = b["motion"]
                assignments.append(f"L{j}:{tag}->{shot.file.name}（图片）" + ("[fallback]" if fellback else ""))
            else:
                span = shot.end - shot.start
                start = shot.start + rng.random() * max(0.0, span - slot)
                ob["start"] = round(start, 3)
                assignments.append(f"L{j}:{tag}->{shot.file.name}@{start:.2f}s" + ("[fallback]" if fellback else ""))
            if fellback and tag not in fallback_warned:
                fallback_warned.add(tag)
                print(f"[auto_mix] 警告：标签 {tag!r} 没找到合适镜头，降级用任意标签", flush=True)
            out_beats.append(ob)

        vcfg = dict(cfg.get("video", {}))
        vcfg["name"] = f"{name}_{k:02d}"
        vcfg["sources"] = sources
        vcfg["beats"] = out_beats
        videos.append(vcfg)
        manifest.append({
            "variant": f"{k:02d}", "output": f"{name}_{k:02d}.mp4",
            "hook_index": h_idx + 1, "hook": hook["say"], "shots": " | ".join(assignments),
        })
        print(f"[auto_mix] {k:02d}/{count} 钩子#{h_idx + 1} {hook['say'][:30]} | " + " | ".join(assignments), flush=True)

    spec = {"tts": tts, "videos": videos}
    if cfg.get("crop"):
        spec["crop"] = cfg["crop"]
    gen_dir = base / "work" / "auto_mix" / name
    gen_dir.mkdir(parents=True, exist_ok=True)
    gen_spec = gen_dir / "generated_spec.json"
    gen_spec.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[auto_mix] 生成的 spec -> {gen_spec}", flush=True)

    if not dry_run:
        for i, v in enumerate(videos, 1):
            print(f"[auto_mix] 开始渲染 {i}/{count}: {v['name']}", flush=True)
            await bv.build_video(spec, v, base)
    else:
        print("[auto_mix] dry-run：未渲染，只生成了 spec / 分配结果", flush=True)

    out_dir = base / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    man = out_dir / f"{name}_variants.csv"
    with man.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["variant", "output", "hook_index", "hook", "shots"])
        w.writeheader()
        w.writerows(manifest)
    print(f"[auto_mix] 变体清单 -> {man}", flush=True)
    print(f"[auto_mix] 完成 {count} 条（seed={seed}）", flush=True)


def main():
    ap = argparse.ArgumentParser(description="按标签智能配镜头的批量裂变器")
    ap.add_argument("--config", default="mix.json", help="mix 配置路径（默认 mix.json）")
    ap.add_argument("--count", type=int, default=None, help="覆盖配置里的 count")
    ap.add_argument("--seed", type=int, default=None, help="覆盖配置里的 seed")
    ap.add_argument("--dry-run", action="store_true", help="只生成分配结果，不渲染视频")
    args = ap.parse_args()
    p = Path(args.config)
    if not p.exists():
        raise SystemExit(f"找不到配置: {p}")
    try:
        asyncio.run(amain(p, args.count, args.seed, args.dry_run))
    except RuntimeError as exc:
        print(f"出错了：{exc}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
