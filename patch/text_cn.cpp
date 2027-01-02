/*
 * text_cn.cpp — Apotris 汉化版文字渲染（UTF-8 + 8x8 4bpp 中文点阵）
 *
 * 基于 v4.2.0 的 source/text.cpp 改造，保持 include/text.h 的全部函数签名不变，
 * 可直接替换 source/text.cpp 使用。
 *
 * 改造点：
 *   1. 新增 UTF-8 解码：ASCII 字符沿用原有 font1tiles_bin / font3x5 渲染；
 *      3 字节 UTF-8 序列（中文）经 cn_glyph_map 查表，用 cn_font_bin 的 8x8
 *      4bpp 点阵逐像素绘制，占 1x1 个 8x8 tile（宽 8px，高 8px），与原版
 *      英文同规格，不超 UI 行高；4bpp 灰阶（白主笔画 + 浅灰抗锯齿边缘）保证饱满清晰。
 *   2. getVariableWidth 支持中文宽度（8px + 间距）。
 *   3. 所有绘制函数入口先调用 cn_translate() 做「英文 -> 中文」查表替换，
 *      因此无需改动 30 个 UI 源文件里的字符串字面量，也不会破坏
 *      descriptions.cpp 中 if (element == "Marathon") 这类内部 key 匹配。
 *
 * 依赖：由 gen_cn_font.py 生成的 cn_font_bin.h / cn_font_map.h，
 *       由 apply_translation.py 生成的 cn_translations.h。
 *
 * 注意：本文件未在 devkitPro 环境编译验证（本机无 devkitA64 工具链），
 *       请在装有 devkitPro 的 Linux/WSL 环境编译并实机调试。
 */
#include "def.h"
#include "logging.h"
#include "platform.hpp"
#include <posprintf.h>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>

#include "font1tiles_bin.h"
#include "cn_font_bin.h"
#include "cn_font_big_bin.h"
#include "cn_font_map.h"
#include "cn_translations.h"

static int allocatedTiles = 0;
const int allocateStart = 124;

// aprintColor 每帧都会被 showScore()/HUD 等循环调用，不能像 naprintColor 那样
// 每次为汉字分配新 tile（否则 allocatedTiles 无限增长、越界覆盖 VRAM 导致崩溃与残影）。
// 按 codepoint 缓存已分配的静态汉字 tile，clearText() 时一并清空。
static std::unordered_map<unsigned int, int> aprintCjkCache;
// clearText() 中需清空大字缓存，在此前置声明（key 仅为 codepoint，
// 同一字形不同调色板由 tilemap 条目的 pal 决定，无需重复分配 tile）
static std::unordered_map<unsigned int, int> aprintBigCache;
// 16px 大字字形占用的 tileset tile；clearSmallText() 借此跳过它们，
// 避免清理小字区时误删大字字形缓存导致缺笔画/乱码
static std::unordered_set<unsigned int> bigGlyphTiles;

// 中文点阵为 4bpp，与主调色板 fontPalettes[lightMode][1] 一致：
//   0=透明, 2=#f8f8f8白(主笔画), 3=#505050深灰, 4=#c8d8e0浅灰(抗锯齿边缘)。
// gen_cn_font.py 直接输出 2/4 灰阶值，逐像素写入即可，与原版英文 font1tiles_bin
// 完全同规格、同样饱满清晰，且严格占 1x1 tile（8x8），不超 UI 行高。
// 返回字形 bits 中 (px,py) 处像素的 4bpp 颜色值（高半字节在前）。
static inline int cnGlyphPixel(const unsigned char* bits, int px, int py,
                               int size = CN_FONT_SIZE) {
    const int rowBytes = size / 2;  // 4bpp：每 2 像素 1 字节
    const unsigned char b = bits[py * rowBytes + (px >> 1)];
    return (px & 1) ? (b & 0xf) : (b >> 4);
}

class TextArea {
public:
    int tileId{};
    int startX{};
    int startY{};
    int endX{};
    int endY{};

    TextArea() = default;
    TextArea(int tid, int sx, int sy, int ex, int ey) {
        tileId = tid;
        startX = sx;
        endX = ex;
        startY = sy;
        endY = ey;
    }
};

TextArea* textArea = nullptr;

/* ---------- UTF-8 解码与翻译 ---------- */

struct Utf8Char {
    unsigned int codepoint;  // Unicode 码点
    int byteLen;             // 该字符占用的 UTF-8 字节数
};

