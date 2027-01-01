# -*- coding: utf-8 -*-
"""生成上下箭头 16x8 图块（4 tiles），阴影统一为右下 1px。

原版 data/sprite41tiles.bin 仅含 2 tiles（向下箭头），向上箭头靠硬件垂直翻转
实现，导致向上箭头的右下阴影被翻成右上。这里分别生成向下 / 向上两套 core，
各自按与 gen_cn_font.glyph_bitmap 完全相同的右下投影规则重绘，保证
上下箭头与左右 <> 字符的阴影方向一致（均为右下 1px）。

输出布局（每 tile 32 字节，低半字节在前）：
  tile 0..1 -> 向下箭头 v
  tile 2..3 -> 向上箭头 ^
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "apotris_src", "data",
                   "sprite41tiles.bin")
OUT = os.path.join(HERE, "sprite41tiles_cn.bin")

raw = open(SRC, "rb").read()
assert len(raw) == 64


def shadow_down_right(core):
    grid = [[0] * 16 for _ in range(8)]
    for y in range(8):
        for x in range(16):
            if core[y][x]:
                grid[y][x] = 2  # 主笔画，调色板 14 idx2
    for y in range(8):
        for x in range(16):
            if not core[y][x]:
                continue
            if y + 1 < 8 and not core[y + 1][x] and not grid[y + 1][x]:
                grid[y + 1][x] = 3
            if x + 1 < 16 and not core[y][x + 1] and not grid[y][x + 1]:
                grid[y][x + 1] = 3
    return grid


core_down = [[False] * 16 for _ in range(8)]
for t in range(2):
    for y in range(8):
        row = raw[t * 32 + y * 4:t * 32 + y * 4 + 4]
        cells = [(b >> 4) & 0xf for b in row] + [b & 0xf for b in row]
        for x in range(8):
            if cells[x] == 2:
                core_down[y][t * 8 + x] = True

core_up = [[core_down[7 - y][15 - x] for x in range(16)] for y in range(8)]

grids = [shadow_down_right(core_down), shadow_down_right(core_up)]
out = bytearray()
for grid in grids:
    for t in range(2):
        for y in range(8):
            for bx in range(4):
                lo = grid[y][t * 8 + bx * 2]
                hi = grid[y][t * 8 + bx * 2 + 1]
                out.append((hi << 4) | lo)
with open(OUT, "wb") as f:
    f.write(out)

print("生成上下箭头:", OUT, len(out), "字节")
for name, grid in [("向下 v", grids[0]), ("向上 ^", grids[1])]:
    print(name)
    for y in range(8):
        print("".join(str(grid[y][x]) if grid[y][x] else "." for x in range(16)))
