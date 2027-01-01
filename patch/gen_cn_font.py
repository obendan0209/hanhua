#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gen_cn_font.py — 为 Apotris 汉化生成 4bpp 中文点阵字库（支持 8x8 与 16x16 双规格）

字形来源：
  - GameHanFont-8px.ttf  (unitsPerEm=800)  -> 8x8 原生点阵，用于紧凑区域
    （统计页 7px 行距、游戏内 aprints 8px 换行、HUD 等）
  - GameHanFont-16px.ttf (unitsPerEm=1600) -> 16x16 原生点阵，用于主菜单
    （SimpleListScene 行距 16px、菜单 WordSprite 32x16，正好容纳 16px 大字）

两套都是「原生点阵字库」：在对应字号下直接渲染，笔画精确对齐像素网格，
不做缩放，476 个翻译用字 100% 覆盖且零越界。

输出格式与 Apotris 原版 font1tiles_bin 完全一致（4bpp，高半字节在前）：
  - 8x8  ：每字 8 行 x 4 字节 = 32 字节
  - 16x16：每字 16 行 x 8 字节 = 128 字节
颜色值复用文字主调色板 fontPalettes[lightMode][1]：
  0 = 透明, 2 = #ffffff 纯白（主笔画）, 3 = #525252 深灰（右下 1px 投影）
  深灰投影模拟 B 站 GBA 汉化的深色描边效果，深浅背景下都清晰。

用法：
  python gen_cn_font.py                                   # 默认 8x8 -> cn_font.bin
  python gen_cn_font.py --size 16 --font GameHanFont-16px.ttf --bin cn_font_big.bin --no-map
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
                if ("\u4e00" <= ch <= "\u9fff") or ch in "，。、；：！？（）《》“”‘’…—·":
                    chars.add(ch)
    # 补丁脚本与渲染内核里也有硬编码中文（编辑器帮助、提示等），
    # 一并收集，避免新增文案缺字显示成空白。
    for fn in ["apply_translation.py", "text_cn.cpp"]:
        p = os.path.join(HERE, fn)
        if os.path.exists(p):
            for ch in open(p, encoding="utf-8").read():
                if ("\u4e00" <= ch <= "\u9fff") or ch in "，。、；：！？（）《》“”‘’…—·":
                    chars.add(ch)
    return sorted(chars)