static Utf8Char decodeUtf8(const std::string& s, int i) {
    unsigned char c = (unsigned char)s[i];
    if (c < 0x80) return {c, 1};
    if ((c & 0xE0) == 0xC0 && i + 1 < (int)s.size())
        return {((c & 0x1F) << 6) | ((unsigned char)s[i + 1] & 0x3F), 2};
    if ((c & 0xF0) == 0xE0 && i + 2 < (int)s.size())
        return {((c & 0x0F) << 12) | (((unsigned char)s[i + 1] & 0x3F) << 6) |
                    ((unsigned char)s[i + 2] & 0x3F),
                3};
    if ((c & 0xF8) == 0xF0 && i + 3 < (int)s.size())
        return {((c & 0x07) << 18) | (((unsigned char)s[i + 1] & 0x3F) << 12) |
                    (((unsigned char)s[i + 2] & 0x3F) << 6) |
                    ((unsigned char)s[i + 3] & 0x3F),
                4};
    return {c, 1};
}

static bool isCjk(unsigned int cp) {
    auto it = cn_glyph_map.find(cp);
    return it != cn_glyph_map.end();
}

// 运行时翻译：精确匹配优先；再处理两类拼接串：
//   "Settings > Video"  -> "设置 > 视频"（路径按 " > " 分段）
//   "Score: 216"        -> "得分：216"（统计/提示行按 "Key:" 前缀替换，保留动态值）
static std::string cn_lookup(const std::string& s) {
    auto it = cn_translations.find(s);
    return (it != cn_translations.end()) ? it->second : s;
}

// 核心查表：精确匹配 -> " > " 路径分段 -> "Key:" 冒号前缀（保留动态值）
static std::string cn_core(const std::string& s) {
    auto it = cn_translations.find(s);
    if (it != cn_translations.end()) return it->second;

    const std::string sep = " > ";
    if (s.find(sep) != std::string::npos) {
        // 递归翻译每一段路径（如 "设置 > Audio > Track List"），
        // 避免只拆一次导致后段整串未命中翻译表
        std::string out;
        size_t pos = 0;
        while (true) {
            size_t p = s.find(sep, pos);
            std::string seg =
                (p == std::string::npos) ? s.substr(pos) : s.substr(pos, p - pos);
            out += cn_core(seg);
            if (p == std::string::npos) break;
            out += sep;
            pos = p + sep.size();
        }
        return out;
    }

    // 动态编号标签："Track 1" -> "曲目 1"
    if (s.size() > 6 && s.compare(0, 6, "Track ") == 0) {
        std::string rest = s.substr(6);
        bool numeric = true;
        for (char ch : rest) {
            if (ch < '0' || ch > '9') numeric = false;
        }
        if (numeric) return "曲目 " + rest;
    }

    // 动态分钟值："5MIN"/"10MIN"/"30MIN" -> "5分钟"/"10分钟"/"30分钟"
    // （存档自动保存频率、自动睡眠延迟等均由此拼接）
    if (s.size() > 3 && s.compare(s.size() - 3, 3, "MIN") == 0) {
        std::string num = s.substr(0, s.size() - 3);
        bool numeric = !num.empty();
        for (char ch : num) {
            if (ch < '0' || ch > '9') numeric = false;
        }
        if (numeric) return num + "分钟";
    }

    size_t c = s.find(": ");
    if (c == std::string::npos) c = s.find(':');
    if (c != std::string::npos) {
        std::string key = s.substr(0, c + 1);  // 含冒号，如 "Score:"
        auto kit = cn_translations.find(key);
        if (kit != cn_translations.end()) {
            std::string rest = s.substr(c + 1);
            if (!rest.empty() && rest[0] == ' ') rest.erase(0, 1);
            return kit->second + rest;
        }
    }
    return s;
}

// 运行时翻译：先按 cn_core 查表；若未命中，再剥离首尾光标/括号包裹
// （如 "<Normal>"、"[Right]"、" Normal>"、"<MID"），翻译内核后原样拼回包裹符。
// 这样选项值在带 "< >" 选择光标或 "[ ]" 按键括号时仍能正确汉化。
static std::string cn_translate(const std::string& str) {
    std::string r = cn_core(str);
    if (r != str) return r;

    // 按键提示是运行时拼接的（"Press L"/"Press -"/"Hold ZL" 等），
    // 无法逐句查表；先汉化固定前缀再递归翻译剩余按键名。
    if (str.size() > 6 && str.compare(0, 6, "Press ") == 0) {
        std::string prefix = cn_core("Press ");
        if (prefix != "Press ")
            return prefix + cn_translate(str.substr(6));
    }
    if (str.size() > 5 && str.compare(0, 5, "Hold ") == 0) {
        std::string prefix = cn_core("Hold ");
        if (prefix != "Hold ")
            return prefix + cn_translate(str.substr(5));
    }

    size_t b = 0, e = str.size();
    std::string pre, post;
    while (b < e && (str[b] == '<' || str[b] == '[' || str[b] == ' ')) {
        pre += str[b];
        b++;
    }
    while (e > b && (str[e - 1] == '>' || str[e - 1] == ']' || str[e - 1] == ' ')) {
        post = str[e - 1] + post;
        e--;
    }
    if (b < e && (!pre.empty() || !post.empty())) {
        std::string core = str.substr(b, e - b);
        std::string tcore = cn_core(core);
        if (tcore != core) return pre + tcore + post;
    }
    return str;
}

