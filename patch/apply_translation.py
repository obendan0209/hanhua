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


def replace_in_func(path, func_sig, old, new, label, expect=1):
    """只在某个函数体内精确替换 expect 处，避免同名代码出现在其它函数里。"""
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
    if cnt != expect:
        raise SystemExit(f"补丁失败 [{label}]: 函数内期望 {expect} 处匹配，实际 {cnt} 处")
    txt = txt[:start] + body.replace(old, new) + txt[nl + 2:]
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

    # 2b. 中英数字同源字库：用 GameHanFont-8px.ttf 生成与中文完全同色同阴影的
    #     ASCII 字库（低半字节在前，与原版 font1tiles.bin 字节序一致），
    #     覆盖 data/font1tiles.bin，彻底消除数字/英文/光标 <> 乱码
    shutil.copyfile(os.path.join(HERE, "font1tiles_cn.bin"),
                    os.path.join(data_dir, "font1tiles.bin"))
    print("覆盖: data/font1tiles.bin (同源 ASCII，低半字节在前)")

    # 2c. 上下箭头贴图保持原版不动；实机出现反向/贴图错误，已改为直接隐藏上下箭头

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
    # 6. 底部滚动说明整句翻译 + UTF-8 逐字符步进
    patch_scroll_translate(src)
    # 7. 设置-画面（GraphicsScene）16x16 大字补丁
    patch_graphics_scene(src)
    # 8. 玩法选项页（PlayOptionScene）顶部汇总与排行榜行距
    patch_play_options(src)
    # 9. 选中光标统一为 <>（原版开关类用 [ ]，与 < > 混用显乱）
    patch_cursor_symbols(src)
    # 10. 开始游戏模式列表：把「电脑对战」移到第一项
    patch_game_options_order(src)
    # 11. Switch 系统显示名与图标：俄罗斯方块：Apotris + 用户上传图标
    patch_switch_icon_and_title(src)
    # 12. 游戏内 HUD：仅中文标签 16px，数字/英文保持 8px 同源字库
    patch_game_hud_big_labels(src)
    # 13. 根治暂停/结算界面撕裂重复（HUD/菜单双布局 + 行距适配 16px）
    patch_fix_scene_word_sprites(src)
    # 14. 初始界面（标题画面）16px 大字
    patch_title_scene_big(src)
    # 15. 游戏开始倒计时提示 16px 大字 + 清屏消除重复/位移
    patch_countdown_big(src)
    # 16. 左上角统计/曲目按键提示与右下角「正在播放：曲目」16px 大字
    patch_game_hints_big(src)
    # 17. 游戏结束画面（GAME OVER / 姓名录入 / DONE）16px 大字
    patch_end_screen_big(src)
    # 18. 电脑对战「开始」按钮 16px 且水平居中
    patch_cpu_start_big(src)
    # 19. 设置后「保存 / 不保存」确认页 16px 大字
    patch_confirm_save_big(src)
    # 20. 右上角模式/难度（对战、简单等）16px 大字
    patch_mode_text_big(src)
    # 21. 结算/失败界面改为左右对称双光标，不遮挡文字、不丢右侧光标
    patch_end_screen_cursor(src)
    # 22. 详细统计行距 7px -> 9px，消除中文挤成一团并限制在屏内
    patch_stats_readable(src)
    # 23. 16px 场景光标统一垂直居中 + 设置页/难度页左右双光标拆分
    patch_cursor_alignment(src)
    # 24. 暂停左上提示清残留 + 正在播放合并单行下移，避开「退出」
    patch_pause_hints_and_nowplaying(src)
    # 25. Switch 左摇杆映射为方向键（菜单与游戏内均可用）
    patch_joystick(src)
    # 26. 皮肤/颜色编辑器槽位选择界面 16px 汉化与光标对齐
    patch_editors_big(src)
    # 27. 设置-画面上箭头避开 16px 路径标题
    patch_graphics_arrow(src)
    # 28. 隐藏主菜单「退出游戏」（Switch quit() 会出错）
    patch_hide_main_quit(src)
    # 29. 皮肤/颜色编辑器帮助与提示文案汉化
    patch_editors_help(src)
    # 30. 删除上下箭头（实机反向/贴图错误）
    patch_arrow_shadows(src)
    # 31. 光标左右对称间距、底部说明越界保护、链接/社群界面 16px
    patch_fix11(src)
    # 32. 切歌时 OpenMPT 实例分配异常保护（根治 2168-0002 崩溃）
    patch_audio_crash(src)
    # 33. 底部说明残影/缺光标、结算 DONE 光标对称、HUD 重叠清零修复
    patch_fix13(src)

    print("\n装配完成。接下来在 devkitPro 环境执行编译（见 README_HANIFICATION.md）。")


def patch_switch_icon_and_title(src):
    """Switch 系统菜单显示的游戏名与图标：
      - 显示名改为「俄罗斯方块：Apotris」（只改 NACP title，不动输出文件名与内部 key）
      - 图标换成用户上传的 icons8-tetris-64.png（256x256 白底 JPEG，2708B，符合 NACP 限制）
    """
    mb = os.path.join(src, "meson.build")
    replace_once(mb,
                 "icon_file = files('sprites/favicon32.bmp')",
                 "icon_file = files('dist/Apotris-switch.jpg')",
                 "meson.build: icon_file 指向用户图标")
    shutil.copyfile(os.path.join(HERE, "switch_icon.jpg"),
                    os.path.join(src, "dist", "Apotris-switch.jpg"))
    print("覆盖: dist/Apotris-switch.jpg (用户图标 256x256 白底 JPEG)")

    tools_dir = os.path.join(src, "tools")
    os.makedirs(tools_dir, exist_ok=True)
    shutil.copyfile(os.path.join(HERE, "switchMakeNRO.py"),
                    os.path.join(tools_dir, "switchMakeNRO.py"))
    print("覆盖: tools/switchMakeNRO.py (NACP 显示名 = 俄罗斯方块：Apotris)")


def patch_game_hud_big_labels(src):
    """游戏内 HUD：仅中文标签用 16px 大字，数字/英文保持 8px 同源字库。

    WordSprite 新增 autoTallCjk 标志：setText 时若翻译后的文本含 UTF-8 中文，
    自动切到 tall=true（16px），否则 tall=false（8px）；setTextNum 强制 8px。
    仅 GameScene 的 wordSprites[0..7] 启用，Combo/Streak[8..11] 保持 8px。

    tile 布局（避开 640..647 finesse、912..980 背景阴影块）：
      wordSprites 交替 24/12 tiles：672..887
        标签位 [0,2,4,6] 各 24 tiles，数值位 [1,3,5,7] 各 12 tiles
      creditSprites：576..611（原 816..851 迁出）
    行距：16px 标签占 16px 高，数值 y 下移一行避免重叠。
    """
    menu_h = os.path.join(src, "include", "menu.h")
    menu_sys = os.path.join(src, "source", "menuSystem.cpp")
    game_cpp = os.path.join(src, "source", "game.cpp")

    # 1. menu.h：新增 autoTallCjk 字段与 setter
    replace_once(menu_h,
                 "    bool tall = false;  // 菜单大字：32x16 sprite + 16x16 点阵\n"
                 "    void setTall(bool t) { tall = t; }\n",
                 "    bool tall = false;  // 菜单大字：32x16 sprite + 16x16 点阵\n"
                 "    bool autoTallCjk = false;  // 游戏内 HUD：中文标签自动 16px，数字保持 8px\n"
                 "    void setTall(bool t) { tall = t; }\n"
                 "    void setAutoTallCjk(bool v) { autoTallCjk = v; }\n",
                 "menu.h: autoTallCjk 字段")

    # 2. menuSystem.cpp：cnHasCjk 辅助 + 改造 setText / setTextNum
    cjk_helper = (
        "// 判断 UTF-8 文本是否含中文（首字节 >= 0xC0），用于 HUD 中文标签自动大字\n"
        "static bool cnHasCjk(const std::string& s) {\n"
        "    for (unsigned char c : s)\n"
        "        if (c >= 0xC0) return true;\n"
        "    return false;\n"
        "}\n\n"
    )
    replace_once(menu_sys,
                 "void WordSprite::setText(const std::string& _text) {\n",
                 cjk_helper + "void WordSprite::setText(const std::string& _text) {\n",
                 "menuSystem.cpp: cnHasCjk 辅助")

    replace_once(menu_sys,
                 "void WordSprite::setText(const std::string& _text) {\n"
                 "    if (_text == text)\n"
                 "        return;\n"
                 "\n"
                 "    text = _text;\n"
                 "\n"
                 "    if (text.empty()) {\n"
                 "        clearSpriteTiles(startTiles, (big) ? 20 : 12, 1);\n"
                 "        return;\n"
                 "    }\n"
                 "\n"
                 "    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);\n"
                 "\n"
                 "    clearSpriteTiles(startTiles,\n"
                 "                     tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);\n"
                 "\n"
                 "    if (tall) naprintSpriteBig(text, startTiles);\n"
                 "    else naprintSprite(text, startTiles);\n"
                 "}\n",
                 "void WordSprite::setText(const std::string& _text) {\n"
                 "    bool newTall = autoTallCjk ? cnHasCjk(cnTranslate(_text)) : tall;\n"
                 "    if (_text == text && newTall == tall)\n"
                 "        return;\n"
                 "\n"
                 "    text = _text;\n"
                 "    tall = newTall;\n"
                 "\n"
                 "    if (text.empty()) {\n"
                 "        clearSpriteTiles(startTiles,\n"
                 "                         autoTallCjk ? (big ? 40 : 24)\n"
                 "                                     : ((big) ? 20 : 12), 1);\n"
                 "        return;\n"
                 "    }\n"
                 "\n"
                 "    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);\n"
                 "\n"
                 "    clearSpriteTiles(startTiles,\n"
                 "                     autoTallCjk ? (big ? 40 : 24)\n"
                 "                                 : (tall ? (big ? 40 : 24)\n"
                 "                                         : ((big) ? 20 : 12)), 1);\n"
                 "\n"
                 "    if (tall) naprintSpriteBig(text, startTiles);\n"
                 "    else naprintSprite(text, startTiles);\n"
                 "}\n",
                 "menuSystem.cpp: setText autoTallCjk")

    replace_once(menu_sys,
                 "void WordSprite::setTextNum(int n) {\n"
                 "    char buff[64];\n"
                 "    posprintf(buff, \"%d\", n);\n"
                 "\n"
                 "    std::string _text = buff;\n"
                 "    if (_text == text)\n"
                 "        return;\n"
                 "\n"
                 "    text = _text;\n"
                 "\n"
                 "    if (text.empty()) {\n"
                 "        clearSpriteTiles(startTiles, (big) ? 20 : 12, 0);\n"
                 "        return;\n"
                 "    }\n"
                 "\n"
                 "    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);\n"
                 "\n"
                 "    clearSpriteTiles(startTiles,\n"
                 "                     tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);\n"
                 "\n"
                 "    if (tall) naprintSpriteBig(text, startTiles);\n"
                 "    else naprintSprite(text, startTiles);\n"
                 "}\n",
                 "void WordSprite::setTextNum(int n) {\n"
                 "    char buff[64];\n"
                 "    posprintf(buff, \"%d\", n);\n"
                 "\n"
                 "    std::string _text = buff;\n"
                 "    if (_text == text && !(autoTallCjk && tall))\n"
                 "        return;\n"
                 "\n"
                 "    text = _text;\n"
                 "    if (autoTallCjk) tall = false;\n"
                 "\n"
                 "    if (text.empty()) {\n"
                 "        clearSpriteTiles(startTiles,\n"
                 "                         autoTallCjk ? (big ? 40 : 24)\n"
                 "                                     : ((big) ? 20 : 12), 0);\n"
                 "        return;\n"
                 "    }\n"
                 "\n"
                 "    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);\n"
                 "\n"
                 "    clearSpriteTiles(startTiles,\n"
                 "                     autoTallCjk ? (big ? 40 : 24)\n"
                 "                                 : (tall ? (big ? 40 : 24)\n"
                 "                                         : ((big) ? 20 : 12)), 1);\n"
                 "\n"
                 "    if (tall) naprintSpriteBig(text, startTiles);\n"
                 "    else naprintSprite(text, startTiles);\n"
                 "}\n",
                 "menuSystem.cpp: setTextNum autoTallCjk")

    # 3. game.cpp GameScene::init：交替 tile 布局 + 启用 autoTallCjk
    replace_once(game_cpp,
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++)\n"
                 "        wordSprites[i].setup(i, 40 + i * 3, 672 + i * 12, false);\n"
                 "\n"
                 "    for (int i = 0; i < 3; i++)\n"
                 "        creditSprites[i].setup(i, 90 + i * 3, 672 + (MAX_WORD_SPRITES + i) * 12,\n"
                 "                               false);\n",
                 "    // HUD 中文标签 16px（24 tiles），数字 8px（12 tiles）；\n"
                 "    // 交替布局 672..887，避开 640..647 与 912..980 背景阴影块\n"
                 "    static const int hudTiles[MAX_WORD_SPRITES] = {\n"
                 "        672, 696, 708, 732, 744, 768, 780, 804, 816, 840, 852, 876};\n"
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++) {\n"
                 "        wordSprites[i].setup(i, 40 + i * 3, hudTiles[i], false);\n"
                 "        if (i < 8) wordSprites[i].setAutoTallCjk(true);\n"
                 "    }\n"
                 "\n"
                 "    for (int i = 0; i < 3; i++)\n"
                 "        creditSprites[i].setup(i, 90 + i * 3, 576 + i * 12, false);\n",
                 "game.cpp: GameScene::init HUD tile 布局")

    # 4. game.cpp showTimer：Finesse 数值与 handlingTest 三行下移避让
    replace_in_func(game_cpp, "void GameScene::showTimer() {",
                    "        wordSprites[5].setTextNum(game->finesseFaults);\n"
                    "        wordSprites[5].show(9 * 8 - wordSprites[5].width, 15 * 8, 15);",
                    "        wordSprites[5].setTextNum(game->finesseFaults);\n"
                    "        wordSprites[5].show(9 * 8 - wordSprites[5].width, 16 * 8, 15);",
                    "game.cpp: showTimer Finesse 数值 y")
    replace_in_func(game_cpp, "void GameScene::showTimer() {",
                    "            wordSprites[1].show(x * 8, 2 * 8, 15);",
                    "            wordSprites[1].show(x * 8, 3 * 8, 15);",
                    "game.cpp: showTimer handlingTest 按键 y")
    replace_in_func(game_cpp, "void GameScene::showTimer() {",
                    "            wordSprites[2].setText(\"to exit\");\n"
                    "            wordSprites[2].show(x * 8, 3 * 8, 15);",
                    "            wordSprites[2].setText(\"to exit\");\n"
                    "            wordSprites[2].show(x * 8, 5 * 8, 15);",
                    "game.cpp: showTimer handlingTest to exit y")

    # 5. game.cpp showText：各数值下移一行，避免与 16px 中文标签重叠
    hud_y_fixes = [
        ("                wordSprites[3].setTextNum(game->level);\n"
         "                wordSprites[3].show(9 * 8 - wordSprites[3].width, 15 * 8, 15);",
         "                wordSprites[3].setTextNum(game->level);\n"
         "                wordSprites[3].show(9 * 8 - wordSprites[3].width, 16 * 8, 15);",
         "game.cpp: showText Marathon Level 数值 y"),
        ("        wordSprites[1].setTextNum(game->pieceCounter);\n"
         "        wordSprites[1].show(9 * 8 - wordSprites[1].width, 15 * 8, 15);",
         "        wordSprites[1].setTextNum(game->pieceCounter);\n"
         "        wordSprites[1].show(9 * 8 - wordSprites[1].width, 16 * 8, 15);",
         "game.cpp: showText Dig Pieces 数值 y"),
        ("        wordSprites[7].setTextNum(n);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 18 * 8, 15);",
         "        wordSprites[7].setTextNum(n);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 19 * 8, 15);",
         "game.cpp: showText Lines 数值 y"),
        ("        wordSprites[7].setText(str);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 18 * 8, 15);",
         "        wordSprites[7].setText(str);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 19 * 8, 15);",
         "game.cpp: showText Blitz 数值 y"),
        ("        wordSprites[7].setTextNum(game->linesSent);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 18 * 8, 15);",
         "        wordSprites[7].setTextNum(game->linesSent);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 19 * 8, 15);",
         "game.cpp: showText Attack 数值 y"),
        ("        wordSprites[5].setTextNum(game->linesCleared);\n"
         "        wordSprites[5].show(9 * 8 - wordSprites[5].width, 15 * 8, 15);",
         "        wordSprites[5].setTextNum(game->linesCleared);\n"
         "        wordSprites[5].show(9 * 8 - wordSprites[5].width, 16 * 8, 15);",
         "game.cpp: showText Zen Lines 数值 y"),
        ("        wordSprites[7].setTextNum(game->linesCleared +\n"
         "                                  savefile->boards.zenLines);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 18 * 8, 15);",
         "        wordSprites[7].setTextNum(game->linesCleared +\n"
         "                                  savefile->boards.zenLines);\n"
         "        wordSprites[7].show(9 * 8 - wordSprites[7].width, 19 * 8, 15);",
         "game.cpp: showText Zen Total 数值 y"),
    ]
    for old, new, label in hud_y_fixes:
        replace_in_func(game_cpp, "void GameScene::showText() {", old, new, label)


