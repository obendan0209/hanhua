#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_translation.py — 生成运行时翻译表头文件，并把汉化补丁装配到完整 Apotris 源码树

设计要点：
  采用「运行时翻译」而非「逐文件替换源码字符串」：
    - 替换 source/text.cpp（换成 text_cn.cpp），不动 30 个 UI 源文件的字符串字面量
    - 避免破坏 descriptions.cpp 中 if (element == "Marathon") 这类内部 key 匹配
    - 想增补/修改翻译，只需编辑 translations.json 重新运行本脚本

  菜单大字（16x16）：
    - 主菜单等 SimpleListScene 行距 16px，菜单 sprite 从 32x8 升为 32x16，
      配 cn_font_big.bin（16x16 原生点阵），显示接近 GBA 汉化的大字效果
    - 统计页（7px）、游戏内 HUD（8px）等紧凑区域仍用 8x8 的 cn_font.bin
    - 通过给 WordSprite 增加 tall 标志区分菜单项与滚动文字，精确替换 + 断言校验

用法：
  python apply_translation.py --src /path/to/apotris   # 装配到源码树
  python apply_translation.py                           # 仅生成 cn_translations.h
"""
import argparse
import json
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))

CPP_ESC = {
    "\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"
}


def cxx_escape(s):
    return "".join(CPP_ESC.get(c, c) for c in s)


def gen_translations_header(pairs, out_path):
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("#pragma once\n")
        f.write("// 由 apply_translation.py 从 translations.json 自动生成\n")
        f.write("#include <unordered_map>\n")
        f.write("#include <string>\n")
        f.write("static const std::unordered_map<std::string, std::string> cn_translations = {\n")
        for en, zh in pairs:
            f.write(f'    {{"{cxx_escape(en)}", "{cxx_escape(zh)}"}},\n')
        f.write("};\n")
    print("生成:", out_path, "(%d 条)" % len(pairs))


def collect_pairs(trans_path):
    data = json.load(open(trans_path, encoding="utf-8"))
    pairs = {}
    for sec, table in data.items():
        if sec == "_meta":
            continue
        for en, zh in table.items():
            if not en or not zh:
                continue
            pairs[en] = zh
    return sorted(pairs.items())


def replace_exact(path, old, new, label, expect=1):
    """精确替换 expect 处；数量不符则报错，避免版本漂移静默失败。"""
    txt = open(path, encoding="utf-8").read()
    cnt = txt.count(old)
    if cnt != expect:
        raise SystemExit(f"补丁失败 [{label}]: 期望 {expect} 处匹配，实际 {cnt} 处\n{old[:120]}")
    open(path, "w", encoding="utf-8").write(txt.replace(old, new))
    print("打补丁:", label)


def replace_once(path, old, new, label):
    return replace_exact(path, old, new, label, expect=1)


def replace_in_func(path, func_sig, old, new, label):
    """只在某个函数体内精确替换一处，避免同名代码出现在其它函数里。"""
    txt = open(path, encoding="utf-8").read()
    start = txt.find(func_sig)
    if start < 0:
        raise SystemExit(f"补丁失败 [{label}]: 找不到函数 {func_sig}")
    # 函数体到下一个 '^}' 行结束
    nl = txt.find("\n}", start)
    if nl < 0:
        raise SystemExit(f"补丁失败 [{label}]: 找不到函数结束")
    body = txt[start:nl + 2]
    cnt = body.count(old)
    if cnt != 1:
        raise SystemExit(f"补丁失败 [{label}]: 函数内期望 1 处匹配，实际 {cnt} 处")
    txt = txt[:start] + body.replace(old, new, 1) + txt[nl + 2:]
    open(path, "w", encoding="utf-8").write(txt)
    print("打补丁:", label)


def install_to_src(src):
    required = ["source/text.cpp", "include/text.h", "data/meson.build", "meson.build"]
    for r in required:
        if not os.path.exists(os.path.join(src, r)):
            raise SystemExit("源码树不完整，缺少: " + r)

    # 1. 替换 text.cpp
    shutil.copyfile(os.path.join(HERE, "text_cn.cpp"),
                    os.path.join(src, "source", "text.cpp"))
    print("替换: source/text.cpp")

    # 2. 安装 8x8 与 16x16 两套字库二进制及生成头文件到 data/
    data_dir = os.path.join(src, "data")
    for name in ["cn_font.bin", "cn_font_big.bin"]:
        shutil.copyfile(os.path.join(HERE, name), os.path.join(data_dir, name))
    for h in ["cn_font_bin.h", "cn_font_big_bin.h", "cn_font_map.h", "cn_translations.h"]:
        shutil.copyfile(os.path.join(HERE, h), os.path.join(data_dir, h))
    print("安装: data/cn_font.bin + cn_font_big.bin + 4 个头文件")

    # 3. 在 data/meson.build 的 binary_files 列表中注册两个字库
    dmb = os.path.join(data_dir, "meson.build")
    txt = open(dmb, encoding="utf-8").read()
    additions = []
    if "cn_font.bin" not in txt:
        additions.append("    'cn_font.bin',\n")
    if "cn_font_big.bin" not in txt:
        additions.append("    'cn_font_big.bin',\n")
    if additions:
        txt = txt.replace("    'font_pal.bin',\n",
                          "    'font_pal.bin',\n" + "".join(additions), 1)
        open(dmb, "w", encoding="utf-8").write(txt)
        print("更新: data/meson.build (+字库)")

    # 4. 菜单大字 UI 补丁（精确替换 + 断言）
    patch_big_menu(src)
    # 5. 设置页（OptionListScene）16x16 大字补丁
    patch_option_list(src)

    print("\n装配完成。接下来在 devkitPro 环境执行编译（见 README_HANIFICATION.md）。")


def patch_big_menu(src):
    """把菜单 WordSprite 升为 32x16、启用 16x16 大字，仅作用于 SimpleListScene 菜单项。"""
    text_h = os.path.join(src, "include", "text.h")
    menu_h = os.path.join(src, "include", "menu.h")
    menu_sys = os.path.join(src, "source", "menuSystem.cpp")
    scene_cpp = os.path.join(src, "source", "scene.cpp")

    # include/text.h：声明大字函数
    replace_once(text_h,
                 "extern int getVariableWidth(std::string str);\n",
                 "extern int getVariableWidth(std::string str);\n"
                 "extern int getVariableWidthBig(std::string str);\n",
                 "text.h: getVariableWidthBig")
    replace_once(text_h,
                 "extern void naprintSpriteOffset(std::string str, int tile, int col);\n",
                 "extern void naprintSpriteOffset(std::string str, int tile, int col);\n"
                 "extern void naprintSpriteBig(std::string str, int tile);\n"
                 "extern void naprintSpriteOffsetBig(std::string str, int tile, int col);\n",
                 "text.h: naprintSpriteBig")

    # include/menu.h：WordSprite 增加 tall 标志
    replace_once(menu_h,
                 "    bool big = false;\n",
                 "    bool big = false;\n    bool tall = false;  // 菜单大字：32x16 sprite + 16x16 点阵\n"
                 "    void setTall(bool t) { tall = t; }\n",
                 "menu.h: tall 字段")

    # show(x,y,palette)：tall 时用 size 2 (32x16) 与 i*8 tile 步长
    replace_once(menu_h,
                 "            sprite_set_attr(sprites[i], ShapeWide, 1,\n"
                 "                            startTiles + i * 4 + (scroll >> 3), palette,\n"
                 "                            priority);",
                 "            sprite_set_attr(sprites[i], ShapeWide, tall ? 2 : 1,\n"
                 "                            startTiles + i * (tall ? 8 : 4) + (scroll >> 3),\n"
                 "                            palette, priority);",
                 "menu.h: show size")

    # show(x,y,palette,scale)
    replace_once(menu_h,
                 "            sprite_set_attr(sprites[i], ShapeWide, 1, startTiles + i * 4,\n"
                 "                            palette, priority);",
                 "            sprite_set_attr(sprites[i], ShapeWide, tall ? 2 : 1,\n"
                 "                            startTiles + i * (tall ? 8 : 4),\n"
                 "                            palette, priority);",
                 "menu.h: show(scale) size")

    # setTextSlow 的 clearSpriteTiles（tall 时：big 5 sprite = 40 tiles，否则 3 sprite = 24 tiles）
    replace_once(menu_h,
                 "            clearSpriteTiles(startTiles, (big) ? 20 : 12, 0);\n",
                 "            clearSpriteTiles(startTiles,\n"
                 "                             tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 0);\n",
                 "menu.h: setTextSlow clear0")
    replace_once(menu_h,
                 "        clearSpriteTiles(startTiles, (big) ? 20 : 12, 1);\n",
                 "        clearSpriteTiles(startTiles,\n"
                 "                         tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);\n",
                 "menu.h: setTextSlow clear1")

    # slowPrint：tall 用大字宽度与绘制（滚动文字本身 tall=false，保持一致）
    replace_once(menu_h,
                 "                naprintSpriteOffset(c, startTiles, w);\n"
                 "\n"
                 "                w += getVariableWidth(c);",
                 "                if (tall) naprintSpriteOffsetBig(c, startTiles, w);\n"
                 "                else naprintSpriteOffset(c, startTiles, w);\n"
                 "\n"
                 "                w += tall ? getVariableWidthBig(c) : getVariableWidth(c);",
                 "menu.h: slowPrint")

    # source/menuSystem.cpp：setText / setTextNum 两处代码块相同，一次替换 2 处
    replace_exact(menu_sys,
                  "    width = getVariableWidth(text);\n"
                  "\n"
                  "    clearSpriteTiles(startTiles, (big) ? 20 : 12, 1);\n"
                  "\n"
                  "    naprintSprite(text, startTiles);",
                  "    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);\n"
                  "\n"
                  "    clearSpriteTiles(startTiles,\n"
                  "                     tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);\n"
                  "\n"
                  "    if (tall) naprintSpriteBig(text, startTiles);\n"
                  "    else naprintSprite(text, startTiles);",
                  "menuSystem.cpp: setText/setTextNum", expect=2)

    # source/scene.cpp：SimpleListScene::init 菜单项设 tall + tile 间隔 24
    replace_once(scene_cpp,
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++)\n"
                 "        wordSprites[i] = new WordSprite(i, 64 + i * 3, 256 + i * 12);",
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++) {\n"
                 "        wordSprites[i] = new WordSprite(i, 64 + i * 3, 256 + i * 24);\n"
                 "        wordSprites[i]->setTall(true);\n"
                 "    }",
                 "scene.cpp: init tall")

    # scene.cpp：SimpleListScene::draw 居中宽度与光标
    replace_once(scene_cpp,
                 "        int len = getVariableWidth(option);\n"
                 "        int x = (240 - len) / 2;",
                 "        int len = getVariableWidthBig(option);\n"
                 "        int x = (240 - len) / 2;",
                 "scene.cpp: draw width")
    replace_once(scene_cpp,
                 "                int x =\n"
                 "                    240 / 2 - ((len + 8) / 2 + offset + 4) * ((i) ? -1 : 1) - 8;\n"
                 "\n"
                 "                sprite_set_pos(cursorSprites[i], x, y - 5);",
                 "                int x =\n"
                 "                    240 / 2 - ((len + 8) / 2 + offset + 4) * ((i) ? -1 : 1) - 8;\n"
                 "\n"
                 "                sprite_set_pos(cursorSprites[i], x, y + 4);",
                 "scene.cpp: cursor y")

    # 行距 16px -> 18px，给 16px 大字留 2px 呼吸间隙；startY 40 -> 32 避免末项碰滚动条
    # 仅作用于 SimpleListScene::draw / init，不动 OptionListScene
    replace_in_func(scene_cpp, "void SimpleListScene::draw() {",
                    "    const int space = 1;",
                    "    const int space = 1;\n    const int lineStep = 18;  // 16px 大字 + 2px 间隙",
                    "scene.cpp: SimpleListScene lineStep")
    replace_in_func(scene_cpp, "void SimpleListScene::draw() {",
                    "            lerp((movingDirection) * (space + 1) * 8, 0, 64 * movingTimer);",
                    "            lerp((movingDirection) * lineStep, 0, 64 * movingTimer);",
                    "scene.cpp: SimpleListScene moving")
    replace_in_func(scene_cpp, "void SimpleListScene::draw() {",
                    "        int y = startY + 8 * (space + 1) * i + verticalOffset;",
                    "        int y = startY + lineStep * i + verticalOffset;",
                    "scene.cpp: SimpleListScene y")
    replace_in_func(scene_cpp, "void SimpleListScene::draw() {",
                    "                       (elementMax + 2) * (1 + space) * 8 + startY + 0);",
                    "                       (elementMax + 2) * lineStep + startY + 0);",
                    "scene.cpp: SimpleListScene arrow")
    replace_in_func(scene_cpp, "void SimpleListScene::init() {",
                    "    startY = 40;",
                    "    startY = 32;",
                    "scene.cpp: SimpleListScene startY")


def patch_option_list(src):
    """把设置页 OptionListScene 的标签与选项值也升为 16x16 大字。
    行距保持 16px（16px 字刚好占满），tile 区间重排到 256..900 无重叠；
    底部滚动说明保持 8x8（tall=false）。全部替换限定在函数范围内，不误伤主菜单。
    """
    scene_cpp = os.path.join(src, "source", "scene.cpp")

    # --- OptionListScene::init：两类 WordSprite 升 tall 并重排 tile ---
    replace_in_func(scene_cpp, "void OptionListScene::init() {",
                    "    for (int i = 0; i < MAX_WORD_SPRITES; i++)\n"
                    "        wordSprites[i] = new WordSprite(i, 32 + i * 3, 256 + i * 12);",
                    "    for (int i = 0; i < MAX_WORD_SPRITES; i++) {\n"
                    "        wordSprites[i] = new WordSprite(i, 32 + i * 3, 256 + i * 24);\n"
                    "        wordSprites[i]->setTall(true);\n"
                    "    }",
                    "scene.cpp: OptionListScene wordSprites tall")
    replace_in_func(scene_cpp, "void OptionListScene::init() {",
                    "    for (int i = 0; i < 7; i++)\n"
                    "        labels[i] = new WordSprite(MAX_WORD_SPRITES + i,\n"
                    "                                   32 + 3 * MAX_WORD_SPRITES + i * 5,\n"
                    "                                   512 + i * 20, true);",
                    "    for (int i = 0; i < 7; i++) {\n"
                    "        labels[i] = new WordSprite(MAX_WORD_SPRITES + i,\n"
                    "                                   32 + 3 * MAX_WORD_SPRITES + i * 5,\n"
                    "                                   560 + i * 40, true);\n"
                    "        labels[i]->setTall(true);\n"
                    "    }",
                    "scene.cpp: OptionListScene labels tall")
    replace_in_func(scene_cpp, "void OptionListScene::init() {",
                    "            new WordSprite(MAX_WORD_SPRITES + 7 + i, 23 + i * 3, 672 + i * 12);",
                    "            new WordSprite(MAX_WORD_SPRITES + 7 + i, 23 + i * 3, 864 + i * 12);",
                    "scene.cpp: OptionListScene scrollingText tile")

    # --- OptionListScene::draw：选项值宽度用大字、光标 y、滚动说明清 tile 起点 ---
    replace_in_func(scene_cpp, "void OptionListScene::draw() {",
                    "        const int x = (endX) * 8 - getVariableWidth(opt);",
                    "        const int x = (endX) * 8 - getVariableWidthBig(opt);",
                    "scene.cpp: OptionListScene draw width")
    replace_in_func(scene_cpp, "void OptionListScene::draw() {",
                    "                int x = startX - ((8) + offset + 4) - 4;\n"
                    "\n"
                    "                sprite_set_pos(cursorSprites[i], x, y - 5);",
                    "                int x = startX - ((8) + offset + 4) - 4;\n"
                    "\n"
                    "                sprite_set_pos(cursorSprites[i], x, y - 1);",
                    "scene.cpp: OptionListScene cursor y")
    replace_in_func(scene_cpp, "void OptionListScene::draw() {",
                    "        clearSpriteTiles(672, 144, 1);",
                    "        clearSpriteTiles(864, 144, 1);",
                    "scene.cpp: OptionListScene draw clear")

    # --- OptionListScene::update：滚动说明清 tile 起点 ---
    replace_in_func(scene_cpp, "void OptionListScene::update() {",
                    "            clearSpriteTiles(672, scrollTextLength / 8 + 1, 1);",
                    "            clearSpriteTiles(864, scrollTextLength / 8 + 1, 1);",
                    "scene.cpp: OptionListScene update clear")

    # --- OptionListScene::deinit：扩大清理范围覆盖 256..900 ---
    replace_in_func(scene_cpp, "void OptionListScene::deinit() {",
                    "    clearSpriteTiles(256, 256, 1);",
                    "    clearSpriteTiles(256, 644, 1);",
                    "scene.cpp: OptionListScene deinit clear")

    # --- OptionListScene::showPath：路径标题宽度按大字算 count（wordSprites 已 tall，
    #     每个 wordSprite 仍是 3 个 32px sprite = 96px 宽，x 步进 i*12*8 不变） ---
    replace_in_func(scene_cpp, "void OptionListScene::showPath() {",
                    "    int width = getVariableWidth(p) >> 3;",
                    "    int width = getVariableWidthBig(p) >> 3;",
                    "scene.cpp: OptionListScene showPath width")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", default=os.path.join(HERE, "translations.json"))
    ap.add_argument("--src", default=None, help="完整 Apotris 源码根目录")
    args = ap.parse_args()

    pairs = collect_pairs(args.trans)
    gen_translations_header(pairs, os.path.join(HERE, "cn_translations.h"))
    if args.src:
        install_to_src(args.src)


if __name__ == "__main__":
    main()