// 供 menu.h 的 setTextSlow 翻译整句滚动说明（逐字符绘制前先整句翻译）
std::string cnTranslate(std::string str) { return cn_translate(str); }

// 为 aprintColor 分配 1 个 8x8 tile 并绘制一个 8x8 汉字，
// 返回起始 tile 索引（clearText 会统一回收 allocateStart 之后的动态 tile）。
// 8x8 与 ASCII 字高一致，不会撑破 UI 行高/框宽导致错位或半截。
static int allocCjkTiles(unsigned int cp, int colorIndex) {
    auto it = cn_glyph_map.find(cp);
    if (it == cn_glyph_map.end()) return -1;
    const unsigned char* bits =
        &cn_font_bin[it->second * CN_FONT_BYTES_PER_GLYPH];

    const int base = textAllocateTile();  // 仅占 1 个 tile
    // setTilesetPixel 是 OR 写入，必须先清零，避免上一场景残留像素造成花屏
    clearTiles(2, base, 1);

    for (int j = 0; j < CN_FONT_SIZE; j++) {
        for (int k = 0; k < CN_FONT_SIZE; k++) {
            const int color = cnGlyphPixel(bits, k, j);
            if (!color) continue;
            setTilesetPixel(2, base, k, j, color);
        }
    }
    return base;
}

/* ---------- 原有函数（ASCII 行为保持不变，入口加翻译钩子） ---------- */

void aprint(std::string str, int x, int y) { aprintColor(str, x, y, 0); }

void aprintSprite(std::string str, int tile) {
    str = cn_translate(str);
    for (int i = 0; i < (int)str.length();) {
        Utf8Char u = decodeUtf8(str, i);
        if (u.codepoint < 128) {
            int c = u.codepoint - 32;
            u8* src = (u8*)&font1tiles_bin[(c - 1) * 32];
            setSpriteTile(tile, i, 0, 1, src);
        }
        i += u.byteLen;
    }
}

void aprintClearLine(int y) { clearTiles(29, 32 * y, 32); }

void aprintClearArea(int x, int y, int w, int h) {
    for (int i = y; i < h + y; i++) {
        clearTilemapEntries(29, 32 * i + x, w);
    }
}

void aprintf(int n, int x, int y) {
    char buff[30];
    posprintf(buff, "%d", n);
    aprint(buff, x, y);
}

void aprintColor(std::string str, int x, int y, int palette) {
    str = cn_translate(str);
    int cursor = 0;
    for (int i = 0; i < (int)str.length();) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            // 中文：8x8 占 1 个 tile，与 ASCII 同宽同高。
            // 按 codepoint 缓存 tile，避免每帧重复分配导致 VRAM 泄漏。
            int base = -1;
            auto it = aprintCjkCache.find(u.codepoint);
            if (it != aprintCjkCache.end()) {
                base = it->second;
            } else {
                base = allocCjkTiles(u.codepoint, 15 - palette);
                aprintCjkCache[u.codepoint] = base;
            }
            if (base >= 0) {
                const int pal = 15 - palette;
                setTile(29, x + cursor, y, tileBuild(base, false, false, pal));
            }
            cursor += 1;
        } else if (u.codepoint < 128) {
            setTile(29, x + cursor, y,
                    tileBuild(u.codepoint - 32, false, false, 15 - palette));
            cursor += 1;
        }
        i += u.byteLen;
    }
}

void clearText() {
    clearTilemap(29);
    clearTiles(2, allocateStart, allocatedTiles);
    allocatedTiles = 0;
    aprintCjkCache.clear();
    aprintBigCache.clear();
    bigGlyphTiles.clear();

    if (textArea == nullptr)
        return;

    clearTiles(2, textArea->tileId,
               (textArea->endX - textArea->startX + 1) *
                   (textArea->endY - textArea->startY));

    int counter = 0;
    for (int i = textArea->startY; i <= textArea->endY; i++)
        for (int j = textArea->startX; j <= textArea->endX; j++)
            setTile(29, j, i,
                    tileBuild(textArea->tileId + counter++, false, false, 15));
}

