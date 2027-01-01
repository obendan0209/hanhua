# -*- coding: utf-8 -*-
"""生成上下箭头 16x8 图块（4 tiles），风格与左右 <> 字符统一。

风格要点（与 16px 大字 <> 一致）：
  - 2px 粗斜线人字箭头
  - 主笔画 idx2 = 纯白（调色板 15）
  - 右下 1px 投影 idx3 = 深灰（调色板 15）
  - 向上箭头单独按 core 垂直镜像后重新计算右下投影，不靠硬件翻转
    （硬件翻转会把右下阴影翻成右上）

输出布局（每 tile 32 字节，低半字节在前，共 128 字节）：
  tile 0..1 -> 向下箭头 v
  tile 2..3 -> 向上箭头 ^
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "sprite41tiles_cn.bin")

# 2px 粗的人字主笔画（16x8），与 <> 大字笔画粗细一致
CORE_DOWN = [
    "..##........##..",
    "..##........##..",
    "...##......##...",
    "...##......##...",
    "....##....##....",
    "....##....##....",
    ".....##..##.....",
    "......####......",
]


def to_bool(rows):
    return [[ch == "#" for ch in row] for row in rows]


def shadow_down_right(core):
    grid = [[0] * 16 for _ in range(8)]
    for y in range(8):
        for x in range(16):
            if core[y][x]:
                grid[y][x] = 2
    for y in range(8):
        for x in range(16):
            if not core[y][x]:
                continue
            if y + 1 < 8 and not core[y + 1][x] and not grid[y + 1][x]:
                grid[y + 1][x] = 3
            if x + 1 < 16 and not core[y][x + 1] and not grid[y][x + 1]:
                grid[y][x + 1] = 3
    return grid


core_down = to_bool(CORE_DOWN)
core_up = [[core_down[7 - y][x] for x in range(16)] for y in range(8)]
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
