#!/usr/bin/env python3
"""原版布局 + 原版字号汉化对比版。

只替换文本翻译与同源 8px 点阵字库（不启用任何 16px 大字、双布局 HUD、
光标间距/位置调整、菜单排序、摇杆映射、箭头隐藏等视觉改动），
用于对比验证 16px/布局改动是否与拖慢及 2168-0002 崩溃有关。
保留：底部说明 UTF-8 翻译与防残影、音频崩溃保护（零分配 catch +
旧 OpenMPT 实例释放）。
"""
import argparse
import os
import shutil

import apply_translation as base


def install_vanilla(src):
    required = ["source/text.cpp", "include/text.h", "data/meson.build", "meson.build"]
    for r in required:
        if not os.path.exists(os.path.join(src, r)):
            raise SystemExit("源码树不完整，缺少: " + r)

    here = base.HERE
    data_dir = os.path.join(src, "data")

    # 1. 运行时翻译与 8px 中文字形绘制
    shutil.copyfile(os.path.join(here, "text_cn.cpp"),
                    os.path.join(src, "source", "text.cpp"))
    print("替换: source/text.cpp (8px 中文翻译)")

    # 2. 字库与生成的翻译表
    for name in ["cn_font.bin", "cn_font_big.bin",
                 "cn_font_bin.h", "cn_font_big_bin.h",
                 "cn_font_map.h", "cn_translations.h"]:
        shutil.copyfile(os.path.join(here, name), os.path.join(data_dir, name))
    shutil.copyfile(os.path.join(here, "font1tiles_cn.bin"),
                    os.path.join(data_dir, "font1tiles.bin"))
    print("安装: 8px/16px 字库 + 同源 ASCII + 翻译表")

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

    # 3. 纯文案汉化（不改变任何布局/字号/光标）
    base.patch_editors_help(src)
    base.patch_switch_icon_and_title(src)

    # 4. 底部说明整句翻译 + UTF-8 步进 + 防残影（基于原版 menu.h）
    text_h = os.path.join(src, "include", "text.h")
    menu_h = os.path.join(src, "include", "menu.h")
    base.replace_once(text_h,
                      "extern int getVariableWidth(std::string str);\n",
                      "extern int getVariableWidth(std::string str);\n"
                      "extern std::string cnTranslate(std::string str);\n"
                      "extern void naprintSpriteOffsetBig(std::string str, int tile, int col);\n",
                      "vanilla: text.h cnTranslate + naprintSpriteOffsetBig")
    base.replace_once(menu_h,
"""    void setTextSlow(std::string _text) {
        text = _text;""",
"""    void setTextSlow(std::string _text) {
        text = cnTranslate(_text);""",
                     "vanilla: setTextSlow 整句翻译")
    base.replace_once(menu_h,
"""        if (text == "") {
            clearSpriteTiles(startTiles, (big) ? 20 : 12, 0);""",
"""        if (text == "") {
            clearSpriteTiles(startTiles - 32, 80, 0);""",
                     "vanilla: 空说明整条清零")
    base.replace_once(menu_h,
"""        width = getVariableWidth(text);

        clearSpriteTiles(startTiles, (big) ? 20 : 12, 1);
    }
""",
"""        width = getVariableWidth(text);

        clearSpriteTiles(startTiles - 32, 80, 1);
    }
""",
                     "vanilla: 说明整条清零")
    base.replace_once(menu_h,
"""            int counter = count;
            while ((w <= (maxWidth) + scroll) && counter--) {
                std::string c = text.substr(cursor, 1);

                naprintSpriteOffset(c, startTiles, w);

                w += getVariableWidth(c);

                cursor++;
            }""",
"""            clearSpriteTiles(startTiles - 32, 80, 1);
            int counter = count;
            while ((w <= (maxWidth) + scroll) && (w < 376) &&
                   (cursor < (int)text.size()) && counter--) {
                unsigned char c0 = (unsigned char)text[cursor];
                int clen = (c0 >= 0xF0) ? 4 : (c0 >= 0xE0) ? 3
                           : (c0 >= 0xC0) ? 2 : 1;
                std::string c = text.substr(cursor, clen);

                naprintSpriteOffset(c, startTiles, w);

                w += getVariableWidth(c);

                cursor += clen;
            }""",
                     "vanilla: slowPrint UTF-8 步进/整条清零/376 上限")

    # 5. 音频异常保护（零分配 catch + 旧 OpenMPT 实例彻底释放）
    base.patch_audio_crash(src)

    print("\n原版布局对比版装配完成。")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--trans", default=os.path.join(base.HERE, "translations.json"))
    ap.add_argument("--src", default=None)
    args = ap.parse_args()

    pairs = base.collect_pairs(args.trans)
    base.gen_translations_header(pairs, os.path.join(base.HERE, "cn_translations.h"))
    if args.src:
        install_vanilla(args.src)


if __name__ == "__main__":
    main()