void setSmallTextArea(int tid, int startX, int startY, int endX, int endY) {
    if (textArea != nullptr)
        delete textArea;

    textArea = new TextArea(tid, startX, startY, endX, endY);

    int counter = 0;
    for (int i = startY; i <= endY; i++)
        for (int j = startX; j <= endX; j++)
            setTile(29, j, i,
                    tileBuild(textArea->tileId + counter++, false, false, 15));
}

void clearSmallText() {
    if (textArea == nullptr)
        return;
    const int count = (textArea->endX - textArea->startX + 1) *
                      (textArea->endY - textArea->startY);
    // 逐 tile 清理，跳过 16px 大字字形缓存占用的 tile（512 tiles 空间里
    // 小字区与动态字形区有重叠，整段 memset 会把大字打碎成乱码）
    for (int i = 0; i < count; i++) {
        const int tile = textArea->tileId + i;
        if (bigGlyphTiles.count(tile))
            continue;
        clearTiles(2, tile, 1);
    }
}

void resetSmallText() {
    if (textArea == nullptr)
        return;

    clearSmallText();

    if (textArea != nullptr) {
        delete textArea;
        textArea = nullptr;
    }
}

/* ---------- 3x5 小字渲染（支持 UTF-8 中文） ---------- */

// ASCII 由 GameHanFont-8px.ttf 与中文同源生成，统一 4px 半宽（x=0..3），
// 故所有可打印字符 start=0 / end=4；与 8px 中文形成标准全角:半角 = 8:4 比例。
const u8 fontWidths[97][2] = {
    {0, 0}, // 0: 空格（单独走 spaceWidth）
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
    {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4}, {0, 4},
};

const u16 font3x5[96] = {
    0x0000, 0x4904, 0xb400, 0xbefa, 0x7bbc, 0xa54a, 0x555c, 0x4800, 0x2922,
    0x4494, 0x1550, 0xba0,  0x0028, 0x0380, 0x0004, 0x2548, 0x76dc, 0x592e,
    0xc5ce, 0xc51c, 0x92f2, 0xf39c, 0x73dc, 0xe548, 0x77dc, 0x779c, 0x0820,
    0x0828, 0x2a22, 0x1c70, 0x88a8, 0xe504, 0x56c6, 0x77da, 0x775c, 0x7246,
    0xd6dc, 0x73ce, 0x73c8, 0x72d6, 0xb7da, 0xe92e, 0x64d4, 0xb75a, 0x924e,
    0xbeda, 0xd6da, 0x56d4, 0xd7c8, 0x76f6, 0x775a, 0x711c, 0xe924, 0xb6d6,
    0xb6d4, 0xb6fa, 0xb55a, 0xb524, 0xe54e, 0x6926, 0x9112, 0x6496, 0x5400,
    0x000e, 0x4400, 0x0ed6, 0x9adc, 0x0e46, 0x2ed6, 0x0ee6, 0x5668, 0x559d,
    0x935a, 0x4122, 0x4129, 0x975a, 0x4922, 0x17da, 0x1ada, 0x0ad4, 0xd6e9,
    0x76b3, 0x1748, 0x0f1c, 0x9a46, 0x16d6, 0x16dc, 0x16fa, 0x155a, 0xb595,
    0x1cae, 0x6b26, 0x4924, 0xc9ac, 0x5400, 0x56f0,
};

const int fontHeight = 8;

// 16px 大字 ASCII：由同源 8px ASCII 的主笔画（ink=4）放大 2 倍到 8x16，
// 再按 16px 中文完全相同的「右下 1px」投影规则生成 shadow=3。
// 不能直接放大 8px 字库里已有的投影，否则 <> 四周会出现 2px 粗重阴影，
// 与中文点阵的右下细投影不统一。
static void bigAsciiGrid(unsigned int cp, int grid[16][16]) {
    for (int y = 0; y < 16; y++)
        for (int x = 0; x < 16; x++)
            grid[y][x] = 0;

    const int ch = cp - 32;
    if (ch <= 0 || ch >= 95) return;
    TILE* src = (TILE*)&font1tiles_bin[(ch - 1) * 32];

    bool core[16][16] = {};
    for (int py = 0; py < fontHeight; py++) {
        const int row = src->data[py];
        if (!row) continue;
        for (int px = 0; px < 8; px++) {
            const int color = (row >> (4 * px)) & 0xf;
            if (color != 4 && color != 2) continue;  // 排除 3=投影
            for (int dy = 0; dy < 2; dy++)
                for (int dx = 0; dx < 2; dx++)
                    core[py * 2 + dy][px * 2 + dx] = true;
        }
    }
    for (int y = 0; y < 16; y++)
        for (int x = 0; x < 16; x++)
            if (core[y][x]) grid[y][x] = 2;
    for (int y = 0; y < 16; y++) {
        for (int x = 0; x < 16; x++) {
            if (!core[y][x]) continue;
            if (y + 1 < 16 && !core[y + 1][x] && !grid[y + 1][x])
                grid[y + 1][x] = 3;
            if (x + 1 < 16 && !core[y][x + 1] && !grid[y][x + 1])
                grid[y][x + 1] = 3;
        }
    }
}

