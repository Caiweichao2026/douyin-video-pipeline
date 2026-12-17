#!/usr/bin/env python3
"""给一张画面加标题文字，生成 1080x1440（3:4）竖版封面。

用法:
    python scripts/make_cover.py --bg input/frame.png --out output/cover.jpg \
        --title "第一行大标题" --title2 "第二行副标题" --pill "品牌名" --tag "底部小字"
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
]


def pick_font(explicit: str | None) -> str:
    if explicit:
        if not Path(explicit).exists():
            raise SystemExit(f"字体不存在: {explicit}")
        return explicit
    for f in FONT_CANDIDATES:
        if Path(f).exists():
            return f
    raise SystemExit("找不到可用的中文字体，请用 --font 指定一个 .ttf/.ttc 字体文件")


def fitted_font(draw, text, start_size, font_path, max_width):
    size = start_size
    while size > 40:
        f = ImageFont.truetype(font_path, size)
        if draw.textlength(text, font=f) <= max_width:
            return f
        size -= 4
    return ImageFont.truetype(font_path, 40)


def add_gradient(im: Image.Image, y0: int, y1: int, strength: int, invert: bool = False):
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    span = max(1, y1 - y0)
    for y in range(y0, y1):
        p = (y - y0) / span
        alpha = int(strength * ((1 - p) if invert else p) ** 1.2)
        od.line([(0, y), (im.width, y)], fill=(0, 0, 0, alpha))
    return Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")


def main() -> None:
    ap = argparse.ArgumentParser(description="生成 3:4 封面图")
    ap.add_argument("--bg", required=True, help="背景图路径")
    ap.add_argument("--out", required=True, help="输出 jpg/png 路径")
    ap.add_argument("--title", required=True, help="第一行大标题（黄色）")
    ap.add_argument("--title2", default="", help="第二行副标题（白色）")
    ap.add_argument("--pill", default="", help="顶部小标签（可选）")
    ap.add_argument("--tag", default="", help="底部小字（可选）")
    ap.add_argument("--font", default=None, help="中文字体 .ttf/.ttc 路径")
    ap.add_argument("--width", type=int, default=1080)
    ap.add_argument("--height", type=int, default=1440)
    args = ap.parse_args()

    font_path = pick_font(args.font)
    bg = Image.open(args.bg).convert("RGB")
    im = ImageOps.fit(bg, (args.width, args.height), method=Image.LANCZOS).convert("RGB")

    # 上方渐变（标题底）、下方渐变（底部小字底）
    im = add_gradient(im, 0, int(args.height * 0.4), 185, invert=True)
    im = add_gradient(im, int(args.height * 0.8), args.height, 150)
    d = ImageDraw.Draw(im)
    W, H = args.width, args.height

    y = int(H * 0.09)
    for idx, line in enumerate([args.title, args.title2]):
        if not line:
            continue
        start = 122 if idx == 0 else 92
        f = fitted_font(d, line, start, font_path, W - 120)
        w = d.textlength(line, font=f)
        x = (W - w) / 2
        d.text((x + 4, y + 5), line, font=f, fill=(0, 0, 0))
        d.text((x, y), line, font=f,
               fill=(255, 226, 0) if idx == 0 else (255, 255, 255),
               stroke_width=6, stroke_fill=(0, 0, 0))
        bb = d.textbbox((0, 0), line, font=f)
        y += (bb[3] - bb[1]) + 32

    if args.pill:
        fp = ImageFont.truetype(font_path, 42)
        pw = d.textlength(args.pill, font=fp)
        d.rounded_rectangle([(W - pw) / 2 - 30, 40, (W + pw) / 2 + 30, 110], radius=34, fill=(255, 196, 0))
        d.text(((W - pw) / 2, 49), args.pill, font=fp, fill=(20, 20, 20))

    if args.tag:
        ft = ImageFont.truetype(font_path, 48)
        tw = d.textlength(args.tag, font=ft)
        tx, ty = (W - tw) / 2, H - 118
        d.text((tx + 2, ty + 2), args.tag, font=ft, fill=(0, 0, 0))
        d.text((tx, ty), args.tag, font=ft, fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, quality=93)
    print("封面已保存:", out)


if __name__ == "__main__":
    main()