def patch_fix_scene_word_sprites(src):
    """根治暂停/结算界面撕裂重复：

    GameScene 的 wordSprites[0..11] 被三处复用：
      - HUD：中文标签 16px(24 tiles)、数值 8px(12 tiles) -> 交替 24/12 布局
      - 暂停菜单：全中文 16px -> 每项都需 24 tiles
      - 结算选项：全中文 16px -> 每项都需 24 tiles
    交替布局里奇数槽位仅 12 tiles，暂停/结算的全中文菜单项挤进去就互相覆盖，
    造成撕裂与重复。因此在 menu.h 注入双布局切换函数：进入暂停/结算时切到
    均匀 24 tiles 布局，退出暂停时恢复 HUD 布局，并清空 text 强制重绘。
    同时重排暂停菜单与结算选项的行距，适配 16px 大字。
    """
    menu_h = os.path.join(src, "include", "menu.h")
    game_cpp = os.path.join(src, "source", "game.cpp")
    menus_cpp = os.path.join(src, "source", "menus.cpp")

    # 1. menu.h 末尾注入布局切换辅助函数
    helper = (
        "\n// GameScene 的 wordSprites 双布局：HUD 交替 24/12，暂停/结算均匀 24。\n"
        "// 切换时清空 text 强制下次 setText 重绘到新 startTiles。\n"
        "inline void setupGameSceneWordSprites(WordSprite* ws, bool menuLayout) {\n"
        "    static const int hudTiles[12] = {\n"
        "        672, 696, 708, 732, 744, 768, 780, 804, 816, 840, 852, 876};\n"
        "    if (menuLayout) {\n"
        "        // 0..6 均匀 24 tiles: 648..815，避开 640..647 与 831+ 特效区\n"
        "        for (int i = 0; i < 7; i++) {\n"
        "            ws[i].setup(i, 40 + i * 3, 648 + i * 24, false);\n"
        "            ws[i].setAutoTallCjk(false);\n"
        "            ws[i].setTall(true);\n"
        "            ws[i].text = \"\";\n"
        "        }\n"
        "        // 7..11 供多人结算 ready/scoreboard，12 tiles 均匀避开背景块\n"
        "        for (int i = 7; i < MAX_WORD_SPRITES; i++) {\n"
        "            ws[i].setup(i, 40 + i * 3, 816 + (i - 7) * 12, false);\n"
        "            ws[i].setAutoTallCjk(false);\n"
        "            ws[i].setTall(false);\n"
        "            ws[i].text = \"\";\n"
        "        }\n"
        "    } else {\n"
        "        for (int i = 0; i < MAX_WORD_SPRITES; i++) {\n"
        "            ws[i].setup(i, 40 + i * 3, hudTiles[i], false);\n"
        "            ws[i].setAutoTallCjk(i < 8);\n"
        "            ws[i].setTall(false);\n"
        "            ws[i].text = \"\";\n"
        "        }\n"
        "    }\n"
        "}\n"
    )
    txt = open(menu_h, encoding="utf-8").read()
    assert "setupGameSceneWordSprites" not in txt
    open(menu_h, "w", encoding="utf-8").write(txt + helper)
    print("打补丁: menu.h: setupGameSceneWordSprites 双布局")

    # 2. game.cpp GameScene::init：改用辅助函数设 HUD 布局
    replace_once(game_cpp,
                 "    // HUD 中文标签 16px（24 tiles），数字 8px（12 tiles）；\n"
                 "    // 交替布局 672..887，避开 640..647 与 912..980 背景阴影块\n"
                 "    static const int hudTiles[MAX_WORD_SPRITES] = {\n"
                 "        672, 696, 708, 732, 744, 768, 780, 804, 816, 840, 852, 876};\n"
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++) {\n"
                 "        wordSprites[i].setup(i, 40 + i * 3, hudTiles[i], false);\n"
                 "        if (i < 8) wordSprites[i].setAutoTallCjk(true);\n"
                 "    }\n",
                 "    setupGameSceneWordSprites(wordSprites, false);\n",
                 "game.cpp: GameScene::init HUD 布局")

    # 3. menus.cpp pauseMenu 入口切到菜单布局
    replace_once(menus_cpp,
                 "    clearText();\n"
                 "    setSmallTextArea(220, 1 + (savefile->settings.aspectRatio != 0), 1, 12, 20);\n"
                 "\n"
                 "    for (auto& wordSprite : wordSprites)\n"
                 "        wordSprite.hide();\n",
                 "    clearText();\n"
                 "    setSmallTextArea(220, 1 + (savefile->settings.aspectRatio != 0), 1, 12, 20);\n"
                 "\n"
                 "    setupGameSceneWordSprites(wordSprites, true);\n"
                 "    for (auto& wordSprite : wordSprites)\n"
                 "        wordSprite.hide();\n",
                 "menus.cpp: pauseMenu 切菜单布局")

    # 4. menus.cpp pauseMenu 退出恢复 HUD 布局（2 处 paused=false; break;）
    replace_exact(menus_cpp,
                  "                if (n == 0) {\n"
                  "                    sfx(SFX_MENUCONFIRM);\n"
                  "                    clearText();\n"
                  "                    paused = false;\n"
                  "                    break;\n"
                  "                }",
                  "                if (n == 0) {\n"
                  "                    sfx(SFX_MENUCONFIRM);\n"
                  "                    clearText();\n"
                  "                    setupGameSceneWordSprites(wordSprites, false);\n"
                  "                    updateText();\n"
                  "                    paused = false;\n"
                  "                    break;\n"
                  "                }",
                  "menus.cpp: pauseMenu 确认继续恢复 HUD", expect=1)
    replace_exact(menus_cpp,
                  "        if (key_hit(k.pause) && confirmHoldAction < 0) {\n"
                  "            sfx(SFX_MENUCONFIRM);\n"
                  "            clearText();\n"
                  "            // updateText();\n"
                  "            paused = false;\n"
                  "            break;\n"
                  "        }",
                  "        if (key_hit(k.pause) && confirmHoldAction < 0) {\n"
                  "            sfx(SFX_MENUCONFIRM);\n"
                  "            clearText();\n"
                  "            setupGameSceneWordSprites(wordSprites, false);\n"
                  "            updateText();\n"
                  "            paused = false;\n"
                  "            break;\n"
                  "        }",
                  "menus.cpp: pauseMenu 按暂停恢复 HUD", expect=1)

    # 5. menus.cpp pauseMenu 选项行距 16px -> 20px（16px 字 + 4px 间隙）
    replace_once(menus_cpp,
                 "            wordSprites[1 + optionsCounter].show(\n"
                 "                15 * 8 - wordSprites[1 + optionsCounter].width / 2,\n"
                 "                (optionsHeight + optionsCounter * 2) * 8,\n"
                 "                15 - !(selection == optionsCounter));",
                 "            wordSprites[1 + optionsCounter].show(\n"
                 "                15 * 8 - wordSprites[1 + optionsCounter].width / 2,\n"
                 "                optionsHeight * 8 + optionsCounter * 20,\n"
                 "                15 - !(selection == optionsCounter));",
                 "menus.cpp: 暂停选项行距 20px")
    replace_once(menus_cpp,
                 "            sprite_set_pos(cursorSprites[i], x,\n"
                 "                           ((optionsHeight + selection * 2) * 8) - 5);",
                 "            sprite_set_pos(cursorSprites[i], x,\n"
                 "                           optionsHeight * 8 + selection * 20 - 5);",
                 "menus.cpp: 暂停光标行距 20px")

    # 6. menus.cpp endScreenSetup 入口切到菜单布局
    replace_once(menus_cpp,
                 "    for (auto& wordSprite : wordSprites)\n"
                 "        wordSprite.hide();\n"
                 "\n"
                 "    if (!ended)\n"
                 "        endAnimation();\n",
                 "    setupGameSceneWordSprites(wordSprites, true);\n"
                 "    for (auto& wordSprite : wordSprites)\n"
                 "        wordSprite.hide();\n"
                 "\n"
                 "    if (!ended)\n"
                 "        endAnimation();\n",
                 "menus.cpp: endScreenSetup 切菜单布局")

    # 7. 结算选项改为每项单行 16px 大字（原每组两词上下 8px 行距会重叠）
    replace_once(menus_cpp,
                 "    const int optionOffset = finalMatch ? 3 : 0;\n"
                 "    wordSprites[1].setText(finalMatch ? \"View\" : \"Play\");\n"
                 "    wordSprites[1].show(12 * 8, (optionsHeight + optionOffset + counter) * 8,\n"
                 "                        14);\n"
                 "    wordSprites[2].setText(finalMatch ? \"Results\" : \"Again\");\n"
                 "    wordSprites[2].show(14 * 8,\n"
                 "                        (optionsHeight + optionOffset + counter + 1) * 8, 14);\n"
                 "#ifndef MULTIBOOT\n"
                 "    if (!finalMatch)\n"
                 "        counter += 3;\n"
                 "#endif\n"
                 "\n"
                 "    if (!multiplayer) {\n"
                 "        wordSprites[3].setText(\"Change\");\n"
                 "        wordSprites[3].show(12 * 8, (optionsHeight + counter) * 8, 14);\n"
                 "        wordSprites[4].setText(\"Options\");\n"
                 "        wordSprites[4].show(14 * 8, (optionsHeight + counter + 1) * 8, 14);\n"
                 "\n"
                 "        counter += 3;\n"
                 "    } else {\n"
                 "        showReadyPlayers();\n"
                 "        showScoreboard();\n"
                 "    }\n"
                 "#ifndef MULTIBOOT\n"
                 "    if (!finalMatch) {\n"
                 "        wordSprites[5].setText(\"Main\");\n"
                 "        wordSprites[5].show(12 * 8, (optionsHeight + counter) * 8, 14);\n"
                 "        wordSprites[6].setText(\"Menu\");\n"
                 "        wordSprites[6].show(14 * 8, (optionsHeight + counter + 1) * 8, 14);\n"
                 "    }\n"
                 "#endif\n",
                 "    const int optionOffset = finalMatch ? 3 : 0;\n"
                 "    auto showEndOption = [&](int idx, const char* text, int row) {\n"
                 "        wordSprites[idx].setText(text);\n"
                 "        wordSprites[idx].show(\n"
                 "            120 - wordSprites[idx].width / 2,\n"
                 "            optionsHeight * 8 + optionOffset + row * 24, 14);\n"
                 "    };\n"
                 "    showEndOption(1, finalMatch ? \"View Results\" : \"Play Again\", 0);\n"
                 "#ifndef MULTIBOOT\n"
                 "    if (!finalMatch)\n"
                 "        counter += 1;\n"
                 "#endif\n"
                 "\n"
                 "    if (!multiplayer) {\n"
                 "        showEndOption(2, \"Change Options\", counter);\n"
                 "        counter += 1;\n"
                 "    } else {\n"
                 "        showReadyPlayers();\n"
                 "        showScoreboard();\n"
                 "    }\n"
                 "#ifndef MULTIBOOT\n"
                 "    if (!finalMatch) {\n"
                 "        showEndOption(3, \"Main Menu\", counter);\n"
                 "    }\n"
                 "#endif\n",
                 "menus.cpp: showEndScreenOptions 单行大字")

    # 8. control() 里结算选项绘制同步改为单行大字
    replace_once(menus_cpp,
                 "        int counter = 0;\n"
                 "\n"
                 "        wordSprites[1].show(12 * 8,\n"
                 "                            (optionsHeight + optionOffset + counter) * 8,\n"
                 "                            14 + (selection == 0));\n"
                 "        wordSprites[2].show(14 * 8,\n"
                 "                            (optionsHeight + optionOffset + counter + 1) * 8,\n"
                 "                            14 + (selection == 0));\n"
                 "        counter += 3;\n"
                 "\n"
                 "        if (!multiplayer) {\n"
                 "            wordSprites[3].show(12 * 8, (optionsHeight + counter) * 8,\n"
                 "                                14 + (selection == 1));\n"
                 "            wordSprites[4].show(14 * 8, (optionsHeight + counter + 1) * 8,\n"
                 "                                14 + (selection == 1));\n"
                 "            counter += 3;\n"
                 "        }\n"
                 "\n"
                 "        if (!finalMatch) {\n"
                 "            wordSprites[5].show(12 * 8, (optionsHeight + counter) * 8,\n"
                 "                                14 + (selection == 1 + !multiplayer));\n"
                 "            wordSprites[6].show(14 * 8, (optionsHeight + counter + 1) * 8,\n"
                 "                                14 + (selection == 1 + !multiplayer));\n"
                 "        }\n",
                 "        int counter = 0;\n"
                 "        auto showEndOptLine = [&](int idx, int row, int sel) {\n"
                 "            wordSprites[idx].show(\n"
                 "                120 - wordSprites[idx].width / 2,\n"
                 "                optionsHeight * 8 + optionOffset + row * 24,\n"
                 "                14 + (selection == sel));\n"
                 "        };\n"
                 "        showEndOptLine(1, 0, 0);\n"
                 "        if (!finalMatch)\n"
                 "            counter += 1;\n"
                 "\n"
                 "        if (!multiplayer) {\n"
                 "            showEndOptLine(2, counter, 1);\n"
                 "            counter += 1;\n"
                 "        }\n"
                 "\n"
                 "        if (!finalMatch) {\n"
                 "            showEndOptLine(3, counter, 1 + !multiplayer);\n"
                 "        }\n",
                 "menus.cpp: control 结算选项单行大字")

    # 9. control() 结算光标 y 对齐到 24px 行距
    replace_once(menus_cpp,
                 "        sprite_set_pos(cursorSprite, x,\n"
                 "                       ((optionsHeight + optionOffset + selection * 3) * 8) -\n"
                 "                           5);",
                 "        sprite_set_pos(cursorSprite, x,\n"
                 "                       optionsHeight * 8 + optionOffset + selection * 24 - 5);",
                 "menus.cpp: 结算光标 24px 行距")