// 16px 大字 tilemap 缓存：每个字形占 2x2=4 个连续 tile，key = (codepoint<<4)|palette
static int allocBigGlyph(unsigned int cp) {
    auto it = aprintBigCache.find(cp);
    if (it != aprintBigCache.end())
        return it->second;

    // 汉字 2x2=4 个连续 tile（占满 16x16）；ASCII 放大到 8x16 只占
    // 竖直 2 个 tile，水平步进 1 tile（8px），避免英文间距过宽。
    const bool ascii = (cp >= 32 && cp < 128);
    const int base = textAllocateTile();
    const int tiles = ascii ? 2 : 4;
    for (int i = 1; i < tiles; i++)
        textAllocateTile();
    // 关键：setTilesetPixel 为 OR 写入，若新 tile 未清零，会叠加旧场景残留像素
    // 造成 C1/C2 等字形偶发花屏（重进场景后 clearText 清零才消失）
    clearTiles(2, base, tiles);
    for (int i = 0; i < tiles; i++)
        bigGlyphTiles.insert(base + i);

    auto put = [&](int px, int py, int color) {
        if (!color) return;
        const int t = base + (py >> 3) * (ascii ? 1 : 2) + (px >> 3);
        setTilesetPixel(2, t, px & 7, py & 7, color);
    };

    if (cp >= 0x80 && cn_glyph_map.count(cp)) {
        const unsigned char* bits =
            &cn_font_big_bin[cn_glyph_map.at(cp) * CN_BIG_FONT_BYTES_PER_GLYPH];
        for (int py = 0; py < CN_BIG_FONT_SIZE; py++)
            for (int px = 0; px < CN_BIG_FONT_SIZE; px++)
                put(px, py, cnGlyphPixel(bits, px, py, CN_BIG_FONT_SIZE));
    } else if (ascii) {
        int grid[16][16];
        bigAsciiGrid(cp, grid);
        // 只占 1 列 tile（x=0..7），右下投影最右一列 x=8 自然裁掉，
        // 保证不跨 tile 串位，C1..C5 与 <> 均清晰且阴影统一。
        for (int py = 0; py < 16; py++)
            for (int px = 0; px < 8; px++)
                put(px, py, grid[py][px]);
    }
    aprintBigCache[cp] = base;
    return base;
}

// 16px 大字 tilemap 绘制（x/y 为 8x8 tile 坐标）
// 汉字占 2x2 tiles；ASCII 放大后占 1x1 tile，垂直居中，避免英文间距过宽
void aprintBig(std::string str, int x, int y, int palette) {
    str = cn_translate(str);
    const int pal = 15 - palette;
    int cursor = 0;
    for (int i = 0; i < (int)str.length();) {
        Utf8Char u = decodeUtf8(str, i);
        if (u.codepoint == ' ') {
            cursor += 1;
        } else {
            int base = allocBigGlyph(u.codepoint);
            const bool ascii = (u.codepoint >= 32 && u.codepoint < 128);
            setTile(29, x + cursor, y, tileBuild(base, false, false, pal));
            setTile(29, x + cursor, y + 1,
                    tileBuild(base + (ascii ? 1 : 2), false, false, pal));
            if (!ascii) {
                setTile(29, x + cursor + 1, y,
                        tileBuild(base + 1, false, false, pal));
                setTile(29, x + cursor + 1, y + 1,
                        tileBuild(base + 3, false, false, pal));
                cursor += 2;
            } else {
                cursor += 1;
            }
        }
        i += u.byteLen;
    }
}

const int fontGap = 1;
const int spaceWidth = 6;

int getVariableWidth(std::string str) {
    str = cn_translate(str);
    int widthCount = 0;
    for (int i = 0; i < (int)str.size();) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            widthCount += CN_FONT_SIZE + fontGap;  // 汉字 8px + 间距
        } else if (u.codepoint < 128) {
            int c = u.codepoint - 32;
            widthCount += c ? (fontWidths[c][1] + fontGap) : spaceWidth;
        }
        i += u.byteLen;
    }
    return widthCount;
}

