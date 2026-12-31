#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_translation.py — 生成运行时翻译表头文件，并把汉化补丁装配到完整 Apotris 源码树

设计要点：
  采用「运行时翻译」而非「逐文件替换源码字符串」：
    - 只改动 text.cpp（换成 text_cn.cpp），不动 30 个 UI 源文件
    - 避免破坏 descriptions.cpp 中 if (element == "Marathon") 这类内部 key 匹配
    - 避免破坏 C++ 字符串拼接、格式串、文件路径、人名等
    - 想增补/修改翻译，只需编辑 translations.json 重新运行本脚本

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
            # 重复 key（如 Quit / Play）值一致，直接覆盖即可
            pairs[en] = zh
    return sorted(pairs.items())


def install_to_src(src):
    required = ["source/text.cpp", "include/text.h", "data/meson.build", "meson.build"]
    for r in required:
        if not os.path.exists(os.path.join(src, r)):
            raise SystemExit("源码树不完整，缺少: " + r)

    # 1. 替换 text.cpp
    shutil.copyfile(os.path.join(HERE, "text_cn.cpp"),
                    os.path.join(src, "source", "text.cpp"))
    print("替换: source/text.cpp")

    # 2. 安装字库二进制与生成头文件到 data/
    data_dir = os.path.join(src, "data")
    shutil.copyfile(os.path.join(HERE, "cn_font.bin"),
                    os.path.join(data_dir, "cn_font.bin"))
    for h in ["cn_font_bin.h", "cn_font_map.h", "cn_translations.h"]:
        shutil.copyfile(os.path.join(HERE, h), os.path.join(data_dir, h))
    print("安装: data/cn_font.bin + 3 个头文件")

    # 3. 在 data/meson.build 的 binary_files 列表中加入 cn_font.bin
    dmb = os.path.join(data_dir, "meson.build")
    txt = open(dmb, encoding="utf-8").read()
    if "cn_font.bin" not in txt:
        txt = txt.replace("    'font_pal.bin',\n",
                          "    'font_pal.bin',\n    'cn_font.bin',\n", 1)
        open(dmb, "w", encoding="utf-8").write(txt)
        print("更新: data/meson.build (+cn_font.bin)")

    # 4. text.cpp 新增的 #include 在 data/ 下，meson 已把 data_dir 加入 includes
    print("\n装配完成。接下来在 devkitPro 环境执行编译（见 README_HANIFICATION.md）。")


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