def patch_title_scene_big(src):
    """初始界面（TitleScene）字体改 16px：
    wordSprites[0..2]（请按/任意键/调试版本）、versionText（v4.2.0）、
    nameText（akouzoukos）全部切到 16px 大字，重排 tile 区间 256..375
    与底部两行 y 坐标，避免 16px 字超出屏幕底。
    """
    title_cpp = os.path.join(src, "source", "screenTitle.cpp")

    replace_once(title_cpp,
                 "    clearSpriteTiles(256, 12 * MAX_WORD_SPRITES, 1);\n"
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++)\n"
                 "        wordSprites[i].setup(i, 64 + i * 3, 256 + i * 12, false);\n"
                 "\n"
                 "    wordSprites[0].setText(\"Press Any\");\n"
                 "    wordSprites[1].setText(\"Button\");\n"
                 "\n"
                 "    versionText.setText(\"v\" APOTRIS_VERSION);\n"
                 "\n"
                 "#ifndef NO_DIAGNOSE\n"
                 "    wordSprites[2].setText(\"DEBUG BUILD\");\n"
                 "#endif\n"
                 "\n"
                 "    nameText.setText(\"akouzoukos\");\n",
                 "    clearSpriteTiles(256, 256, 1);\n"
                 "    for (int i = 0; i < MAX_WORD_SPRITES; i++)\n"
                 "        wordSprites[i].setup(i, 64 + i * 3, 256 + i * 12, false);\n"
                 "    // 初始界面 16px 大字：0..2 均匀 24 tiles，低位给 version/name\n"
                 "    wordSprites[0].setup(0, 64, 256, false);\n"
                 "    wordSprites[1].setup(1, 67, 280, false);\n"
                 "    wordSprites[2].setup(2, 70, 304, false);\n"
                 "    for (int i = 0; i < 3; i++) wordSprites[i].setTall(true);\n"
                 "    // 中文「调试版本」保持 16px，英文版本号与作者名沿用原版 8px\n"
                 "    versionText.setup(0, 20, 328, false);\n"
                 "    versionText.setTall(false);\n"
                 "    nameText.setup(0, 23, 352, false);\n"
                 "    nameText.setTall(false);\n"
                 "\n"
                 "    wordSprites[0].setText(\"Press Any\");\n"
                 "    wordSprites[1].setText(\"Button\");\n"
                 "\n"
                 "    versionText.setText(\"v\" APOTRIS_VERSION);\n"
                 "\n"
                 "#ifndef NO_DIAGNOSE\n"
                 "    wordSprites[2].setText(\"DEBUG BUILD\");\n"
                 "#endif\n"
                 "\n"
                 "    nameText.setText(\"akouzoukos\");\n",
                 "TitleScene::init 16px 大字")

    replace_once(title_cpp,
                 "    const int y = 160 - (1) * 8;\n"
                 "    versionText.show(0, y, 15);\n"
                 "    nameText.show(240 - nameText.width, y, 15);\n"
                 "\n"
                 "#ifndef NO_DIAGNOSE\n"
                 "    wordSprites[2].show(0, y - 8, 15);\n"
                 "#endif\n",
                 "    // 16px 大字：底部两行各占 16px，避免越出 160 高屏幕\n"
                 "    const int y = 160 - 16;\n"
                 "    versionText.show(0, y, 15);\n"
                 "    nameText.show(240 - nameText.width, y, 15);\n"
                 "\n"
                 "#ifndef NO_DIAGNOSE\n"
                 "    wordSprites[2].show(0, y - 16, 15);\n"
                 "#endif\n",
                 "TitleScene::draw 底部两行 y")

    replace_once(title_cpp,
                 "        wordSprites[0].show((240 - w) / 2, 14 * 8, 15);\n"
                 "        wordSprites[1].show((240 - w) / 2 + wordSprites[0].width + 6, 14 * 8,\n"
                 "                            15);\n",
                 "        wordSprites[0].show((240 - w) / 2, 12 * 8, 15);\n"
                 "        wordSprites[1].show((240 - w) / 2 + wordSprites[0].width + 6, 12 * 8,\n"
                 "                            15);\n",
                 "TitleScene::draw Press Any y")


def patch_countdown_big(src):
    """游戏开始倒计时提示改 16px 大字并消除重复/位移：
    原版 aprint("READY?")/aprint("  GO  ") 走 8px tilemap，且带前导空格导致
    中文"开始"位移、与旧提示叠加产生残影。改为每帧先清提示区，再用带缓存的
    aprintBig 画 16px 居中大字。
    """
    game_cpp = os.path.join(src, "source", "game.cpp")
    replace_once(game_cpp,
                 "        if (timer < timerMax / 3) {\n"
                 "            aprint(\"READY?\", pos.x / 8 + 2, pos.y / 8 + 10);\n"
                 "            if (timer == 1 && savefile->settings.announcer) {\n"
                 "                sfx(SFX_READY);\n"
                 "            }\n"
                 "        } else if (timer < 2 * timerMax / 3) {\n"
                 "            aprint(\"READY?\", pos.x / 8 + 2, pos.y / 8 + 10);\n"
                 "            if ((key_is_down(KEY_L) && key_is_down(KEY_R)) ||\n"
                 "                key_is_down(savefile->settings.menuKeys.reset)) {\n"
                 "                playAgain = true;\n"
                 "                break;\n"
                 "            }\n"
                 "        } else {\n"
                 "            aprint(\"  GO  \", pos.x / 8 + 2, pos.y / 8 + 10);\n"
                 "            if (timer == 2 * timerMax / 3 && savefile->settings.announcer &&\n"
                 "                !interrupted)\n"
                 "                sfx(SFX_GO);\n"
                 "        }\n",
                 "        // 16px 大字倒计时提示：每帧清空计时器行以下的整个文字层，\n"
                 "        // 彻底消除左侧 Hold 框附近残留的「准备」与重复提示\n"
                 "        // aprintBig 的 palette 与 aprintColor 一致（0=主字体调色板15，1=次要14）\n"
                 "        aprintClearArea(0, 2, 30, 18);\n"
                 "        if (timer < 2 * timerMax / 3) {\n"
                 "            int w = (getVariableWidthBig(\"READY?\") + 7) / 8;\n"
                 "            aprintBig(\"READY?\", 15 - w / 2, 10, 0);\n"
                 "            if (timer == 1 && savefile->settings.announcer) {\n"
                 "                sfx(SFX_READY);\n"
                 "            }\n"
                 "            if (timer >= timerMax / 3 &&\n"
                 "                ((key_is_down(KEY_L) && key_is_down(KEY_R)) ||\n"
                 "                 key_is_down(savefile->settings.menuKeys.reset))) {\n"
                 "                playAgain = true;\n"
                 "                break;\n"
                 "            }\n"
                 "        } else {\n"
                 "            int w = (getVariableWidthBig(\"GO\") + 7) / 8;\n"
                 "            aprintBig(\"GO\", 15 - w / 2, 10, 0);\n"
                 "            if (timer == 2 * timerMax / 3 && savefile->settings.announcer &&\n"
                 "                !interrupted)\n"
                 "                sfx(SFX_GO);\n"
                 "        }\n",
                 "game.cpp: countdown 16px 大字提示")


def patch_game_hints_big(src):
    """左上角统计/曲目按键提示 + 右下角「正在播放：曲目」改 16px 原生点阵大字。

    原版 showStats(!moreStats) 用 aprints() 在 smallTextArea 里画 3x5 小字 +
    8px 汉字（"Press L / 查看统计"、"Press - / 跳过曲目"），与 16px 主菜单和
    16px 中文 HUD 标签明显不协调。改为使用带缓存的 aprintBig() 画 16px 大字。

    布局（tilemap 29，每字 2x2 tiles）：
      - 左上角 x=0..9, row=2..9（像素 y=16..80），避开计时器 row=1 与 Hold 框 row>=10
        row 2..3: 按 L      row 4..5: 查看统计
        row 6..7: 按 -      row 8..9: 跳过曲目 / 观看回放
      - 右下角 x=14..29, row=16..19（像素 y=128..160）
        row 16..17: 正在播放：   row 18..19: 曲目名
    调色板：aprintBig 的 palette 与 aprintColor 一致（0=主字体15，1=次要14）。
    """
    menus_cpp = os.path.join(src, "source", "menus.cpp")

    # 1. showStats(!moreStats)：3x5 小字 + 8px 汉字 -> 16px 大字
    replace_once(menus_cpp,
"""    if (!moreStats) {
        aprints("Press " +
                    getStringFromKey(savefile->settings.menuKeys.special1),
                0, 0, 2);
        aprints("for Stats", 0, 7, 2);

        if (end && !(multiplayer || game->gameMode == BATTLE)) {
            if (game->replayElligible) {
                aprints("Press " + getStringFromKey(
                                       savefile->settings.menuKeys.special2),
                        0, 21, 2);
                aprints("for Replay", 0, 28, 2);
            } else {
                aprints("Replay", 0, 21, 1);
                aprints("not available", 0, 28, 1);
            }
        } else if (game->gameMode != TRAINING) {
            std::string keyString =
                getStringFromKey(savefile->settings.menuKeys.special3);

            std::transform(keyString.begin(), keyString.end(),
                           keyString.begin(), ::toupper);

            aprints("Press " + keyString, 0, 21, 2);
            aprints("to Skip Track", 0, 28, 2);
        }

        if (!end && savefile->settings.journey) {
            aprints("Hold " +
                        getStringFromKey(savefile->settings.menuKeys.special1),
                    0, 42, 2);
            aprints("to save graphics", 0, 49, 2);

            aprints("Hold " +
                        getStringFromKey(savefile->settings.menuKeys.special2),
                    0, 61, 2);
            aprints("to reset graphics", 0, 70, 2);
        }

        return;
    }
""",
"""    if (!moreStats) {
        // 16px 大字提示：tilemap 29 左上区域 (x=0..9, row=2..9)，
        // 避开计时器 (row=1) 与 Hold 框 (row>=10)；每 2 行一条 16px 提示
        aprintClearArea(0, 2, 10, 8);
        aprintBig("Press " +
                      getStringFromKey(savefile->settings.menuKeys.special1),
                  0, 2, 0);
        aprintBig("for Stats", 0, 4, 0);

        if (end && !(multiplayer || game->gameMode == BATTLE)) {
            if (game->replayElligible) {
                aprintBig("Press " + getStringFromKey(
                                         savefile->settings.menuKeys.special2),
                          0, 6, 0);
                aprintBig("for Replay", 0, 8, 0);
            } else {
                aprintBig("Replay", 0, 6, 1);
                aprintBig("not available", 0, 8, 1);
            }
        } else if (game->gameMode != TRAINING && !savefile->settings.journey) {
            std::string keyString =
                getStringFromKey(savefile->settings.menuKeys.special3);

            std::transform(keyString.begin(), keyString.end(),
                           keyString.begin(), ::toupper);

            aprintBig("Press " + keyString, 0, 6, 0);
            aprintBig("to Skip Track", 0, 8, 0);
        }

        if (!end && savefile->settings.journey) {
            // 旅程模式：恢复小字区 tilemap 条目，在下方两行叠加 8px 提示
            setSmallTextArea(220, 1 + (savefile->settings.aspectRatio != 0),
                             1, 12, 20);
            aprints("Hold " +
                        getStringFromKey(savefile->settings.menuKeys.special1),
                    0, 42, 2);
            aprints("to save graphics", 0, 49, 2);

            aprints("Hold " +
                        getStringFromKey(savefile->settings.menuKeys.special2),
                    0, 61, 2);
            aprints("to reset graphics", 0, 70, 2);
        }

        return;
    }
""",
                 "menus.cpp: showStats 左上角统计/曲目提示 16px")

    # 2. 三处切换详细统计的入口：清掉 16px 按键提示，并恢复小字区 tilemap 条目
    def stats_clear_lines(indent):
        return (
            f"{indent}if (showingStats) {{\n"
            f"{indent}    // 切到详细统计：清掉 16px 提示并恢复小字区 tilemap 条目\n"
            f"{indent}    aprintClearArea(0, 2, 10, 8);\n"
            f"{indent}    setSmallTextArea(220,\n"
            f"{indent}                     1 + (savefile->settings.aspectRatio != 0),\n"
            f"{indent}                     1, 12, 20);\n"
            f"{indent}}}\n"
        )

    replace_once(menus_cpp,
"""        if (key_hit(k.special1)) {
            sfx(SFX_MENUCONFIRM);
            showingStats = !showingStats;
            clearSmallText();
            showStats(showingStats, totalTime, ppsStr, true);
""",
"""        if (key_hit(k.special1)) {
            sfx(SFX_MENUCONFIRM);
            showingStats = !showingStats;
""" + stats_clear_lines("            ") +
"""            clearSmallText();
            showStats(showingStats, totalTime, ppsStr, true);
""",
                 "menus.cpp: 结算页详细统计切换时清理 16px 提示")

    replace_once(menus_cpp,
"""            showingStats = !showingStats;
            clearSmallText();
            showStats(showingStats, totalTime, ppsStr, false);
""",
"""            showingStats = !showingStats;
""" + stats_clear_lines("            ") +
"""            clearSmallText();
            showStats(showingStats, totalTime, ppsStr, false);
""",
                 "menus.cpp: 游戏中详细统计切换时清理 16px 提示")

    replace_once(menus_cpp,
"""                if (saveHoldTimer < holdThreshold) {
                    sfx(SFX_MENUCONFIRM);
                    showingStats = !showingStats;
                    clearSmallText();
                    showStats(showingStats, totalTime, ppsStr, false);
""",
"""                if (saveHoldTimer < holdThreshold) {
                    sfx(SFX_MENUCONFIRM);
                    showingStats = !showingStats;
""" + stats_clear_lines("                    ") +
"""                    clearSmallText();
                    showStats(showingStats, totalTime, ppsStr, false);
""",
                 "menus.cpp: 旅程模式详细统计切换时清理 16px 提示")

    # 3. showNowPlaying：右下角「正在播放：曲目」改 16px 大字
    #    原 naprint 每首歌都会从 allocateStart 重新分配 tile，切歌多了会泄漏；
    #    aprintBig 使用缓存字形，同时消除残影与泄漏。
    replace_once(menus_cpp,
"""        std::string label = "Now playing:";
        int lx = rightEdge - getVariableWidth(label);
        if (lx < 0)
            lx = 0;
        naprint(label, lx, 17 * 8);

        int tx = rightEdge - getVariableWidth(trackName);
        if (tx < 0)
            tx = 0;
        naprint(trackName, tx, 18 * 8);
""",
"""        // 16px 大字：右下角两行 (row 16..19)，每帧先清区避免切歌残影
        aprintClearArea(14, 16, 16, 4);

        std::string label = "Now playing:";
        int lx = rightEdge - getVariableWidthBig(label);
        if (lx < 14 * 8)
            lx = 14 * 8;
        aprintBig(label, lx / 8, 16, 0);

        int tx = rightEdge - getVariableWidthBig(trackName);
        if (tx < 14 * 8)
            tx = 14 * 8;
        aprintBig(trackName, tx / 8, 18, 0);
""",
                 "menus.cpp: 正在播放/曲目名 16px 大字")


