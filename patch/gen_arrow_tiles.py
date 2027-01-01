# -*- coding: utf-8 -*-
"""用上传的 GameHanFont-8px.ttf 里的 ∧/∨ 人字箭头生成上下箭头精灵。

与左右 <> 字符保持 100% 同源风格：
  - 字形直接取自 GameHanFont-8px.ttf 的 U+2227(∧) / U+2228(∨)
  - 8px 原生点阵主笔画放大 2 倍到 16x16（与 16px 大字 <> 完全同法）
  - 右下 1px 深灰投影 idx3，主笔画白色 idx2（调色板 15）
  - 向上/向下各自按 core 生成投影，不靠硬件翻转

输出 8 个 tile（256 字节，低半字节在前，2x2 tile 行优先）：
  tile 0..3 -> 向下箭头 ∨
  tile 4..7 -> 向上箭头 ∧
"""
import os
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "sprite41tiles_cn.bin")
FONT = os.path.join(HERE, "GameHanFont-8px.ttf")

font = ImageFont.truetype(FONT, 8)


def core8(ch):
    im = Image.new("L", (8, 8), 0)
    ImageDraw.Draw(im).text((0, 0), ch, font=font, fill=255)
    return [[im.getpixel((x, y)) >= 128 for x in range(8)] for y in range(8)]


def big16(core):
    #  Translate 8px 原生点阵 2x 放大并居中到 16x16
    g = [[False] * 16 for _ in range(16)]
    for y in range(8):
        for x in range(8):
            if core[y][x]:
                for dy in range(2):
                    for dx in range(2):
                        g[y * 2 + dy][x * 2 + dx] = True
    return g


def shadow_down_right(core):
    grid = [[0] * 16 for _ in range(16)]
    for y in range(16):
        for x in range(16):
            if core[y][x]:
                grid[y][x] = 2
    for y in range(16):
        for x in range(16):
            if not core[y][x]:
                continue
            if y + 1 < 16 and not core[y + 1][x] and not grid[y + 1][x]:
                grid[y + 1][x] = 3
            if x + 1 < 16 and not core[y][x + 1] and not grid[y][x + 1]:
                grid[y][x + 1] = 3
    return grid


grids = [shadow_down_right(big16(core8("∨"))),
         shadow_down_right(big16(core8("∧")))]

out = bytearray()
for grid in grids:
    for ty in range(2):
        for tx in range(2):
            for y in range(8):
                for bx in range(4):
                    lo = grid[ty * 8 + y][tx * 8 + bx * 2]
                    hi = grid[ty * 8 + y][tx * 8 + bx * 2 + 1]
                    out.append((hi << 4) | lo)
with open(OUT, "wb") as f:
    f.write(out)

print("生成上下箭头:", OUT, len(out), "字节")
for name, grid in [("向下 ∨", grids[0]), ("向上 ∧", grids[1])]:
    print(name)
    for y in range(16):
        print("".join(str(grid[y][x]) if grid[y][x] else "." for x in range(16)))