def find_font(explicit=None, size=8):
    if explicit and os.path.exists(explicit):
        return explicit
    prefer = "GameHanFont-16px.ttf" if size == 16 else "GameHanFont-8px.ttf"
    candidates = [
        os.path.join(HERE, prefer),
        "C:/Users/Administrator/Downloads/" + prefer,
        os.path.join(HERE, "GameHanFont-8px.ttf"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return None


def glyph_bitmap(ch, font, size=8, shadow=3, ink=2):
    """返回 size×size 的 4bpp 点阵：每行 size/2 字节，共 size*size/2 字节。

    在 size 字号下原生渲染（不缩放），主笔画 ink + 右下 1px idx3 深灰投影。
    8px 紧凑区用 ink=4（浅蓝灰 #cedee6），与游戏内 HUD 原版数字同色系；
    16px 菜单大字用 ink=2（纯白），保证最大对比度。
    """
    img = Image.new("L", (size, size), 0)
    draw = ImageDraw.Draw(img)
    draw.text((0, 0), ch, font=font, fill=255)
    core = [[1 if img.getpixel((x, y)) >= 128 else 0 for x in range(size)]
            for y in range(size)]

    grid = [[0] * size for _ in range(size)]
    for y in range(size):
        for x in range(size):
            if core[y][x]:
                grid[y][x] = ink
    if shadow:
        for y in range(size):
            for x in range(size):
                if not core[y][x]:
                    continue
                if y + 1 < size and not core[y + 1][x] and not grid[y + 1][x]:
                    grid[y + 1][x] = shadow
                if x + 1 < size and not core[y][x + 1] and not grid[y][x + 1]:
                    grid[y][x + 1] = shadow

    out = bytearray()
    row_bytes = size // 2
    for y in range(size):
        for bx in range(row_bytes):
            hi = grid[y][bx * 2]
            lo = grid[y][bx * 2 + 1]
            out.append((hi << 4) | lo)
    return bytes(out)


def swap_nibbles(raw):
    """高半字节在前 -> 低半字节在前。

    glyph_bitmap 按中文字库约定输出（偶数列 x=0 在字节高 4 位），
    而原版 font1tiles.bin 及所有 naprint*/loadTiles 路径均按
    (row >> (4 * x)) & 0xf 从低 4 位起读（x=0 在字节低 4 位）。
    因此 ASCII 字库必须交换每字节高低半字节，否则字形半字节颠倒成乱码。
    中文字库 cn_font_bin 走 cnGlyphPixel() 读取，保持高半字节在前不变。
    """
    return bytes(((b & 0x0f) << 4) | ((b & 0xf0) >> 4) for b in raw)


def gen_ascii_font(font, out_path, ink=4, shadow=3, tiles=116):
    """用同一份 8px 点阵字体生成 ASCII 字库，替换原版 data/font1tiles.bin。

    tile i 对应 codepoint (i + 33)，与 text_cn.cpp 的
    font1tiles_bin[(character - 1) * 32]（character = codepoint - 32）一致。
    字节序为低半字节在前，与原版 font1tiles.bin 完全相同。
    主笔画 ink、右下 1px 投影 shadow 与 8px 中文完全相同，从而实现
    中文 / 英文 / 数字 100% 同源同色同阴影。
    """
    bin_data = bytearray()
    for i in range(tiles):
        cp = i + 33
        if cp < 127:
            bin_data += swap_nibbles(glyph_bitmap(chr(cp), font, 8, shadow, ink))
        else:
            # 127..148 扩展区游戏几乎不用，留空
            bin_data += bytes(32)
    with open(out_path, "wb") as f:
        f.write(bin_data)
    print("生成 ASCII 字库:", out_path, len(bin_data), "字节", tiles, "tiles",
          "| ink:", ink, "| shadow:", shadow, "| 低半字节在前")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", default=os.path.join(HERE, "translations.json"))
    ap.add_argument("--font", default=None)
    ap.add_argument("--size", type=int, default=8, help="点阵边长：8（紧凑区）或 16（菜单）")
    ap.add_argument("--shadow", type=int, default=3,
                    help="右下投影调色板索引（默认3=深灰#525252；0=关闭）")
    ap.add_argument("--ink", type=int, default=None,
                    help="主笔画调色板索引（8px 默认 4=浅蓝灰与数字协调；16px 默认 2=纯白）")
    ap.add_argument("--bin", default=None, help="输出字库文件名（默认按 size 决定）")
    ap.add_argument("--no-map", action="store_true",
                    help="不重写 cn_font_map.h（生成第二套字库时使用）")
    ap.add_argument("--ascii-out", default=None,
                    help="用同一字体生成统一 ASCII 字库（替换 font1tiles.bin）")
    args = ap.parse_args()

    font_path = find_font(args.font, args.size)
    if not font_path:
        sys.exit("未找到点阵字体，请用 --font 指定路径")
    bin_name = args.bin or ("cn_font_big.bin" if args.size == 16 else "cn_font.bin")
    ink = args.ink if args.ink is not None else (2 if args.size == 16 else 4)
    print("使用字体:", font_path, "| size:", args.size, "| shadow:", args.shadow,
          "| ink:", ink, "| bin:", bin_name)

    font = ImageFont.truetype(font_path, args.size)
    if args.ascii_out:
        gen_ascii_font(font, args.ascii_out, ink=ink, shadow=args.shadow)
        return

    chars = collect_chars(args.trans)
    print("字符数:", len(chars))

    clipped = [ch for ch in chars if any(v < 0 or v > args.size for v in font.getbbox(ch))]
    if clipped:
        print("警告：以下字符可能越界:", "".join(clipped))

    bytes_per_glyph = args.size * args.size // 2  # 4bpp
    bin_data = bytearray()
    mapping = []
    for idx, ch in enumerate(chars):
        bin_data += glyph_bitmap(ch, font, args.size, args.shadow, ink)
        mapping.append((ord(ch), idx))

    with open(os.path.join(HERE, bin_name), "wb") as f:
        f.write(bin_data)

    if args.size == 16:
        with open(os.path.join(HERE, "cn_font_big_bin.h"), "w", encoding="utf-8") as f:
            f.write("#pragma once\n")
            f.write("// 由 gen_cn_font.py --size 16 自动生成，请勿手工编辑\n")
            f.write("#include <cstddef>\n")
            f.write("extern const unsigned char cn_font_big_bin[];\n")
            f.write("extern const unsigned int cn_font_big_bin_size;\n")
    else:
        with open(os.path.join(HERE, "cn_font_bin.h"), "w", encoding="utf-8") as f:
            f.write("#pragma once\n")
            f.write("// 由 gen_cn_font.py 自动生成，请勿手工编辑\n")
            f.write("#include <cstddef>\n")
            f.write("extern const unsigned char cn_font_bin[];\n")
            f.write("extern const unsigned int cn_font_bin_size;\n")

    if not args.no_map:
        with open(os.path.join(HERE, "cn_font_map.h"), "w", encoding="utf-8") as f:
            f.write("#pragma once\n")
            f.write("// Unicode 码点 -> 字库字形索引（8x8 与 16x16 共用同一映射顺序）\n")
            f.write("#include <unordered_map>\n")
            f.write("static const std::unordered_map<unsigned int, int> cn_glyph_map = {\n")
            for cp, idx in mapping:
                f.write(f"    {{0x{cp:04X}, {idx}}},\n")
            f.write("};\n")
            f.write("static const int CN_FONT_SIZE = 8;\n")
            f.write("static const int CN_FONT_BYTES_PER_GLYPH = 32;\n")
            f.write("static const int CN_BIG_FONT_SIZE = 16;\n")
            f.write("static const int CN_BIG_FONT_BYTES_PER_GLYPH = 128;\n")

    print("生成完成: %s (%d 字节)" % (bin_name, len(bin_data)))


if __name__ == "__main__":
    main()