def patch_end_screen_big(src):
    """游戏结束画面改 16px 大字：
      - showScore() 的 GAME OVER / CLEAR! / TIME! / YOU LOSE / YOU WIN! /
        Lines Sent 标题用 aprintBig 居中显示（数值仍保持 8px 同源字库）
      - main.cpp nameInput() 的 New Record / Name: / Room pass: /
        Pick a unique room / to join/create / DONE / 姓名输入与光标同步 16px
    """
    menus_cpp = os.path.join(src, "source", "menus.cpp")
    main_cpp = os.path.join(src, "source", "main.cpp")

    replace_once(menus_cpp,
"void showScore() {\n",
"""void showScore() {
    auto bigTitle = [](const char* str, int y) {
        int w = (getVariableWidthBig(str) + 7) / 8;
        aprintBig(str, 15 - w / 2, y, 0);
    };
""",
                 "menus.cpp: showScore 16px 标题辅助")

    for old, new, label in [
        ('aprint("YOU LOSE", 11, 3);', 'bigTitle("YOU LOSE", 3);', "YOU LOSE"),
        ('aprint("YOU WIN!", 11, 3);', 'bigTitle("YOU WIN!", 3);', "YOU WIN!"),
        ('aprint("Lines Sent", 10, 7);', 'bigTitle("Lines Sent", 7);', "Lines Sent"),
    ]:
        replace_once(menus_cpp, old, new, "menus.cpp: showScore " + label)

    for eng, ox, expect in [("TIME!", 13, 3), ("CLEAR!", 12, 4),
                            ("GAME OVER", 11, 3)]:
        replace_exact(menus_cpp,
                      'aprint("%s", %d, 3);' % (eng, ox),
                      'bigTitle("%s", 3);' % eng,
                      "menus.cpp: showScore " + eng,
                      expect=expect)

    replace_once(main_cpp,
"    const static int nameHeight = 14;\n",
"""    const static int nameHeight = 14;

    auto bigCenter = [](const char* str, int y) {
        int w = (getVariableWidthBig(str) + 7) / 8;
        aprintBig(str, 15 - w / 2, y, 0);
    };
""",
                 "main.cpp: nameInput 16px 辅助")

    for old, new, label, expect in [
        ('aprint("New Record", 10, 5);',
         'bigCenter("New Record", 5);', "New Record", 1),
        ('aprint("Name: ", 11, nameHeight - 2);',
         'bigCenter("Name: ", nameHeight - 4);', "Name:", 2),
        ('aprint("Room pass: ", 11, nameHeight - 2);',
         'bigCenter("Room pass: ", nameHeight - 4);', "Room pass:", 1),
        ('aprint("Pick a unique room", 6, 5);',
         'bigCenter("Pick a unique room", 5);', "Pick a unique room", 1),
        ('aprint("to join/create", 7, 6);',
         'bigCenter("to join/create", 7);', "to join/create", 1),
        ('aprint("DONE", 14, 16);',
         'bigCenter("DONE", 16);', "DONE", 1),
        ('aprintClearArea(13, nameHeight, 10, 1);',
         'aprintClearArea(13, nameHeight, 10, 2);', "姓名区清屏高度", 1),
        ('aprint(result, 13, nameHeight);',
         'aprintBig(result, 13, nameHeight, 0);', "姓名输入", 1),
        # aprintBig 的 x 是 8px tile 列，16px 大写 ASCII 每字符仍只占 1 tile，
        # 因此光标步进必须是 cursor（不是 cursor*2），否则输入越多偏右越远
        ('aprint("_", 13 + cursor, nameHeight);',
         'aprintBig("_", 13 + cursor, nameHeight, 0);', "输入光标", 3),
    ]:
        replace_exact(main_cpp, old, new, "main.cpp: nameInput " + label, expect=expect)


def patch_cpu_start_big(src):
    """电脑对战等玩法选项页「START / 开始」按钮改 16px 并按实际宽度居中，
    两侧光标随之收拢，避免译成两字中文后偏左且与光标间距过宽。
    """
    spo = os.path.join(src, "source", "screenPlayOptions.cpp")

    # WordSprite::setText 才根据 tall 决定用 8px/16px 字库并计算 width，
    # 所以必须先 setTall(true) 再 setText("START")，否则仍是 8px「开始」且宽度按英文算。
    replace_once(spo,
"""    startSprite.setText("START");
""",
"""    startSprite.setTall(true);
    startSprite.setText("START");
""",
                 "screenPlayOptions.cpp: START 按钮 16px 大字")

    replace_once(spo,
"""        startSprite.show((240 - 43) / 2, 132, 15);
""",
"""        startSprite.show(240 / 2 - startSprite.width / 2, 132, 15);
""",
                 "screenPlayOptions.cpp: START 按实际宽度居中")

    replace_once(spo,
"""                int x =
                    240 / 2 - ((43 + 8) / 2 + offset + 4) * ((i) ? -1 : 1) - 10;
""",
"""                // 右侧光标相对左侧多减 14（而非 8），补偿仿射精灵的偏移，
                // 使左右光标中心恰好围绕 120 对称，不出现「文字居中、光标偏右」
                int x = 240 / 2 -
                        (startSprite.width / 2 + 12 + offset) * ((i) ? -1 : 1) -
                        ((i) ? 14 : 0);
""",
                 "screenPlayOptions.cpp: START 两侧光标对称收拢")


def patch_confirm_save_big(src):
    """设置后「保存更改？ / 保存 / 不保存」确认页改 16px 大字。
    两个选项按实际宽度并排居中，光标跟随实际宽度定位。
    """
    title_cpp = os.path.join(src, "source", "screenTitle.cpp")

    replace_once(title_cpp,
"""    clearSpriteTiles(256, 12 * 2, 1);
    for (int i = 0; i < 2; i++)
        wordSprites[i].setup(i, 64 + i * 3, 256 + i * 12, false);

    clearTilemap(29);
    naprint("Save changes?", 64, 56);

    wordSprites[0].setText("SAVE");
    wordSprites[0].show(48, 104, 14);

    wordSprites[1].setText("DON'T SAVE");
    wordSprites[1].show(120, 104, 14);

    // backgroundGrid
    setTiles(26, 0, 32 * 32,
             tileBuild(35 * (!savefile->settings.lightMode), false, false, 0));

    setTiles(27, 0, 32 * 32, tileBuild(34, false, false, 0));

    lengths[0] = wordSprites[0].width;
    lengths[1] = wordSprites[1].width;

    pos[0] = 48 + lengths[0] / 2;
    pos[1] = 120 + lengths[1] / 2;
""",
"""    clearSpriteTiles(256, 48, 1);
    for (int i = 0; i < 2; i++) {
        wordSprites[i].setup(i, 64 + i * 3, 256 + i * 24, false);
        wordSprites[i].setTall(true);
    }

    clearTilemap(29);
    {
        int w = (getVariableWidthBig("Save changes?") + 7) / 8;
        aprintBig("Save changes?", 15 - w / 2, 5, 0);
    }

    wordSprites[0].setText("SAVE");
    wordSprites[0].show(70, 104, 14);

    wordSprites[1].setText("DON'T SAVE");
    wordSprites[1].show(70 + wordSprites[0].width + 16, 104, 14);

    // backgroundGrid
    setTiles(26, 0, 32 * 32,
             tileBuild(35 * (!savefile->settings.lightMode), false, false, 0));

    setTiles(27, 0, 32 * 32, tileBuild(34, false, false, 0));

    lengths[0] = wordSprites[0].width;
    lengths[1] = wordSprites[1].width;

    pos[0] = 70 + lengths[0] / 2;
    pos[1] = 70 + lengths[0] + 16 + lengths[1] / 2;
""",
                 "screenTitle.cpp: 保存更改确认页 16px 大字与光标位置")

    s = open(title_cpp, encoding="utf-8").read()
    d0 = s.index("void ConfirmSaveScene::draw() {\n")
    d1 = s.index("void ConfirmSaveScene::update() {", d0)
    draw_body = s[d0:d1]
    old_draw = (
        "    wordSprites[0].show(48, 104, 14 + (cancel == 0));\n"
        "    wordSprites[1].show(120, 104, 14 + (cancel == 1));\n")
    new_draw = (
        "    wordSprites[0].show(70, 104, 14 + (cancel == 0));\n"
        "    wordSprites[1].show(70 + wordSprites[0].width + 16, 104,\n"
        "                        14 + (cancel == 1));\n")
    if draw_body.count(old_draw) != 1:
        raise RuntimeError("ConfirmSaveScene::draw 选项绘制未唯一命中")
    replace_once(title_cpp, draw_body,
                 draw_body.replace(old_draw, new_draw, 1),
                 "screenTitle.cpp: 保存确认选项绘制")
    # 16px 大字下光标呼吸到最内侧时原 +4 会压到文字末列，外扩为 +8 保证最少 2px 间隙
    replace_in_func(title_cpp, "void ConfirmSaveScene::draw() {",
                    "(lengths[cancel] + 8) / 2 + offset + 4",
                    "(lengths[cancel] + 8) / 2 + offset + 8",
                    "screenTitle.cpp: 保存确认光标间距")


def patch_mode_text_big(src):
    """右上角模式/难度（对战、简单、BIG、旋转系统等）改 16px 大字，
    与结算页与左上角提示字号一致，行距同步改为 16px。
    """
    import re
    menus_cpp = os.path.join(src, "source", "menus.cpp")
    s = open(menus_cpp, encoding="utf-8").read()
    start = s.index("void GameScene::showModeText() {\n")
    end = s.index("\nReplay* test = nullptr;", start)
    body = s[start:end]

    helper = (
        "    const int width = (savefile->settings.aspectRatio == 0) ? 240 : 227;\n"
        "    auto bigRightMode = [&](const std::string& txt, int row) {\n"
        "        int w = (getVariableWidthBig(txt) + 7) / 8;\n"
        "        aprintBig(txt, (width - 4) / 8 - w, row, 1);\n"
        "    };\n"
    )
    assert body.count("    const int width = (savefile->settings.aspectRatio == 0) ? 240 : 227;\n") == 1
    new_body = body.replace(
        "    const int width = (savefile->settings.aspectRatio == 0) ? 240 : 227;\n",
        helper, 1)
    # aprintBig 的 y 是 8px tile 行，16px 字高对应 2 行（16px 行距）
    new_body, n = re.subn(
        r"naprintColor\(([^,]+), width - 4 - getVariableWidth\(\1\),\s*counter \* 8,\s*14\)",
        r"bigRightMode(\1, counter * 2)", new_body)
    if n != 7:
        raise RuntimeError("showModeText naprintColor 期望 7 处，实际 %d 处" % n)

    replace_once(menus_cpp, body, new_body, "menus.cpp: showModeText 模式/难度 16px 大字")


def patch_game_options_order(src):
    """游玩模式列表排序：电脑对战、经典、训练 为前三项，其余模式顺延。
    仅调整 gameOptions 展示顺序，不涉及任何内部 key 匹配（均按字符串值判断）。
    """
    st = os.path.join(src, "source", "screenTitle.cpp")
    replace_once(st,
"""const std::list<std::string> gameOptions = {
    "Marathon",     "Sprint",  "Dig",    "Ultra", "Blitz", "Combo",
    "Survival",     "Classic", "Master", "Death", "Zen",
#ifndef SWITCH
    "Multi Battle",
#endif
#ifdef GBA
//"Wireless Pak", "Wired Pak",
#endif
    "CPU Battle",   "Training"};""",
"""const std::list<std::string> gameOptions = {
    "CPU Battle",   "Classic", "Training",
    "Marathon",     "Sprint",  "Dig",    "Ultra", "Blitz", "Combo",
    "Survival",     "Master",  "Death",  "Zen",
#ifndef SWITCH
    "Multi Battle",
#endif
#ifdef GBA
//"Wireless Pak", "Wired Pak",
#endif
};""",
                 "screenTitle.cpp: gameOptions 电脑对战/经典/训练置顶")


def patch_cursor_symbols(src):
    """把各场景 getCursor() 中开关类的 [text] 统一为 <text>，与左右选择光标一致。

    仅替换纯显示字符串 return "[" + text + "]";，不涉及任何内部逻辑 key。
    cn_translate 的剥离逻辑同时支持 < > 与 [ ]，故翻译内核不受影响。
    """
    inc = os.path.join(src, "include")
    total = 0
    for fn in sorted(os.listdir(inc)):
        if not fn.startswith("scene") or not fn.endswith(".hpp"):
            continue
        p = os.path.join(inc, fn)
        txt = open(p, encoding="utf-8").read()
        old = 'return "[" + text + "]";'
        cnt = txt.count(old)
        if cnt:
            open(p, "w", encoding="utf-8").write(txt.replace(old, 'return "<" + text + ">";'))
            total += cnt
    if total != 42:
        raise SystemExit(f"补丁失败 [光标统一 <>]: 期望 42 处，实际 {total} 处")
    print(f"打补丁: 选中光标 [ ] -> < > ({total} 处)")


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
    replace_once(text_h,
                 "extern void aprintSprite(std::string str, int tile);\n",
                 "extern void aprintSprite(std::string str, int tile);\n"
                 "extern void aprintBig(std::string str, int x, int y, int palette);\n",
                 "text.h: aprintBig")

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
                    "                sprite_set_pos(cursorSprites[i], x, y + 4);",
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


def patch_scroll_translate(src):
    """底部滚动说明（descriptions.cpp 的整句英文）此前逐字符调用 naprintSpriteOffset，
    单字符无法匹配整句翻译表，导致全部显示英文。改为：
      - setTextSlow 入口对整句做 cnTranslate，得到中文 text；
      - slowPrint 按 UTF-8 完整字符（而非单字节）步进，确保中文点阵正确绘制。
    """
    text_h = os.path.join(src, "include", "text.h")
    menu_h = os.path.join(src, "include", "menu.h")

    # text.h 声明整句翻译函数
    replace_once(text_h,
                 "extern int getVariableWidth(std::string str);\n",
                 "extern int getVariableWidth(std::string str);\n"
                 "extern std::string cnTranslate(std::string str);\n",
                 "text.h: cnTranslate")

    # setTextSlow：整句翻译后再逐字符绘制
    replace_once(menu_h,
                 "    void setTextSlow(std::string _text) {\n"
                 "        text = _text;",
                 "    void setTextSlow(std::string _text) {\n"
                 "        text = cnTranslate(_text);",
                 "menu.h: setTextSlow 整句翻译")

    # slowPrint：按 UTF-8 完整字符步进（1~4 字节），替换原 cursor++ 单字节步进
    replace_once(menu_h,
                 "                std::string c = text.substr(cursor, 1);\n"
                 "\n"
                 "                if (tall) naprintSpriteOffsetBig(c, startTiles, w);\n"
                 "                else naprintSpriteOffset(c, startTiles, w);\n"
                 "\n"
                 "                w += tall ? getVariableWidthBig(c) : getVariableWidth(c);\n"
                 "\n"
                 "                cursor++;",
                 "                unsigned char c0 = (unsigned char)text[cursor];\n"
                 "                int clen = (c0 >= 0xF0) ? 4 : (c0 >= 0xE0) ? 3\n"
                 "                           : (c0 >= 0xC0) ? 2 : 1;\n"
                 "                std::string c = text.substr(cursor, clen);\n"
                 "\n"
                 "                if (tall) naprintSpriteOffsetBig(c, startTiles, w);\n"
                 "                else naprintSpriteOffset(c, startTiles, w);\n"
                 "\n"
                 "                w += tall ? getVariableWidthBig(c) : getVariableWidth(c);\n"
                 "\n"
                 "                cursor += clen;",
                 "menu.h: slowPrint UTF-8 步进")