// 菜单大字（16x16）宽度：汉字 16px + 间距；ASCII 仍为 8px 字高，
// 但为与 16px 汉字视觉协调，ASCII 宽度按 2 倍计并在绘制时放大 2 倍。
int getVariableWidthBig(std::string str) {
    str = cn_translate(str);
    int widthCount = 0;
    for (int i = 0; i < (int)str.size();) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            widthCount += CN_BIG_FONT_SIZE + fontGap;  // 汉字 16px + 间距
        } else if (u.codepoint < 128) {
            int c = u.codepoint - 32;
            widthCount += c ? ((fontWidths[c][1] << 1) + fontGap) : (spaceWidth << 1);
        }
        i += u.byteLen;
    }
    return widthCount;
}

// aprintBig 实际按 tile 步进的宽度（汉字 2 tile、ASCII/空格 1 tile），
// 供 16px 大字精确居中使用，避免 getVariableWidthBig 对 ASCII 的 2 倍估算。
int aprintBigTileWidth(std::string str) {
    str = cn_translate(str);
    int tiles = 0;
    for (int i = 0; i < (int)str.size();) {
        Utf8Char u = decodeUtf8(str, i);
        tiles += isCjk(u.codepoint) ? 2 : 1;
        i += u.byteLen;
    }
    return tiles;
}

void naprint(std::string str, int x, int y) { naprintColor(str, x, y, 15); }

void naprintColor(std::string str, int x, int y, int palette) {
    str = cn_translate(str);
    const int len = str.size();
    int widthCount = getVariableWidth(str);

    const int tileW = ((widthCount) >> 3) + (((x + widthCount) & 0x7) != 0) + 1;
    const int tileH = ((fontHeight) >> 3) + (((y + fontHeight) & 0x7) != 0) + 1;

    const int allocatePosition = allocateStart + allocatedTiles;
    const int toAllocate = tileW * tileH;
    allocatedTiles += toAllocate;
    // 清零新分配的 tile：setTilesetPixel 为 OR 写入，残留会导致 C1/C2 花屏
    clearTiles(2, allocatePosition, toAllocate);

    const int offsetx = x & 0x7;
    const int offsety = y & 0x7;
    int cursor = 0;
    for (int i = 0; i < len;) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            // 汉字点阵通过临时 textArea 绘制到已分配的 tile
            const int gx = cursor + offsetx;
            const int gy = offsety;
            const unsigned char* bits =
                &cn_font_bin[cn_glyph_map.at(u.codepoint) * CN_FONT_BYTES_PER_GLYPH];
            for (int py = 0; py < CN_FONT_SIZE; py++) {
                for (int px = 0; px < CN_FONT_SIZE; px++) {
                    const int color = cnGlyphPixel(bits, px, py);
                    if (!color) continue;
                    const int cx = gx + px, cy = gy + py;
                    const int toy = allocatePosition + (cy >> 3) * tileW;
                    setTilesetPixel(2, toy + (cx >> 3), cx & 0x7, cy & 0x7, color);
                }
            }
            cursor += CN_FONT_SIZE + fontGap;
        } else if (u.codepoint < 128) {
            const int character = u.codepoint - 32;
            if (!character) {
                cursor += spaceWidth;
            } else {
                TILE* src = (TILE*)&font1tiles_bin[(character - 1) * 32];
                const int start = fontWidths[character][0];
                const int end = fontWidths[character][1];
                for (int py = 0; py < fontHeight; py++) {
                    const int row = src->data[py];
                    if (!row) continue;
                    const int cy = (py + offsety);
                    const int toy = (allocatePosition + ((cy) >> 3) * (tileW));
                    for (int px = 0; px < end; px++) {
                        const int color = ((row) >> (4 * (px + start))) & 0xf;
                        if (color) {
                            const int cx = (px + cursor + offsetx);
                            setTilesetPixel(2, toy + ((cx) >> 3), cx & 0x7,
                                            cy & 0x7, color);
                        }
                    }
                }
                cursor += fontWidths[character][1] + fontGap;
            }
        }
        i += u.byteLen;
    }

    int counter = 0;
    for (int ty = 0; ty < tileH; ty++) {
        for (int tx = 0; tx < tileW; tx++) {
            setTile(29, (x >> 3) + tx, (y >> 3) + ty,
                    tileBuild(allocatePosition + counter++, false, false, palette));
        }
    }
}

void naprintSprite(std::string str, int tile) {
    naprintSpriteOffset(str, tile, 0);
}

