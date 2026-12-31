#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_cn_font.py — 为 Apotris 汉化生成 16x16 中文点阵字库

从 translations.json 收集所有出现的汉字，用系统中文字体渲染成 16x16 1bpp 点阵，
输出：
  cn_font.bin   : 逐字 32 字节（16 行 x 2 字节，行主序，bit=1 表示该像素点亮）
  cn_font_bin.h : meson bin2s 风格的头文件（extern const unsigned char cn_font_bin[]）
  cn_font_map.h : Unicode 码点 -> 字形索引 的 C++ 静态映射表

字库格式说明：
  每个汉字占 2x2 个 8x8 tile（16x16 像素）。渲染时按 x/y 坐标逐像素调用
  setTilesetPixel(...) / setSpritePixel(...)，colorIndex 决定颜色，无需额外调色板。
  这样与 Apotris 现有 aprints / naprintColor 的逐像素绘制机制完全一致。

用法：
  pip install pillow
  python gen_cn_font.py [--font "C:/Windows/Fonts/msyh.ttc"] [--size 14]
"""
import argparse
import json
import os
import sys

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    sys.exit("需要 Pillow：pip install pillow")

HERE = os.path.dirname(os.path.abspath(__file__))


def collect_chars(trans_path):
    data = json.load(open(trans_path, encoding="utf-8"))
    chars = set()
    for k, v in data.items():
        if k == "_meta":
            continue
        for s in v.values():
            for ch in s:
                # CJK 统一表意文字 + 常用中文标点
                if ("\u4e00" <= ch <= "\u9fff") or ch in "，。、；：！？（）《》“”‘’…—·":
                    chars.add(ch)
    return sorted(chars)


def find_font(explicit=None):
    if explicit and os.path.exists(explicit):
        return explicit
    candidates = [
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def glyph_bitmap(ch, font, size=16, px_size=14, baseline=False):
    """返回 16x16 的 1bpp 点阵：32 字节，每 2 字节为一行（高 8 位在前）。

    baseline=True 时用固定原点 (0,0) 渲染，保证所有字共享同一基线，
    适合专为 16x16 网格设计的点阵字体（如 GameHanFont-16px.ttf）。
    baseline=False 时按每字墨迹 bbox 居中，适合一般轮廓字体。
    """
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)
    if baseline:
        draw.text((0, 0), ch, font=font, fill=255)
    else:
        # 用 bbox 精确居中墨迹，避免不同字体的基线/度量偏移
        box = draw.textbbox((0, 0), ch, font=font)
        gw, gh = box[2] - box[0], box[3] - box[1]
        ox = (size - gw) // 2 - box[0]
        oy = (size - gh) // 2 - box[1]
        draw.text((ox, oy), ch, font=font, fill=255)
    out = bytearray()
    for y in range(size):
        hi = lo = 0
        for x in range(size):
            if img.getpixel((x, y)) >= 128:
                if x < 8:
                    hi |= 1 << (7 - x)
                else:
                    lo |= 1 << (15 - x)
        out.append(hi)
        out.append(lo)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", default=os.path.join(HERE, "translations.json"))
    ap.add_argument("--font", default=None)
    ap.add_argument("--size", type=int, default=16, help="点阵边长（默认16=2x2 tile）")
    ap.add_argument("--px", type=int, default=14, help="字体像素大小（默认14）")
    ap.add_argument("--baseline", action="store_true",
                    help="统一基线模式：固定原点(0,0)渲染，适合16x16点阵专用字体")
    args = ap.parse_args()

    font_path = find_font(args.font)
    if not font_path:
        sys.exit("未找到中文字体，请用 --font 指定一个 .ttf/.ttc/.otf 路径")
    print("使用字体:", font_path, "| baseline:", args.baseline, "| size:", args.size, "px:", args.px)

    font = ImageFont.truetype(font_path, args.px)
    chars = collect_chars(args.trans)
    print("字符数:", len(chars))

    bin_data = bytearray()
    mapping = []
    for idx, ch in enumerate(chars):
        bin_data += glyph_bitmap(ch, font, args.size, args.px, args.baseline)
        mapping.append((ord(ch), idx))

    with open(os.path.join(HERE, "cn_font.bin"), "wb") as f:
        f.write(bin_data)

    with open(os.path.join(HERE, "cn_font_bin.h"), "w", encoding="utf-8") as f:
        f.write("#pragma once\n")
        f.write("// 由 gen_cn_font.py 自动生成，请勿手工编辑\n")
        f.write("#include <cstddef>\n")
        f.write("extern const unsigned char cn_font_bin[];\n")
        f.write("extern const unsigned int cn_font_bin_size;\n")

    with open(os.path.join(HERE, "cn_font_map.h"), "w", encoding="utf-8") as f:
        f.write("#pragma once\n")
        f.write("// Unicode 码点 -> cn_font.bin 中的字形索引（每字形 32 字节）\n")
        f.write("#include <unordered_map>\n")
        f.write("static const std::unordered_map<unsigned int, int> cn_glyph_map = {\n")
        for cp, idx in mapping:
            f.write(f"    {{0x{cp:04X}, {idx}}},\n")
        f.write("};\n")
        f.write(f"static const int CN_FONT_SIZE = {args.size};\n")
        f.write(f"static const int CN_FONT_BYTES_PER_GLYPH = {args.size * args.size // 8};\n")

    print("生成完成: cn_font.bin (%d 字节), cn_font_bin.h, cn_font_map.h" % len(bin_data))


if __name__ == "__main__":
    main()