def patch_graphics_scene(src):
    """设置-画面 GraphicsScene（screenGraphics.cpp，独立于 OptionListScene）
    升为 16x16 大字。该场景有三段 sprite tile 必须避开（否则背景/预览/箭头错位）：
      - 512..575：实时方块预览（loadSpriteTiles(512, sprite6tiles_bin, ...)）
      - 910..911：上下箭头（loadSpriteTiles(910, sprite41tiles_bin, 2, 1)）
      - 912..980：drawFrameBackgrounds() 的 hold/queue 背景阴影块（512+400=912 起）
    重排后的无冲突布局：
      - wordSprites[0..9] tall（24 tiles/个）：256 + i*24 = 256..495
      - wordSprites[10..11] tall（路径标题可能用到）：800 + (i-10)*24 = 800..847
      - labels[0..6] tall（big=false，3 sprite=24 tiles/个）：624 + i*24 = 624..791
      - scrollingText[0..2] 8px（12 tiles/个）：576 + i*12 = 576..611
    滚动说明 clear 用固定 36 tiles（576..611），不触碰 624 起的 labels；行距保持原版 16px。
    """
    sg = os.path.join(src, "source", "screenGraphics.cpp")

    # --- init：wordSprites 全部升 tall，避开 512..575 预览与 912..980 背景阴影块 ---
    replace_in_func(sg, "void GraphicsScene::init() {",
                    "    for (int i = 0; i < MAX_WORD_SPRITES; i++)\n"
                    "        wordSprites[i] = new WordSprite(i, 32 + i * 3, 256 + i * 12);",
                    "    for (int i = 0; i < MAX_WORD_SPRITES; i++) {\n"
                    "        int start = (i < 10) ? (256 + i * 24) : (800 + (i - 10) * 24);\n"
                    "        wordSprites[i] = new WordSprite(i, 32 + i * 3, start);\n"
                    "        wordSprites[i]->setTall(true);\n"
                    "    }",
                    "screenGraphics.cpp: GraphicsScene wordSprites tall")
    # labels：big=false（3 sprite=24 tiles）+ tall，624 + i*24（624..791，避开 800 与 576）
    replace_in_func(sg, "void GraphicsScene::init() {",
                    "    for (int i = 0; i < 7; i++)\n"
                    "        labels[i] = new WordSprite(MAX_WORD_SPRITES + i,\n"
                    "                                   32 + 3 * MAX_WORD_SPRITES + i * 5,\n"
                    "                                   512 + 64 + i * 20, true);",
                    "    for (int i = 0; i < 7; i++) {\n"
                    "        labels[i] = new WordSprite(MAX_WORD_SPRITES + i,\n"
                    "                                   32 + 3 * MAX_WORD_SPRITES + i * 5,\n"
                    "                                   624 + i * 24, false);\n"
                    "        labels[i]->setTall(true);\n"
                    "    }",
                    "screenGraphics.cpp: GraphicsScene labels tall")
    # scrollingText：576 + i*12（576..611，避开 624 labels）
    replace_in_func(sg, "void GraphicsScene::init() {",
                    "        scrollingText[i] = new WordSprite(MAX_WORD_SPRITES + 7 + i, 23 + i * 3,\n"
                    "                                          672 + 64 + i * 12);",
                    "        scrollingText[i] = new WordSprite(MAX_WORD_SPRITES + 7 + i, 23 + i * 3,\n"
                    "                                          576 + i * 12);",
                    "screenGraphics.cpp: GraphicsScene scrollingText tile")

    # --- draw：选项值宽度大字、光标 y、滚动清 tile 起点（固定 36，不碰 624 labels）---
    replace_in_func(sg, "void GraphicsScene::draw() {",
                    "            int x = (endX) * 8 - getVariableWidth(opt);",
                    "            int x = (endX) * 8 - getVariableWidthBig(opt);",
                    "screenGraphics.cpp: GraphicsScene draw width")
    replace_in_func(sg, "void GraphicsScene::draw() {",
                    "                    sprite_set_pos(cursorSprite, x, y - 5);",
                    "                    sprite_set_pos(cursorSprite, x, y + 4);",
                    "screenGraphics.cpp: GraphicsScene cursor y")
    replace_in_func(sg, "void GraphicsScene::draw() {",
                    "        clearSpriteTiles(672 + 64, 144, 1);",
                    "        clearSpriteTiles(576, 36, 1);",
                    "screenGraphics.cpp: GraphicsScene draw clear")

    # --- update：滚动说明清 tile 起点（固定 36，不碰 624 labels）---
    replace_in_func(sg, "void GraphicsScene::update() {",
                    "            clearSpriteTiles(672 + 64, scrollTextLength / 8 + 1, 1);",
                    "            clearSpriteTiles(576, 36, 1);",
                    "screenGraphics.cpp: GraphicsScene update clear")

    # --- deinit：一次清理 576..847（scrollingText + labels + wordSprites[10..11]）---
    replace_in_func(sg, "void GraphicsScene::deinit() {",
                    "    for (int i = 0; i < 7; i++)\n"
                    "        clearSpriteTiles(512 + 64 + i * 20, 20, 1);",
                    "    clearSpriteTiles(576, 272, 1);",
                    "screenGraphics.cpp: GraphicsScene deinit labels clear")

    # 路径标题宽度按大字算（init 中 p 显示用 wordSprites，已 tall）
    replace_in_func(sg, "void GraphicsScene::init() {",
                    "    int width = getVariableWidth(p) >> 3;",
                    "    int width = getVariableWidthBig(p) >> 3;",
                    "screenGraphics.cpp: GraphicsScene init path width")


def patch_play_options(src):
    """PlayOptionScene（screenPlayOptions.cpp，马拉松等玩法选项页）：
    顶部右上角汇总（wordSprites[6+i]，如 Level=1 / Type=普通 / Lines=150）与
    排行榜行距仍是 8px，但 wordSprites/labels 已被 OptionListScene::init 升为
    16px tall，导致「1 普通 150」挤在一起（图8）。改为 18px 行距并同步大字宽度。
    """
    spo = os.path.join(src, "source", "screenPlayOptions.cpp")

    # 顶部汇总（onScore 分支，line ~628）：行距 8 -> 18，宽度大字
    replace_in_func(spo, "void PlayOptionScene::draw() {",
                    "            wordSprites[6 + i]->setText(option->getCurrentOption());\n"
                    "            wordSprites[6 + i]->show(30 * 8 - 4 - wordSprites[6 + i]->width,\n"
                    "                                     4 + i * 8, 14);",
                    "            wordSprites[6 + i]->setText(option->getCurrentOption());\n"
                    "            wordSprites[6 + i]->show(30 * 8 - 4 - wordSprites[6 + i]->width,\n"
                    "                                     4 + i * 18, 14);",
                    "screenPlayOptions.cpp: onScore 汇总行距")
    # 排行榜行距 8 -> 18
    replace_in_func(spo, "void PlayOptionScene::draw() {",
                    "                const int y = startY + 8 * (1) * i + verticalOffset;",
                    "                const int y = startY + 18 * i + verticalOffset;",
                    "screenPlayOptions.cpp: 排行榜行距")
    replace_in_func(spo, "void PlayOptionScene::draw() {",
                    "                const int x = rightEdge - getVariableWidth(str);",
                    "                const int x = rightEdge - getVariableWidthBig(str);",
                    "screenPlayOptions.cpp: 排行榜宽度")
    # 主选项列表宽度大字、光标 y
    replace_in_func(spo, "void PlayOptionScene::draw() {",
                    "            const int x = (endX) * 8 - getVariableWidth(opt);",
                    "            const int x = (endX) * 8 - getVariableWidthBig(opt);",
                    "screenPlayOptions.cpp: 选项列表宽度")
    replace_in_func(spo, "void PlayOptionScene::draw() {",
                    "                    sprite_set_pos(cursorSprites[i], x, y - 5);",
                    "                    sprite_set_pos(cursorSprites[i], x, y + 4);",
                    "screenPlayOptions.cpp: cursor y")


def patch_end_screen_cursor(src):
    """结算/失败画面（GameScene::endScreenSetup）原版仅有一个左侧光标，
    16px 中文选项下压住「再来一局」首字且右侧光标丢失。改为按当前选项
    实际宽度左右对称摆放两个光标，并同步到 24px 大行距。
    """
    menus_cpp = os.path.join(src, "source", "menus.cpp")

    replace_once(menus_cpp,
"""    int cursorFloat = 0;
    OBJ_ATTR* cursorSprite;

    loadSpriteTiles(16 * 7, blockSprite, 1, 1);
    cursorSprite = &obj_buffer[1];
    sprite_hide(cursorSprite);
""",
"""    int cursorFloat = 0;
    OBJ_ATTR* cursorSprites[2];

    loadSpriteTiles(16 * 7, blockSprite, 1, 1);
    for (int i = 0; i < 2; i++) {
        cursorSprites[i] = &obj_buffer[1 + i];
        sprite_hide(cursorSprites[i]);
    }
""",
                 "menus.cpp: 结算双光标初始化")

    replace_once(menus_cpp,
"""        sprite_unhide(cursorSprite, 0);
        sprite_set_attr(cursorSprite, ShapeSquare, 0, 7 * 16, 5, 0);
        sprite_enable_affine(cursorSprite, 6, true);
        sprite_set_size(cursorSprite, scale, 6);

        int x = 240 / 2 - ((20) + offset + 4) - 16;

        const int optionOffset = finalMatch ? 3 : 0;
        sprite_set_pos(cursorSprite, x,
                       optionsHeight * 8 + optionOffset + selection * 24 - 5);
""",
"""        const int optionOffset = finalMatch ? 3 : 0;
        // 按当前选中项的 16px 实际宽度左右对称环绕，不遮挡文字
        int len = wordSprites[1 + selection].width;
        for (int i = 0; i < 2; i++) {
            sprite_unhide(cursorSprites[i], 0);
            sprite_set_attr(cursorSprites[i], ShapeSquare, 0, 7 * 16, 5, 0);
            sprite_enable_affine(cursorSprites[i], 6 + i, true);
            sprite_set_size(cursorSprites[i], scale, 6 + i);

            int x = 240 / 2 -
                    (len / 2 + 12 + offset) * ((i) ? -1 : 1) -
                    ((i) ? 14 : 0);

            sprite_set_pos(cursorSprites[i], x,
                           optionsHeight * 8 + optionOffset + selection * 24 -
                               5);
        }
""",
                 "menus.cpp: 结算双光标对称定位与 24px 行距")


def patch_stats_readable(src):
    """GameScene::showStats 的详细统计原为 7px 行距，8px 中文汉字上下重叠
    挤成一团。改为 9px 行距（每汉字之间留 1px 净空），并最多显示 17 行，
    防止超出 160px 小字区。
    """
    import re
    menus_cpp = os.path.join(src, "source", "menus.cpp")
    s = open(menus_cpp, encoding="utf-8").read()
    start = s.index("void GameScene::showStats(bool moreStats,")
    end = s.index("int GameScene::pauseMenu() {", start)
    body = s[start:end]

    anchor = "    int counter = 0;\n\n    int g = game->gameMode;\n"
    assert body.count(anchor) == 1
    head, tail = body.split(anchor, 1)

    pat = re.compile(r"aprints\((.*?),\s*0,\s*7 \* counter\+\+,\s*2\);", re.S)
    tail, n = pat.subn(lambda m: "statLine(%s);" % m.group(1), tail)
    if n != 28:
        raise RuntimeError("showStats 详细统计行期望 28 处，实际 %d 处" % n)
    assert "7 * counter++" not in tail

    tail = (
"""    int counter = 0;
    auto statLine = [&](const std::string& s) {
        if (counter >= 17) return;
        aprints(s, 0, 9 * counter++, 2);
    };

    int g = game->gameMode;
""" + tail)
    replace_once(menus_cpp, s[start:end], head + tail,
                 "menus.cpp: 详细统计 9px 行距且限 17 行")


def patch_cursor_alignment(src):
    """统一 16px 大字行光标的垂直位置：8px 方块光标放在 文字 y + 4，
    使光标中心与 16px 文字中心重合（此前结算/暂停/START/保存确认仍是 y-5，
    主菜单/设置页已是 y+4，故出现「有的偏上有的偏下」）。
    另外拆开 OptionListScene / PlayOptionScene 选项列表中两个重叠在标签左侧的
    方块光标，改为左右各一个环绕整行，带呼吸同步，不遮挡文字。
    """
    menus_cpp = os.path.join(src, "source", "menus.cpp")
    spo = os.path.join(src, "source", "screenPlayOptions.cpp")
    scene_cpp = os.path.join(src, "source", "scene.cpp")
    title_cpp = os.path.join(src, "source", "screenTitle.cpp")

    # 1. 结算/失败画面（GameScene::endScreenSetup）
    replace_once(menus_cpp,
"""            sprite_set_pos(cursorSprites[i], x,
                           optionsHeight * 8 + optionOffset + selection * 24 -
                               5);
""",
"""            sprite_set_pos(cursorSprites[i], x,
                           optionsHeight * 8 + optionOffset + selection * 24 +
                               4);
""",
                 "menus.cpp: 结算双光标垂直居中")

    # 2. 暂停菜单（GameScene::pauseMenu）
    replace_once(menus_cpp,
"""            sprite_set_pos(cursorSprites[i], x,
                           optionsHeight * 8 + selection * 20 - 5);
""",
"""            sprite_set_pos(cursorSprites[i], x,
                           optionsHeight * 8 + selection * 20 + 4);
""",
                 "menus.cpp: 暂停双光标垂直居中")

    # 3. 玩法选项页「开始」按钮两侧光标（文字 show y=132，16px 大字）
    replace_once(spo,
"""                sprite_set_pos(cursorSprites[i], x, 132 - 5);
""",
"""                sprite_set_pos(cursorSprites[i], x, 132 + 4);
""",
                 "screenPlayOptions.cpp: START 光标垂直居中")

    # 4. 保存更改确认页（文字 show y=104，16px 大字）
    replace_in_func(title_cpp, "void ConfirmSaveScene::draw() {",
                    "        sprite_set_pos(cursorSprites[i], x, y - 5);",
                    "        sprite_set_pos(cursorSprites[i], x, y + 4);",
                    "screenTitle.cpp: 保存确认光标垂直居中")

    # 5. OptionListScene（设置页）：内层 bool offset 遮蔽了外层呼吸值，
    #    且两个光标都放在同一个左侧 x。改为左侧贴标签、右侧贴选项值。
    replace_once(scene_cpp,
"""                int x = startX - ((8) + offset + 4) - 4;

                sprite_set_pos(cursorSprites[i], x, y + 4);
""",
"""                const int breath = (sinLut(cursorFloat) * 2) >> 12;
                int x = (i == 0)
                            ? (startX - ((8) + breath + 4) - 4)
                            : ((endX) * 8 + 8 + breath);

                sprite_set_pos(cursorSprites[i], x, y + 4);
""",
                 "scene.cpp: 设置页左右双光标拆分")

    # 6. PlayOptionScene（难度等玩法选项页）：同样两个光标重叠在左侧
    replace_once(spo,
"""                    int x = startX - ((8) + offset + 4) - 4;

                    sprite_set_pos(cursorSprites[i], x, y + 4);
""",
"""                    int x = (i == 0)
                                ? (startX - ((8) + offset + 4) - 4)
                                : ((endX) * 8 + 8 + offset);

                    sprite_set_pos(cursorSprites[i], x, y + 4);
""",
                 "screenPlayOptions.cpp: 难度页左右双光标拆分")