// 菜单大字：写 32x16 sprite 的一个像素。
// 3 个 32x16 sprite 横排（startTile + i*8），每个 sprite 为 4 列 x 2 行 tile（行优先）。
// 全局像素 (cx, py), cx∈[0,96), py∈[0,16) 的 tile 索引：
//   tileIdx = startTile + (cx/32)*8 + (py/8)*4 + ((cx%32)/8)
static inline void setBigSpritePixel(int startTile, int cx, int py, int color) {
    const int s = (cx >> 5);             // 0..2，第几个 32x16 sprite
    const int lx = (cx & 31);
    const int tileCol = (lx >> 3);       // 0..3，sprite 内 tile 列
    const int tileRow = (py >> 3);       // 0..1，sprite 内 tile 行
    const int tileIdx = startTile + s * 8 + tileRow * 4 + tileCol;
    setSpritePixel(tileIdx, 0, 0, 1, cx & 0x7, py & 0x7, color);
}

void naprintSpriteBig(std::string str, int tile) {
    naprintSpriteOffsetBig(str, tile, 0);
}

IWRAM_CODE void naprintSpriteOffsetBig(std::string str, int tile, int col) {
    str = cn_translate(str);
    const int len = (int)str.size();
    int cursor = col;
    for (int i = 0; i < len;) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            const unsigned char* bits =
                &cn_font_big_bin[cn_glyph_map.at(u.codepoint) *
                                 CN_BIG_FONT_BYTES_PER_GLYPH];
            for (int py = 0; py < CN_BIG_FONT_SIZE; py++) {
                for (int px = 0; px < CN_BIG_FONT_SIZE; px++) {
                    const int color = cnGlyphPixel(bits, px, py, CN_BIG_FONT_SIZE);
                    if (!color || cursor + px >= 160) continue;
                    setBigSpritePixel(tile, cursor + px, py, color);
                }
            }
            cursor += CN_BIG_FONT_SIZE + fontGap;
        } else if (u.codepoint < 128) {
            const int character = u.codepoint - 32;
            if (!character) {
                cursor += spaceWidth << 1;
            } else {
                // 与 16px 中文同规则：主笔画放大 2 倍 + 右下 1px 投影，
                // 避免 <> 四周出现 2px 粗阴影
                int grid[16][16];
                bigAsciiGrid(u.codepoint, grid);
                for (int py = 0; py < 16; py++)
                    for (int px = 0; px < 16; px++)
                        if (grid[py][px] && cursor + px < 160)
                            setBigSpritePixel(tile, cursor + px, py,
                                              grid[py][px]);
                cursor += (fontWidths[character][1] << 1) + fontGap;
            }
        }
        i += u.byteLen;
    }
}

IWRAM_CODE void naprintSpriteOffset(std::string str, int tile, int col) {
    str = cn_translate(str);
    const int len = (int)str.size();
    const int widthCount = getVariableWidth(str);
    const int tileW = ((widthCount) >> 3);

    int cursor = col;
    for (int i = 0; i < len;) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            const unsigned char* bits =
                &cn_font_bin[cn_glyph_map.at(u.codepoint) * CN_FONT_BYTES_PER_GLYPH];
            for (int py = 0; py < CN_FONT_SIZE; py++) {
                for (int px = 0; px < CN_FONT_SIZE; px++) {
                    const int color = cnGlyphPixel(bits, px, py);
                    if (!color) continue;
                    const int cx = cursor + px;
                    if (cx >= 288) continue;  // 不越界写到相邻 WordSprite/其他精灵
                    setSpritePixel(tile, cx >> 3, py >> 3, tileW, cx & 0x7,
                                   py & 0x7, color);
                }
            }
            cursor += CN_FONT_SIZE + fontGap;
        } else if (u.codepoint < 128) {
            const int character = u.codepoint - 32;
            if (!character) {
                cursor += spaceWidth;
            } else {
                TILE* src = (TILE*)&font1tiles_bin[(character - 1) * 32];
                const int start = fontWidths[character][0];
                const int x = cursor & 0x7;
                if (cursor >= 288) {
                    cursor += fontWidths[character][1] + fontGap;
                    i += u.byteLen;
                    continue;
                }
                for (int py = 0; py < fontHeight; py++) {
                    const int row = src->data[py];
                    if (!row) continue;
                    const int toy = (tile + ((py) >> 3) * (tileW)) + (cursor >> 3);
                    if (x) {
                        int part = (row >> (4 * start)) & ((1 << ((8 - x) * 4)) - 1);
                        setSpriteTileRow(toy, py & 0x7, part << (x * 4));
                        part = (row >> (4 * (start + 8 - x))) & ((1 << (x * 4)) - 1);
                        setSpriteTileRow(toy + 1, py & 0x7, part);
                    } else {
                        int part = (row >> (4 * start));
                        setSpriteTileRow(toy, py & 0x7, part << (x * 4));
                    }
                }
                cursor += fontWidths[character][1] + fontGap;
            }
        }
        i += u.byteLen;
    }
}