def patch_pause_hints_and_nowplaying(src):
    """暂停界面左侧提示与右下角曲目标题：
      - 16px 按键提示原本只清 row2..9，textArea 的 row1 里残留上一轮的
        8px「按 L」小字，与大字叠成乱码；扩到 row1 并清小字区像素。
      - 「正在播放：」两行 16px 大字画在 row16..19，正好压住暂停菜单的
        「退出」行；改为合并成一行贴到最底部 row18..19，水平右对齐。
    """
    menus_cpp = os.path.join(src, "source", "menus.cpp")

    replace_once(menus_cpp,
"""        aprintClearArea(0, 2, 10, 8);
        aprintBig("Press " +
""",
"""        // 清掉 textArea 里残留的 8px 提示像素与 row1 的 tilemap 条目，
        // 否则 8px「按 L」会与 16px 大字叠在一起显示成乱码
        clearSmallText();
        aprintClearArea(0, 1, 10, 9);
        aprintBig("Press " +
""",
                 "menus.cpp: 暂停左上提示清除残留")

    replace_once(menus_cpp,
"""        // 16px 大字：右下角两行 (row 16..19)，每帧先清区避免切歌残影
        aprintClearArea(14, 16, 16, 4);

        std::string label = "Now playing:";
        int lx = rightEdge - getVariableWidthBig(label);
        if (lx < 14 * 8)
            lx = 14 * 8;
        aprintBig(label, lx / 8, 16, 0);

        int tx = rightEdge - getVariableWidthBig(trackName);
        if (tx < 14 * 8)
            tx = 14 * 8;
        aprintBig(trackName, tx / 8, 18, 0);
""",
"""        // 合并为一行 16px 大字贴在最底部 (row 18..19)，避开暂停菜单
        // 「退出」行 (y=128..144) 与右上角模式文字；先清掉旧的两行区域。
        aprintClearArea(0, 16, 30, 4);

        // 曲名首尾的下划线只是文件名分隔/排序残留（如 _detersive_.ogg），
        // 视觉上像左右空格符，显示时去掉；超过 15 字符的 "..." 是原版截断。
        std::string tn = trackName;
        while (!tn.empty() && (tn.front() == '_' || tn.front() == ' '))
            tn.erase(tn.begin());
        while (!tn.empty() && (tn.back() == '_' || tn.back() == ' '))
            tn.pop_back();
        std::string line = "播放：" + tn;
        // 按 aprintBig 的实际 tile 步进算宽度：中文 2 tiles、ASCII 1 tile
        int tiles = 0;
        for (size_t i = 0; i < line.size();) {
            unsigned char c = (unsigned char)line[i];
            int clen = (c >= 0xF0) ? 4 : (c >= 0xE0) ? 3
                       : (c >= 0xC0) ? 2 : 1;
            tiles += (clen > 1) ? 2 : 1;
            i += clen;
        }
        int x = 30 - tiles;
        if (x < 0) x = 0;
        aprintBig(line, x, 18, 0);
""",
                 "menus.cpp: 正在播放合并单行下移")


def patch_editors_big(src):
    """皮肤编辑器 / 颜色编辑器的槽位选择界面：标题、C1..C5、BACK 全部升
    16px 大字并汉化，光标按 16px 文字中心重新对齐（y + 4）。
    另把颜色编辑器的「重置为调色板 / 取消」提示升 16px 并汉化。
    """
    se = os.path.join(src, "source", "screenSkinEditor.cpp")
    ce = os.path.join(src, "source", "screenColorEditor.cpp")
    th = os.path.join(src, "include", "text.h")

    replace_once(th,
                 "extern int getVariableWidthBig(std::string str);\n",
                 "extern int getVariableWidthBig(std::string str);\n"
                 "extern int aprintBigTileWidth(std::string str);\n",
                 "text.h: aprintBigTileWidth")

    title_big = """    {
        std::string title = "选择要编辑的槽位：";
        int w = aprintBigTileWidth(title);
        aprintBig(title, 15 - w / 2, 3, 0);
    }"""

    # --- 皮肤编辑器 selector() ---
    replace_once(se,
                 '    naprint("Select a slot to edit:", 5 * 8, 6 * 8);\n',
                 title_big + "\n",
                 "screenSkinEditor.cpp: 标题 16px 汉化")
    replace_once(se,
"""        aprintColor(" C1   C2   C3   C4   C5 ", 3, slotHeight, 1);

        if (selection == 0) {
            aprint("C" + std::to_string(skinIndex + 1), 4 + skinIndex * 5,
                   slotHeight);
        }

        aprintColor(" BACK ", 12, 16, (selection != options - 1));
""",
"""        aprintBig(" C1   C2   C3   C4   C5 ", 3, slotHeight - 2, 1);

        if (selection == 0) {
            aprintBig("C" + std::to_string(skinIndex + 1),
                      4 + skinIndex * 5, slotHeight - 2, 0);
        }

        aprintBig(" 返回 ", 12, 15, (selection != options - 1));
""",
                 "screenSkinEditor.cpp: 槽位与返回 16px 汉化")
    replace_once(se,
"""        if (selection == 0) {
            y = slotHeight * 8;
            startX = ((3 + skinIndex * 5) + 2) * 8;
            len = 13;
        } else if (selection == options - 1) {
            y = 16 * 8;
            startX = (15) * 8;
            len = 4 * 8;
        }
""",
"""        if (selection == 0) {
            y = (slotHeight - 2) * 8;
            startX = ((3 + skinIndex * 5) + 2) * 8;
            len = 13;
        } else if (selection == options - 1) {
            y = 15 * 8;
            startX = (15) * 8;
            len = 4 * 8;
        }
""",
                 "screenSkinEditor.cpp: 光标行对齐 16px")
    replace_once(se,
                 "            sprite_set_pos(cursorSprites[i], x, y - 5);\n",
                 "            sprite_set_pos(cursorSprites[i], x, y + 4);\n",
                 "screenSkinEditor.cpp: 光标垂直居中")

    # --- 颜色编辑器 ColorSelectorScene ---
    replace_once(ce,
                 '    naprint("Select a slot to edit:", 5 * 8, 6 * 8);\n',
                 title_big + "\n",
                 "screenColorEditor.cpp: 标题 16px 汉化")
    replace_once(ce,
"""    aprintColor(" C1      C2      C3 ", startX, slotHeight, 1);
    aprintColor(" BACK ", 12, 16, (selection != options - 1));

    if (selection == 0) {
        // highlight selected slot
        aprint("C" + std::to_string(paletteIndex + 1),
               (startX + 1) + paletteIndex * spacing, slotHeight);

        y = slotHeight * 8;
        startX = ((startX + paletteIndex * spacing) + 2) * 8;
        len = 13;
    } else if (selection == options - 1) {
        y = 16 * 8;
        startX = (15) * 8;
        len = 4 * 8;
    }
""",
"""    aprintBig(" C1      C2      C3 ", startX, slotHeight - 2, 1);
    aprintBig(" 返回 ", 12, 15, (selection != options - 1));

    if (selection == 0) {
        // highlight selected slot
        aprintBig("C" + std::to_string(paletteIndex + 1),
                  (startX + 1) + paletteIndex * spacing, slotHeight - 2, 0);

        y = (slotHeight - 2) * 8;
        startX = ((startX + paletteIndex * spacing) + 2) * 8;
        len = 13;
    } else if (selection == options - 1) {
        y = 15 * 8;
        startX = (15) * 8;
        len = 4 * 8;
    }
""",
                 "screenColorEditor.cpp: 槽位与返回 16px 汉化")
    replace_once(ce,
                 "        sprite_set_pos(cursorSprites[i], x, y - 5);\n",
                 "        sprite_set_pos(cursorSprites[i], x, y + 4);\n",
                 "screenColorEditor.cpp: 光标垂直居中")

    # --- 颜色编辑器「重置为调色板」提示 ---
    replace_in_func(ce, "void ColorEditorScene::drawText() {",
"""        std::string resetText = "Reset to Palette: ";

        naprint(resetText, (240 - getVariableWidth(resetText)) / 2, 112);

        std::string cancel = "CANCEL";

        naprintColor(cancel, (240 - getVariableWidth(cancel)) / 2, 144,
                     14 + (selection == 1));

        std::string paletteText = std::to_string(resetIndex + 1);
        const int width = getVariableWidth(paletteText);

        if (selection == 0 && resetIndex > 0)
            paletteText = "<" + paletteText;

        if (selection == 0 && resetIndex < MAX_COLORS - 1)
            paletteText += ">";

        naprintColor(paletteText,
                     (240 - width) / 2 - getVariableWidth("<") *
                                             (selection == 0 && resetIndex > 0),
                     128, 15 - (selection == 1));
""",
"""        std::string resetText = "重置为调色板：";
        aprintBig(resetText, 15 - aprintBigTileWidth(resetText) / 2, 10, 0);

        std::string paletteText = std::to_string(resetIndex + 1);
        if (selection == 0 && resetIndex > 0)
            paletteText = "<" + paletteText;
        if (selection == 0 && resetIndex < MAX_COLORS - 1)
            paletteText += ">";
        aprintBig(paletteText, 15 - aprintBigTileWidth(paletteText) / 2, 13, 0);

        std::string cancel = "取消";
        aprintBig(cancel, 15 - aprintBigTileWidth(cancel) / 2, 17,
                  (selection == 1) ? 0 : 1);
""",
                 "screenColorEditor.cpp: 重置提示 16px 汉化")


def patch_graphics_arrow(src):
    """16px 路径标题占 y=4..20，原版上箭头 y=startY-11=13 会压住「画面」等标题，
    将上箭头下移到 y=startY-2=22（与标题留 2px 净空）。
    """
    sg = os.path.join(src, "source", "screenGraphics.cpp")
    replace_in_func(sg, "void GraphicsScene::draw() {",
                    "        sprite_set_pos(arrowSprites[0], 240 / 2 - 8, startY - 11);",
                    "        sprite_set_pos(arrowSprites[0], 240 / 2 - 8, startY - 2);",
                    "screenGraphics.cpp: 上箭头避开 16px 路径标题")
    replace_in_func(sg, "void GraphicsScene::init() {",
                    "    int width = getVariableWidthBig(p) >> 3;\n"
                    "    pathCount = (width) / 12 + 1;\n"
                    "\n"
                    "    int wordIndex = MAX_WORD_SPRITES - pathCount - 1;\n",
                    "    int width = getVariableWidthBig(p) >> 3;\n"
                    "    pathCount = (width) / 12 + 1;\n"
                    "    if (pathCount > 9) pathCount = 9;\n"
                    "\n"
                    "    // wordSprites[0..9] 位于 256..495 连续 tile 区，10..11 被挪到\n"
                    "    // 800..847；路径若跨到 10 会读到残留 tile，出现「画面」重复。\n"
                    "    int wordIndex = 10 - pathCount - 1;\n",
                    "screenGraphics.cpp: 路径标题限制在连续 tile 区")


def patch_hide_main_quit(src):
    """Switch 平台 quit() 会导致退出出错，从主菜单选项列表移除 Quit，
    其余菜单（如暂停菜单）不受影响。
    """
    sh = os.path.join(src, "include", "scene.hpp")
    replace_once(sh,
"""#if !(defined(GBA) || defined(WEB))

        result.push_back("Quit");

#endif
""",
"""        // Switch 平台 quit() 会触发系统错误，隐藏主菜单「退出游戏」选项
""",
                 "scene.hpp: 隐藏主菜单退出游戏")


def patch_joystick(src):
    """Switch 平台：把左摇杆映射为方向键，与实体方向键共用同一套
    DAS/ARR（游戏内）与 key_hit（菜单）。带进出滞回、主轴优先与短去抖，
    避免轻碰摇杆就误跳菜单项。
    """
    sw = os.path.join(src, "source", "liba_switch.cpp")

    replace_once(sw,
"""SDL_Window* window;
SDL_Renderer* renderer;
SDL_Texture* texture;
""",
"""SDL_Window* window;
SDL_Renderer* renderer;
SDL_Texture* texture;
SDL_Joystick* joystick = nullptr;  // 左摇杆 -> 方向键映射
""",
                 "liba_switch.cpp: 摇杆句柄")

    replace_once(sw,
"""    SDL_JoystickOpen(0);
""",
"""    joystick = SDL_JoystickOpen(0);
""",
                 "liba_switch.cpp: 保存摇杆句柄")

    replace_once(sw,
"""    previousKeys = currentKeys;
    currentKeys.clear();

    currentKeys = currentlyPressed;
}
""",
"""    previousKeys = currentKeys;
    currentKeys.clear();

    currentKeys = currentlyPressed;

    // 左摇杆映射为方向键：灵敏度介于 fix7(12000 即时) 与 fix8(21000/120ms) 之间。
    // 进入方向需超过 16500，退出方向需低于 9500（滞回），持续 60ms 才注入；
    // 保留主轴优先防斜推双向触发，轻碰不误跳、正常推杆不迟钝。
    if (joystick != nullptr) {
        static const int enterZone = 16500;  // SDL 摇杆范围 -32768..32767
        static const int exitZone = 9500;
        static int latchedDir = 0;           // 0=无, 1=上, 2=下, 3=左, 4=右
        static Uint32 dirStartMs = 0;

        const int ax = SDL_JoystickGetAxis(joystick, 0);
        const int ay = SDL_JoystickGetAxis(joystick, 1);
        const int absX = (ax < 0) ? -ax : ax;
        const int absY = (ay < 0) ? -ay : ay;

        int wantDir = 0;
        if (latchedDir == 0) {
            if (absX >= enterZone && absX * 3 >= absY * 2)
                wantDir = (ax > 0) ? 4 : 3;
            else if (absY >= enterZone && absY * 3 >= absX * 2)
                wantDir = (ay > 0) ? 2 : 1;
        } else {
            const int activeAxis = (latchedDir <= 2) ? absY : absX;
            const int activeVal = (latchedDir <= 2) ? ay : ax;
            bool stillSame = (activeAxis >= exitZone) &&
                ((latchedDir == 1 && activeVal < 0) ||
                 (latchedDir == 2 && activeVal > 0) ||
                 (latchedDir == 3 && activeVal < 0) ||
                 (latchedDir == 4 && activeVal > 0));
            if (stillSame) {
                wantDir = latchedDir;
            } else if (absX >= enterZone && absX * 3 >= absY * 2) {
                wantDir = (ax > 0) ? 4 : 3;
            } else if (absY >= enterZone && absY * 3 >= absX * 2) {
                wantDir = (ay > 0) ? 2 : 1;
            }
        }

        Uint32 now = SDL_GetTicks();
        if (wantDir != latchedDir) {
            latchedDir = wantDir;
            dirStartMs = now;
        }
        if (latchedDir != 0 && (now - dirStartMs) >= 60) {
            if (latchedDir == 1) currentKeys.insert(KEY_UP);
            else if (latchedDir == 2) currentKeys.insert(KEY_DOWN);
            else if (latchedDir == 3) currentKeys.insert(KEY_LEFT);
            else if (latchedDir == 4) currentKeys.insert(KEY_RIGHT);
        }
    }
}
""",
                 "liba_switch.cpp: 左摇杆滞回去抖注入方向键")


def patch_editors_help(src):
    """皮肤/颜色编辑器正文汉化：
      - 皮肤编辑器「Press - / for help」提示（含竖屏分支）
      - 皮肤编辑器 helpScreen() 全部按键说明
      - 颜色编辑器底部 HSV/RGB、重置、退出提示
    """
    se = os.path.join(src, "source", "screenSkinEditor.cpp")
    ce = os.path.join(src, "source", "screenColorEditor.cpp")

    replace_once(se,
"""    aprints("-Use tools by pressing " + getStringFromKey(m.confirm), startX,
            (startY + count) * 4, 2);
    count += 3;

    aprints("-Undo by pressing " + getStringFromKey(m.cancel), startX,
            (startY + count) * 4, 2);
    count += 3;

    aprints("-Change tools by holding " + getStringFromKey(m.special2), startX,
            (startY + count) * 4, 2);
    aprints(" and pressing Up/Down", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-Change colors by holding " + getStringFromKey(m.special2), startX,
            (startY + count) * 4, 2);
    aprints(" and pressing Left/Right", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-Cycle palettes by holding " + getStringFromKey(m.special1),
            startX, (startY + count) * 4, 2);
    aprints(" and pressing Up/Down", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-Edit preview/hold by holding " + getStringFromKey(m.special1),
            startX, (startY + count) * 4, 2);
    aprints(" and pressing Left/Right", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-Clear the canvas by", startX, (startY + count) * 4, 2);
    aprints(" holding " + getStringFromKey(m.special1) + " and " +
                getStringFromKey(m.special2),
            startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-Exit by pressing " + getStringFromKey(m.pause), startX,
            (startY + count) * 4, 2);
    count += 3;
""",
"""    aprints("-按 " + getStringFromKey(m.confirm) + " 使用工具", startX,
            (startY + count) * 4, 2);
    count += 3;

    aprints("-按 " + getStringFromKey(m.cancel) + " 撤销", startX,
            (startY + count) * 4, 2);
    count += 3;

    aprints("-按住 " + getStringFromKey(m.special2), startX,
            (startY + count) * 4, 2);
    aprints(" 并按上/下切换工具", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-按住 " + getStringFromKey(m.special2), startX,
            (startY + count) * 4, 2);
    aprints(" 并按左/右切换颜色", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-按住 " + getStringFromKey(m.special1), startX,
            (startY + count) * 4, 2);
    aprints(" 并按上/下切换调色板", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-按住 " + getStringFromKey(m.special1), startX,
            (startY + count) * 4, 2);
    aprints(" 并按左/右编辑预览/暂存", startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-清空画布：", startX, (startY + count) * 4, 2);
    aprints(" 按住 " + getStringFromKey(m.special1) + " 和 " +
                getStringFromKey(m.special2),
            startX, (startY + count + 2) * 4, 2);
    count += 5;

    aprints("-按 " + getStringFromKey(m.pause) + " 退出", startX,
            (startY + count) * 4, 2);
    count += 3;
""",
                 "screenSkinEditor.cpp: helpScreen 帮助内容汉化")

    replace_once(se,
"""void showHelpText() {
    if (savefile->settings.aspectRatio == 0) {
        aprints("Press " +
                    getStringFromKey(savefile->settings.menuKeys.special3),
                2, 64, 2);
        aprints("for help", 2, 72, 2);

    } else if (savefile->settings.aspectRatio == 1) {
        aprints("Press", 15, 48, 2);
        aprints(getStringFromKey(savefile->settings.menuKeys.special3), 15, 56,
                2);
        aprints("for", 15, 64, 2);
        aprints("help", 15, 72, 2);
    }
}""",
"""void showHelpText() {
    if (savefile->settings.aspectRatio == 0) {
        aprints("按 " +
                    getStringFromKey(savefile->settings.menuKeys.special3),
                2, 64, 2);
        aprints("查看帮助", 2, 72, 2);

    } else if (savefile->settings.aspectRatio == 1) {
        aprints("按", 15, 48, 2);
        aprints(getStringFromKey(savefile->settings.menuKeys.special3), 15, 56,
                2);
        aprints("查看", 15, 64, 2);
        aprints("帮助", 15, 72, 2);
    }
}""",
                 "screenSkinEditor.cpp: 帮助提示汉化")

    replace_in_func(ce, "void ColorEditorScene::drawText() {",
"""    std::string colorMode =
        "Press " + colorModeString + " for " + ((!hsvMode) ? "HSV" : "RGB");
    aprints(colorMode, offset, 0, 2);

    std::string resetHint =
        "Hold " + getStringFromKey(savefile->settings.menuKeys.special2) +
        " to reset";

    aprints(resetHint, offset, 8, 2);

    std::string keyString = getStringFromKey(savefile->settings.menuKeys.pause);

    std::transform(keyString.begin(), keyString.end(), keyString.begin(),
                   ::toupper);

    std::string s = "Press " + keyString + " to Exit";
    aprints(s, 30 * 8 - 4 * s.size() - offset, 10, 2);
""",
"""    std::string colorMode =
        "按 " + colorModeString + " 切换 " + ((!hsvMode) ? "HSV" : "RGB");
    aprints(colorMode, offset, 0, 2);

    std::string resetHint =
        "按住 " + getStringFromKey(savefile->settings.menuKeys.special2) +
        " 重置";

    aprints(resetHint, offset, 8, 2);

    std::string keyString = getStringFromKey(savefile->settings.menuKeys.pause);

    std::transform(keyString.begin(), keyString.end(), keyString.begin(),
                   ::toupper);

    std::string s = "按 " + keyString + " 退出";
    int sw = 0;
    for (size_t i = 0; i < s.size();) {
        unsigned char c = (unsigned char)s[i];
        sw += (c >= 0x80) ? 8 : 4;
        i += (c >= 0xF0) ? 4 : (c >= 0xE0) ? 3 : (c >= 0xC0) ? 2 : 1;
    }
    aprints(s, 30 * 8 - 4 - sw - offset, 10, 2);
""",
                 "screenColorEditor.cpp: 底部提示汉化")


def patch_arrow_shadows(src):
    """实机上下箭头出现反向与贴图错误，直接删除（隐藏）所有上下箭头精灵，
    只保留左右 <> 光标；同时恢复原版 sprite41tiles.bin 与 tile 占用，避免残留。
    """
    import re
    sc = os.path.join(src, "source", "scene.cpp")
    sg = os.path.join(src, "source", "screenGraphics.cpp")
    sp = os.path.join(src, "source", "screenPlayOptions.cpp")

    def hide_arrows(path, expected):
        txt = open(path, encoding="utf-8").read()
        lines = txt.splitlines(True)
        n = 0
        for idx, line in enumerate(lines):
            if "sprite_unhide(arrowSprites[" in line:
                n += 1
                lines[idx] = line.replace("sprite_unhide(arrowSprites[",
                                          "sprite_hide(arrowSprites[")
                lines[idx] = re.sub(r",\s*0\s*\);", ");", lines[idx])
        if n != expected:
            raise RuntimeError("%s 箭头显示期望 %d 处，实际 %d 处" %
                               (os.path.basename(path), expected, n))
        open(path, "w", encoding="utf-8").write("".join(lines))
        print("打补丁: %s: 删除上下箭头 (隐藏 %d 处)" %
              (os.path.basename(path), n))

    old_sc = """    loadSpriteTiles(1, sprite41tiles_bin, 2, 1);
    for (int i = 0; i < 2; i++) {
        arrowSprites[i] = &obj_buffer[3 + i];
        sprite_set_attr(arrowSprites[i], ShapeWide, 0, 1, 14, 0);

        if (i)
            sprite_enable_flip(arrowSprites[1], false, true);

        sprite_hide(arrowSprites[i]);
    }
"""
    new_sc = """    // 汉化版：删除上下箭头，仅初始化并隐藏精灵指针以避免空指针
    loadSpriteTiles(1, sprite41tiles_bin, 2, 1);
    for (int i = 0; i < 2; i++) {
        arrowSprites[i] = &obj_buffer[3 + i];
        sprite_set_attr(arrowSprites[i], ShapeWide, 0, 1, 14, 0);
        sprite_hide(arrowSprites[i]);
    }
"""
    sc_txt = open(sc, encoding="utf-8").read()
    cnt = sc_txt.count(old_sc)
    if cnt != 2:
        raise RuntimeError("scene.cpp 箭头初始化期望 2 处，实际 %d 处" % cnt)
    sc_txt = sc_txt.replace(old_sc, new_sc)
    open(sc, "w", encoding="utf-8").write(sc_txt)
    hide_arrows(sc, 4)

    sg_txt = open(sg, encoding="utf-8").read()
    old_sg = """    loadSpriteTiles(910, sprite41tiles_bin, 2, 1);
    for (int i = 0; i < 2; i++) {
        arrowSprites[i] = &obj_buffer[21 + i];
        sprite_set_attr(arrowSprites[i], ShapeWide, 0, 910, 14, 0);

        if (i)
            sprite_enable_flip(arrowSprites[1], false, true);

        sprite_hide(arrowSprites[i]);
    }
"""
    new_sg = """    // 汉化版：删除上下箭头，仅初始化并隐藏精灵指针以避免空指针
    loadSpriteTiles(910, sprite41tiles_bin, 2, 1);
    for (int i = 0; i < 2; i++) {
        arrowSprites[i] = &obj_buffer[21 + i];
        sprite_set_attr(arrowSprites[i], ShapeWide, 0, 910, 14, 0);
        sprite_hide(arrowSprites[i]);
    }
"""
    if sg_txt.count(old_sg) != 1:
        raise RuntimeError("screenGraphics.cpp 箭头初始化未找到")
    sg_txt = sg_txt.replace(old_sg, new_sg)
    open(sg, "w", encoding="utf-8").write(sg_txt)
    hide_arrows(sg, 2)
    hide_arrows(sp, 2)


def patch_fix11(src):
    """fix11：
    1. 统一所有双光标左右间距为对称 10±2px（此前结算/START/姓名栏左光标压字）；
    2. 底部滚动说明越界保护，避免中文长句覆盖相邻精灵条导致乱码/卡顿；
    3. 链接 > 官网/维基/捐赠/社群（QRScene）路径标题与链接文字升 16px。
    """
    menus = os.path.join(src, "source", "menus.cpp")
    spo = os.path.join(src, "source", "screenPlayOptions.cpp")
    scene = os.path.join(src, "source", "scene.cpp")
    main_cpp = os.path.join(src, "source", "main.cpp")
    title = os.path.join(src, "source", "screenTitle.cpp")
    menu_h = os.path.join(src, "include", "menu.h")
    links = os.path.join(src, "source", "screenLinks.cpp")

    # --- 1. 光标左右对称 ---
    replace_once(menus,
"""            int x = 240 / 2 -
                    (len / 2 + 12 + offset) * ((i) ? -1 : 1) -
                    ((i) ? 14 : 0);
""",
"""            // 左右对称 10±2px 间距，避免左光标压住首字
            int x = 240 / 2 -
                    ((len + 8) / 2 + offset + 6) * ((i) ? -1 : 1) - 8;
""",
                 "menus.cpp: 结算光标左右对称")

    replace_once(menus,
"""            int x = 240 / 2 - ((len + 8) / 2 + offset + 4) * ((i) ? -1 : 1) - 8;
""",
"""            int x = 240 / 2 - ((len + 8) / 2 + offset + 6) * ((i) ? -1 : 1) - 8;
""",
                 "menus.cpp: 暂停光标间距统一")

    replace_once(spo,
"""                int x = 240 / 2 -
                        (startSprite.width / 2 + 12 + offset) * ((i) ? -1 : 1) -
                        ((i) ? 14 : 0);
""",
"""                int x = 240 / 2 -
                        ((startSprite.width + 8) / 2 + offset + 6) *
                            ((i) ? -1 : 1) -
                        8;
""",
                 "screenPlayOptions.cpp: START 光标左右对称")

    replace_once(main_cpp,
"""                const int x = (16 * 8) -
                              ((32 + 8) / 2 + offset + 4) * ((i) ? -1 : 1) - 10;
""",
"""                const int x = (16 * 8) -
                              ((32 + 8) / 2 + offset + 6) * ((i) ? -1 : 1) - 8;
""",
                 "main.cpp: 姓名栏光标左右对称")

    replace_once(scene,
"""                int x =
                    240 / 2 - ((len + 8) / 2 + offset + 4) * ((i) ? -1 : 1) - 8;
""",
"""                int x =
                    240 / 2 - ((len + 8) / 2 + offset + 6) * ((i) ? -1 : 1) - 8;
""",
                 "scene.cpp: 主菜单光标间距统一")

    replace_once(title,
"""        int x = pos[cancel] -
                ((lengths[cancel] + 8) / 2 + offset + 8) * ((i) ? -1 : 1) - 8;
""",
"""        int x = pos[cancel] -
                ((lengths[cancel] + 8) / 2 + offset + 6) * ((i) ? -1 : 1) - 8;
""",
                 "screenTitle.cpp: 保存确认光标间距统一")

    replace_once(scene,
"""                int x = (i == 0)
                            ? (startX - ((8) + breath + 4) - 4)
                            : ((endX) * 8 + 8 + breath);
""",
"""                int x = (i == 0)
                            ? (startX - ((8) + breath + 6) - 4)
                            : ((endX) * 8 + 10 + breath);
""",
                 "scene.cpp: 设置页左右光标 10±2px 对称")

    replace_once(spo,
"""                    int x = (i == 0)
                                ? (startX - ((8) + offset + 4) - 4)
                                : ((endX) * 8 + 8 + offset);
""",
"""                    int x = (i == 0)
                                ? (startX - ((8) + offset + 6) - 4)
                                : ((endX) * 8 + 10 + offset);
""",
                 "screenPlayOptions.cpp: 选项行左右光标 10±2px 对称")

    # --- 2. 底部滚动说明越界保护 ---
    replace_once(menu_h,
"""            int counter = count;
            while ((w <= (maxWidth) + scroll) && counter--) {
                unsigned char c0 = (unsigned char)text[cursor];
""",
"""            int counter = count;
            while ((w <= (maxWidth) + scroll) && (cursor < (int)text.size()) &&
                   (w < 288) && counter--) {
                unsigned char c0 = (unsigned char)text[cursor];
""",
                 "menu.h: slowPrint 越界与文本结束保护")

    # --- 3. 链接/社群 QRScene 升 16px ---
    replace_once(links,
"""    for (int i = 0; i < MAX_WORD_SPRITES; i++)
        wordSprites[i] = new WordSprite(i, 64 + i * 5, 256 + i * 20, true);
""",
"""    // 16px 路径标题：tall 大字每个占 40 tiles，起点避开 QR 的 300..363
    for (int i = 0; i < MAX_WORD_SPRITES; i++) {
        wordSprites[i] = new WordSprite(i, 64 + i * 5, 400 + i * 40, true);
        wordSprites[i]->setTall(true);
    }
""",
                 "screenLinks.cpp: QRScene 路径标题 16px")

    replace_once(links,
"""    int width = getVariableWidth(p) >> 3;
    int count = (width) / 12 + 1;

    int wordIndex = MAX_WORD_SPRITES - count - 1;

    wordSprites[wordIndex]->setText(p);

    for (int i = 0; i < count; i++)
        wordSprites[wordIndex + i]->show(i * 12 * 8 + 4, 4, 14);
""",
"""    int width = getVariableWidthBig(p) >> 3;
    int count = (width) / 12 + 1;
    if (count > 9) count = 9;

    int wordIndex = 10 - count - 1;

    wordSprites[wordIndex]->setText(p);

    for (int i = 0; i < count; i++)
        wordSprites[wordIndex + i]->show(
            i * 12 * 8 + 4 + 13 * savefile->settings.aspectRatio, 4, 14);
""",
                 "screenLinks.cpp: QRScene 路径标题宽度与定位 16px")

    replace_once(links,
"""    naprint(link, 15 * 8 - getVariableWidth(link) / 2, 5 * 8);
""",
"""    aprintBig(link, 15 - aprintBigTileWidth(link) / 2, 5, 0);
""",
                 "screenLinks.cpp: QRScene 链接文字 16px")

    replace_once(links,
"""    clearSpriteTiles(256, 256, 1);
""",
"""    clearSpriteTiles(400, 480, 1);
""",
                 "screenLinks.cpp: QRScene 清理大字路径 tile 区")