IWRAM_CODE void aprints(std::string str, int x, int y, int colorIndex) {
    if (textArea == nullptr) return;
    str = cn_translate(str);
    const bool shadow = (colorIndex == 2);
    int w = 0;
    const int rowSize = (textArea->endX - textArea->startX + 1);

    for (int i = 0; i < (int)str.length();) {
        Utf8Char u = decodeUtf8(str, i);
        if (u.codepoint == '\n') {
            w = 0; y += 8; i += u.byteLen; continue;
        }
        if (u.codepoint == ' ') {
            w += 4; i += u.byteLen; continue;
        }
        if (isCjk(u.codepoint)) {
            const unsigned char* bits =
                &cn_font_bin[cn_glyph_map.at(u.codepoint) * CN_FONT_BYTES_PER_GLYPH];
            for (int j = 0; j < CN_FONT_SIZE; j++) {
                for (int k = 0; k < CN_FONT_SIZE; k++) {
                    const int color = cnGlyphPixel(bits, k, j);
                    if (!color) continue;
                    const int gx = x + w + k, gy = y + j;
                    const int tileIdx = textArea->tileId + (gy / 8) * rowSize + (gx / 8);
                    setTilesetPixel(2, tileIdx, gx % 8, gy % 8, color);
                }
            }
            w += CN_FONT_SIZE;
        } else if (u.codepoint < 128 && u.codepoint >= 33) {
            // 与 8px 中文完全同源的 ASCII 点阵（4bpp 低半字节在前）：
            // 同 8px 字高、同 ink=4 主笔画、同 idx3 深灰投影，
            // 消除 3x5 小字与中文的基线错位和「数字没有阴影」。
            const int ch = u.codepoint - 32;
            TILE* src = (TILE*)&font1tiles_bin[(ch - 1) * 32];
            for (int j = 0; j < 8; j++) {
                const int row = src->data[j];
                if (!row) continue;
                for (int k = 0; k < 8; k++) {
                    const int color = (row >> (4 * k)) & 0xf;
                    if (!color) continue;
                    const int gx = x + w + k, gy = y + j;
                    const int tileIdx = textArea->tileId + (gy / 8) * rowSize + (gx / 8);
                    setTilesetPixel(2, tileIdx, gx % 8, gy % 8, color);
                }
            }
            w += 4;
        }
        i += u.byteLen;
    }
}

IWRAM_CODE void aprintsSprite(std::string str, int x, int y, int tileId,
                              int width, int colorIndex, int shadowColor) {
    str = cn_translate(str);
    const int tileWidth = width > 0 ? width : 1;
    int w = 0;
    for (int i = 0; i < (int)str.length();) {
        Utf8Char u = decodeUtf8(str, i);
        if (u.codepoint == '\n') {
            w = 0; y += 8; i += u.byteLen; continue;
        }
        if (u.codepoint == ' ') {
            w += 4; i += u.byteLen; continue;
        }
        if (isCjk(u.codepoint)) {
            const unsigned char* bits =
                &cn_font_bin[cn_glyph_map.at(u.codepoint) * CN_FONT_BYTES_PER_GLYPH];
            for (int j = 0; j < CN_FONT_SIZE; j++) {
                for (int k = 0; k < CN_FONT_SIZE; k++) {
                    const int color = cnGlyphPixel(bits, k, j);
                    if (!color) continue;
                    const int gx = x + w + k, gy = y + j;
                    setSpritePixel(tileId, gx / 8, gy / 8, tileWidth, gx % 8,
                                   gy % 8, color);
                }
            }
            w += CN_FONT_SIZE;
        } else if (u.codepoint < 128) {
            u16 character = font3x5[u.codepoint - 32];
            int drop = character & 1;
            int counter = 0;
            for (int j = 0; j < 5; j++) {
                for (int k = 0; k < 3; k++) {
                    int draw = (character >> (15 - counter)) & 1;
                    if (draw) {
                        const int pixelColor = (j > 2 && shadowColor >= 0)
                                                   ? shadowColor
                                                   : colorIndex + 2 * (j > 2);
                        setSpritePixel(tileId, (x + w + k) / 8, (y + j + drop) / 8,
                                       tileWidth, (x + w + k) % 8,
                                       (y + j + drop) % 8, pixelColor);
                    }
                    counter++;
                }
            }
            w += 4;
        }
        i += u.byteLen;
    }
}

int textAllocateTile() { return allocateStart + (allocatedTiles++); }