def patch_audio_crash(src):
    """实机 2168-0002 (0x4a8) 根因修复（fix15）：
    GameScene::endScreen -> stopMusic -> stopSong -> playSongRandom -> startSong
    -> SoLoud::Queue::play -> SoLoud::Openmpt::createInstance
    -> openmpt::module_impl::ctor -> operator new -> __cxa_throw。

    Apotris 自带的 SoLoud::Queue::skip() 每次只 delete 队首一个实例，
    Queue::stop()（继承 AudioSource::stop）并不会清空 mSource[]；
    而原版 stopSong() 只 skip 一次且不调用 gSoloud.stop(currentSongHandle)，
    随后 startSong() 因 currentSong == -1 跳过了清理，
    于是每局结算/切歌都会泄漏一个 OpenMPT 解码实例（数 MB），
    累积到 8 级速度结束时堆内存耗尽 -> libopenmpt 抛 bad_alloc，
    且异常无法穿过 libopenmpt 的回溯帧 -> std::terminate / 2168-0002。

    修复：停掉旧 voice 后循环 skip 直到队列长度为 0，保证同一时刻
    最多只有一个 OpenMPT 实例；同时保留零分配 try-catch 兜底。
    """
    audio = os.path.join(src, "source", "liba_sdl_audio.cpp")

    replace_once(audio,
"""    if (currentSong != -1 && currentSong < (int)musicArray.size() &&
        musicQueue.isCurrentlyPlaying(*musicArray.at(currentSong))) {
        musicQueue.stop();
        if (musicQueue.getQueueCount() > 0)
            musicQueue.skip();
    }

    musicQueue.setParams(44100, 2);
    currentSongHandle = gSoloud.play(musicQueue, musicVolume, 0, true);
    musicArray.at(song)->setLooping(loop);
    musicQueue.play(*musicArray.at(song));

    currentSong = song;
    looping = loop;

    gSoloud.setPause(currentSongHandle, false);
""",
"""    // 无条件停掉旧 voice 并清空队列中全部残留的 OpenMPT 实例。
    // 必须先 gSoloud.stop() 再 drain，避免音频线程仍在访问 mSource[]。
    gSoloud.stop(currentSongHandle);
    currentSongHandle = 0;
    musicQueue.stop();
    while (musicQueue.getQueueCount() > 0)
        musicQueue.skip();

    try {
        musicQueue.setParams(44100, 2);
        currentSongHandle = gSoloud.play(musicQueue, musicVolume, 0, true);
        musicArray.at(song)->setLooping(loop);
        musicQueue.play(*musicArray.at(song));
    } catch (...) {
        // 堆耗尽时 OpenMPT 解码实例创建抛 std::bad_alloc。
        // catch 内必须零内存分配（不能调用 log()/std::string）。
        currentSong = -1;
        currentSongHandle = 0;
        return;
    }

    currentSong = song;
    looping = loop;

    gSoloud.setPause(currentSongHandle, false);
""",
                 "liba_sdl_audio.cpp: startSong 停止旧 voice 并完全清空队列")

    replace_once(audio,
"""void stopSong() {
    if (!audioInitialized || currentSong == -1)
        return;

    musicQueue.stop();

    if (musicQueue.getQueueCount() > 0)
        musicQueue.skip();

    currentSong = -1;
}
""",
"""void stopSong() {
    if (!audioInitialized)
        return;

    // 停止活跃 voice，然后逐个释放队列里所有 OpenMPT/WavStream 实例
    gSoloud.stop(currentSongHandle);
    currentSongHandle = 0;
    musicQueue.stop();
    while (musicQueue.getQueueCount() > 0)
        musicQueue.skip();

    currentSong = -1;
}
""",
                 "liba_sdl_audio.cpp: stopSong 停止 voice 并完全清空队列")

    replace_once(audio,
"""    soundEffects[n].setVolume((float)savefile->settings.sfxVolume / 10);
    gSoloud.play(soundEffects[n]);
""",
"""    try {
        soundEffects[n].setVolume((float)savefile->settings.sfxVolume / 10);
        gSoloud.play(soundEffects[n]);
    } catch (...) {
        // 音效分配失败不影响游戏进行
    }
""",
                 "liba_sdl_audio.cpp: sfx 异常保护")


def patch_fix13(src):
    """fix13：
    1. 底部模式说明小字乱码/残影：
       - 扩大滚动条 tile 清零范围，覆盖负 scrollOffset 时的前置 tile（此前仅清 672 起，
         短说明居中时显示基点左移到 659，上一条长说明尾部如「数。」残留在 659..671）；
       - slowPrint 每批绘制前清零整条 80 tiles（setSpriteTileRow 为 OR 写入），
         解除 w<288 截断并加安全边界；
       - 底部说明两侧紫色方块光标限位在屏幕内（长说明时原公式算出 -16 / 240
         被裁掉），修复「有的小字没有选中光标」。
    2. 结算姓名栏「完成」光标按真实 16px 字宽左右对称（中心 15*8=120）。
    3. Marathon 等模式 HUD 拖慢/标签消失：WordSprite::setText 按实际 tall 清 12/24 tiles，
       消除相邻 HUD 标签与数字 tile 区重叠清零，减少每帧清零量。
    """
    menu_h = os.path.join(src, "include", "menu.h")
    menu_sys = os.path.join(src, "source", "menuSystem.cpp")
    spo = os.path.join(src, "source", "screenPlayOptions.cpp")
    scene = os.path.join(src, "source", "scene.cpp")
    sg = os.path.join(src, "source", "screenGraphics.cpp")
    main_cpp = os.path.join(src, "source", "main.cpp")
    text_cpp = os.path.join(src, "source", "text.cpp")

    # --- 1a. slowPrint 整条清零 + 解除 288 截断 ---
    replace_once(menu_h,
"""            int counter = count;
            while ((w <= (maxWidth) + scroll) && (cursor < (int)text.size()) &&
                   (w < 288) && counter--) {""",
"""            int counter = count;
            while ((w <= (maxWidth) + scroll) && (cursor < (int)text.size()) &&
                   (w < 376) && counter--) {""",
                 "menu.h: slowPrint 376 上限")

    replace_once(menu_h,
"""        if (text == "") {
            clearSpriteTiles(startTiles,
                             tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 0);
            // memset32(&tile_mem[4][startTiles], 0, 12 * 8);
            return;
        }

        width = getVariableWidth(text);

        clearSpriteTiles(startTiles,
                         tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);
""",
"""        if (text == "") {
            clearSpriteTiles(startTiles - 32, 80, 1);
            return;
        }

        width = getVariableWidth(text);

        clearSpriteTiles(startTiles - 32, 80, 1);
""",
                 "menu.h: setTextSlow 整条清零")

    # --- 1b. 扩大各场景滚动条清零范围（覆盖负 scrollOffset 左移 tile） ---
    for path, old, new, label in [
        (scene, "clearSpriteTiles(672, 144, 1);", "clearSpriteTiles(640, 176, 1);", "scene.cpp"),
        (scene, "clearSpriteTiles(864, 144, 1);", "clearSpriteTiles(832, 176, 1);", "scene.cpp"),
        (spo,   "clearSpriteTiles(672, 144, 1);", "clearSpriteTiles(640, 176, 1);", "screenPlayOptions.cpp"),
        (sg,    "clearSpriteTiles(576, 36, 1);",  "clearSpriteTiles(544, 80, 1);",  "screenGraphics.cpp"),
    ]:
        txt = open(path, encoding="utf-8").read()
        cnt = txt.count(old)
        if cnt < 1:
            raise RuntimeError("fix13: %s 未找到 %s" % (label, old))
        open(path, "w", encoding="utf-8").write(txt.replace(old, new))
        print("打补丁: %s: 滚动说明清零范围 %d 处" % (label, cnt))

    # --- 1c. naprintSpriteOffset 安全边界 ---
    replace_once(text_cpp,
"""                    const int cx = cursor + px;
                    if (cx >= 288) continue;  // 不越界写到相邻 WordSprite/其他精灵""",
"""                    const int cx = cursor + px;
                    if (cx < 0 || cx >= 384) continue;  // 不越界写到相邻 WordSprite/其他精灵""",
                 "text.cpp: naprintSpriteOffset 汉字边界")
    replace_once(text_cpp,
"""                if (cursor >= 288) {
                    cursor += fontWidths[character][1] + fontGap;""",
"""                if (cursor < 0 || cursor >= 384) {
                    cursor += fontWidths[character][1] + fontGap;""",
                 "text.cpp: naprintSpriteOffset ASCII 边界")
    replace_once(text_cpp,
"""                    const int color = cnGlyphPixel(bits, px, py, CN_BIG_FONT_SIZE);
                    if (!color || cursor + px >= 160) continue;""",
"""                    const int color = cnGlyphPixel(bits, px, py, CN_BIG_FONT_SIZE);
                    if (!color || cursor + px < 0 || cursor + px >= 160) continue;""",
                 "text.cpp: naprintSpriteOffsetBig 汉字边界")
    replace_once(text_cpp,
"""                        if (grid[py][px] && cursor + px < 160)""",
"""                        if (grid[py][px] && cursor + px >= 0 &&
                            cursor + px < 160)""",
                 "text.cpp: naprintSpriteOffsetBig ASCII 边界")

    # --- 1d. 底部说明小字两侧光标：始终留在屏幕内并紧贴文字两端 ---
    # 原公式在长说明（min(scrollTextLength,width)≈240）时算出 x=-16 / x=240，
    # 光标被裁到屏幕外，看起来「有的说明没有光标」。
    marker_old = """                    for (int i = 0; i < 2; i++) {
                        sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                        sprite_set_pos(scrollSideSprites[i],
                                       240 / 2 +
                                           ((i * 2) - 1) *
                                               (min(scrollTextLength, width) / 2) -
                                           16 * (i == 0),
                                       152 - 4);
                    }"""
    marker_new = """                    const int half = min(scrollTextLength, width) / 2;
                    for (int i = 0; i < 2; i++) {
                        sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                        sprite_set_pos(
                            scrollSideSprites[i],
                            (i == 0) ? max(2, 240 / 2 - half - 14)
                                     : min(230, 240 / 2 + half + 6),
                            152 - 4);
                    }"""
    marker_old2 = """            for (int i = 0; i < 2; i++) {
                sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                sprite_set_pos(scrollSideSprites[i],
                               240 / 2 +
                                   ((i * 2) - 1) *
                                       (min(scrollTextLength, width) / 2) -
                                   16 * (i == 0),
                               152 - 4);
            }"""
    marker_new2 = """            const int half = min(scrollTextLength, width) / 2;
            for (int i = 0; i < 2; i++) {
                sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                sprite_set_pos(
                    scrollSideSprites[i],
                    (i == 0) ? max(2, 240 / 2 - half - 14)
                             : min(230, 240 / 2 + half + 6),
                    152 - 4);
            }"""
    marker_old3 = """                for (int i = 0; i < 2; i++) {
                    sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                    sprite_set_pos(scrollSideSprites[i],
                                   240 / 2 +
                                       ((i * 2) - 1) *
                                           (min(scrollTextLength, width) / 2) -
                                       16 * (i == 0),
                                   152 - 4);
                }"""
    marker_new3 = """                const int half = min(scrollTextLength, width) / 2;
                for (int i = 0; i < 2; i++) {
                    sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                    sprite_set_pos(
                        scrollSideSprites[i],
                        (i == 0) ? max(2, 240 / 2 - half - 14)
                                 : min(230, 240 / 2 + half + 6),
                        152 - 4);
                }"""
    for path, label in [(scene, "scene.cpp"), (spo, "screenPlayOptions.cpp")]:
        txt = open(path, encoding="utf-8").read()
        total = 0
        for o, n in [(marker_old, marker_new), (marker_old2, marker_new2),
                     (marker_old3, marker_new3)]:
            total += txt.count(o)
            txt = txt.replace(o, n)
        if total < 1:
            raise RuntimeError("fix13: %s 未找到滚动说明光标公式" % label)
        open(path, "w", encoding="utf-8").write(txt)
        print("打补丁: %s: 底部说明光标限位 %d 处" % (label, total))

    # --- 1e. 游玩选项页每帧无条件隐藏底部说明光标（仅刷新帧才恢复）---
    replace_once(spo,
"""        for (auto& scrollSideSprite : scrollSideSprites) {
            sprite_hide(scrollSideSprite);
        }
    } else {
        startSprite.hide();
    }""",
"""        // 底部说明光标常驻显示（此前每帧隐藏、仅 refreshText 帧恢复导致时有时无）
        if (!scrollText.empty() && !onScore) {
            const int w = (savefile->settings.aspectRatio == 0) ? 240 : 214;
            const int half = min(scrollTextLength, w) / 2;
            for (int i = 0; i < 2; i++) {
                sprite_unhide(scrollSideSprites[i], ATTR0_AFF);
                sprite_set_pos(
                    scrollSideSprites[i],
                    (i == 0) ? max(2, 240 / 2 - half - 14)
                             : min(230, 240 / 2 + half + 6),
                    152 - 4);
            }
        } else {
            for (auto& scrollSideSprite : scrollSideSprites)
                sprite_hide(scrollSideSprite);
        }
    } else {
        startSprite.hide();
    }""",
                 "screenPlayOptions.cpp: 底部说明光标常驻显示")

    # --- 2. 结算 DONE 光标按真实 16px 字宽对称 ---
    replace_once(main_cpp,
"""    auto bigCenter = [](const char* str, int y) {
        int w = (getVariableWidthBig(str) + 7) / 8;
        aprintBig(str, 15 - w / 2, y, 0);
    };""",
"""    auto bigCenter = [](const char* str, int y) {
        int w = aprintBigTileWidth(str);
        aprintBig(str, 15 - w / 2, y, 0);
    };""",
                 "main.cpp: bigCenter 按实际 tile 宽居中")

    replace_once(main_cpp,
"""                const int x = (16 * 8) -
                              ((32 + 8) / 2 + offset + 6) * ((i) ? -1 : 1) - 8;""",
"""                // 按 DONE 实际 16px 字宽（4 tiles = 32px）左右对称，中心 15*8=120
                const int halfW = aprintBigTileWidth("DONE") * 4;
                const int x = 15 * 8 -
                              (halfW + offset + 6) * ((i) ? -1 : 1) -
                              (i ? 0 : 8);""",
                 "main.cpp: 结算 DONE 光标左右对称")

    # --- 3. HUD 相邻 WordSprite tile 重叠清零修复 ---
    replace_once(menu_sys,
"""    if (text.empty()) {
        clearSpriteTiles(startTiles,
                         autoTallCjk ? (big ? 40 : 24)
                                     : ((big) ? 20 : 12), 1);
        return;
    }

    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);

    clearSpriteTiles(startTiles,
                     autoTallCjk ? (big ? 40 : 24)
                                 : (tall ? (big ? 40 : 24)
                                         : ((big) ? 20 : 12)), 1);""",
"""    if (text.empty()) {
        clearSpriteTiles(startTiles,
                         tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);
        return;
    }

    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);

    // 按实际 tall 清 24/12 tiles，避免相邻 HUD 标签与数字 tile 区重叠互相擦除
    clearSpriteTiles(startTiles,
                     tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);""",
                 "menuSystem.cpp: WordSprite::setText 按实际 tall 清零")

    replace_once(menu_sys,
"""    if (text.empty()) {
        clearSpriteTiles(startTiles,
                         autoTallCjk ? (big ? 40 : 24)
                                     : ((big) ? 20 : 12), 0);
        return;
    }

    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);

    clearSpriteTiles(startTiles,
                     autoTallCjk ? (big ? 40 : 24)
                                 : (tall ? (big ? 40 : 24)
                                         : ((big) ? 20 : 12)), 1);""",
"""    if (text.empty()) {
        clearSpriteTiles(startTiles,
                         tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 0);
        return;
    }

    width = tall ? getVariableWidthBig(text) : getVariableWidth(text);

    clearSpriteTiles(startTiles,
                     tall ? (big ? 40 : 24) : ((big) ? 20 : 12), 1);""",
                 "menuSystem.cpp: WordSprite::setTextNum 按实际 tall 清零")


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
