/*
 * text_cn.cpp — Apotris 汉化版文字渲染（UTF-8 + 16x16 中文点阵）
 *
 * 基于 v4.2.0 的 source/text.cpp 改造，保持 include/text.h 的全部函数签名不变，
 * 可直接替换 source/text.cpp 使用。
 *
 * 改造点：
 *   1. 新增 UTF-8 解码：ASCII 字符沿用原有 font1tiles_bin / font3x5 渲染；
 *      3 字节 UTF-8 序列（中文）经 cn_glyph_map 查表，用 cn_font_bin 的 16x16
 *      1bpp 点阵逐像素绘制，占 2x2 个 8x8 tile（宽 16px，高 16px）。
 *   2. getVariableWidth 支持中文宽度（16px）。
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
#include <utility>

#include "font1tiles_bin.h"
#include "cn_font_bin.h"
#include "cn_font_map.h"
#include "cn_translations.h"

static int allocatedTiles = 0;
const int allocateStart = 124;

// 中文点阵在 font_pal.bin 调色板中的前景色索引（0 为透明）。
// 若实机上中文颜色不对，可对照 font_pal.bin 调整此值（1~15）。
static const int CN_INK = 1;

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

// 运行时翻译：仅当整串精确匹配翻译表时替换，否则原样返回
static std::string cn_translate(const std::string& str) {
    auto it = cn_translations.find(str);
    if (it != cn_translations.end()) return it->second;
    return str;
}

// 为 aprintColor 分配 2x2 个 8x8 tile 并绘制一个 16x16 汉字，
// 返回起始 tile 索引（clearText 会统一回收 allocateStart 之后的动态 tile）。
// 四个子 tile 按 左上/右上/左下/右下 排列，供 tilemap 2x2 引用。
static int allocCjkTiles(unsigned int cp, int colorIndex) {
    auto it = cn_glyph_map.find(cp);
    if (it == cn_glyph_map.end()) return -1;
    const unsigned char* bits =
        &cn_font_bin[it->second * CN_FONT_BYTES_PER_GLYPH];

    const int base = textAllocateTile();
    textAllocateTile();
    textAllocateTile();
    textAllocateTile();  // 连续占用 4 个 tile

    for (int j = 0; j < CN_FONT_SIZE; j++) {
        const int hi = bits[j * 2];
        const int lo = bits[j * 2 + 1];
        for (int k = 0; k < CN_FONT_SIZE; k++) {
            const bool on = (k < 8) ? ((hi >> (7 - k)) & 1) : ((lo >> (15 - k)) & 1);
            if (!on) continue;
            const int subTile = base + (j / 8) * 2 + (k / 8);
            setTilesetPixel(2, subTile, k % 8, j % 8, CN_INK);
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
            // 中文：动态分配 2x2 tile 并在 tilemap 29 写入 4 个条目
            int base = allocCjkTiles(u.codepoint, 15 - palette);
            if (base >= 0) {
                const int pal = 15 - palette;
                setTile(29, x + cursor,     y,     tileBuild(base,     false, false, pal));
                setTile(29, x + cursor + 1, y,     tileBuild(base + 1, false, false, pal));
                setTile(29, x + cursor,     y + 1, tileBuild(base + 2, false, false, pal));
                setTile(29, x + cursor + 1, y + 1, tileBuild(base + 3, false, false, pal));
            }
            cursor += 2;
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
    clearTiles(2, textArea->tileId,
               (textArea->endX - textArea->startX + 1) *
                   (textArea->endY - textArea->startY));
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

const u8 fontWidths[97][2] = {
    {1, 1}, {2, 4}, {1, 5}, {0, 7}, {0, 7}, {0, 8}, {0, 8}, {1, 3}, {1, 5},
    {2, 5}, {0, 7}, {0, 7}, {2, 3}, {0, 7}, {2, 3}, {0, 8}, {0, 8}, {0, 8},
    {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {2, 3},
    {1, 3}, {0, 5}, {0, 7}, {2, 5}, {0, 7}, {0, 8}, {0, 8}, {0, 8}, {0, 8},
    {0, 8}, {0, 7}, {0, 7}, {0, 8}, {0, 8}, {1, 6}, {1, 6}, {0, 8}, {0, 7},
    {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 8}, {1, 7}, {0, 8},
    {0, 8}, {0, 8}, {0, 8}, {0, 8}, {0, 7}, {1, 5}, {0, 8}, {2, 5}, {0, 8},
    {0, 8}, {3, 4}, {1, 7}, {1, 6}, {1, 6}, {1, 6}, {1, 6}, {1, 6}, {1, 6},
    {1, 6}, {2, 4}, {1, 5}, {1, 6}, {1, 5}, {0, 8}, {1, 6}, {1, 6}, {1, 6},
    {1, 6}, {1, 6}, {1, 6}, {1, 6}, {1, 6}, {1, 6}, {0, 8}, {1, 6}, {1, 6},
    {1, 6}, {1, 5}, {2, 3}, {2, 5}, {0, 7}, {0, 8}, {0, 8},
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
const int fontGap = 1;
const int spaceWidth = 6;

int getVariableWidth(std::string str) {
    str = cn_translate(str);
    int widthCount = 0;
    for (int i = 0; i < (int)str.size();) {
        Utf8Char u = decodeUtf8(str, i);
        if (isCjk(u.codepoint)) {
            widthCount += CN_FONT_SIZE + fontGap;  // 汉字 16px + 间距
        } else if (u.codepoint < 128) {
            int c = u.codepoint - 32;
            widthCount += c ? (fontWidths[c][1] + fontGap) : spaceWidth;
        }
        i += u.byteLen;
    }
    return widthCount;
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
                const int hi = bits[py * 2], lo = bits[py * 2 + 1];
                for (int px = 0; px < CN_FONT_SIZE; px++) {
                    const bool on = (px < 8) ? ((hi >> (7 - px)) & 1)
                                             : ((lo >> (15 - px)) & 1);
                    if (!on) continue;
                    const int cx = gx + px, cy = gy + py;
                    const int toy = allocatePosition + (cy >> 3) * tileW;
                    setTilesetPixel(2, toy + (cx >> 3), cx & 0x7, cy & 0x7, CN_INK);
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
                const int hi = bits[py * 2], lo = bits[py * 2 + 1];
                for (int px = 0; px < CN_FONT_SIZE; px++) {
                    const bool on = (px < 8) ? ((hi >> (7 - px)) & 1)
                                             : ((lo >> (15 - px)) & 1);
                    if (!on) continue;
                    const int cx = cursor + px;
                    setSpritePixel(tile, cx >> 3, py >> 3, tileW, cx & 0x7,
                                   py & 0x7, CN_INK);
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
                const int hi = bits[j * 2], lo = bits[j * 2 + 1];
                for (int k = 0; k < CN_FONT_SIZE; k++) {
                    const bool on = (k < 8) ? ((hi >> (7 - k)) & 1)
                                            : ((lo >> (15 - k)) & 1);
                    if (!on) continue;
                    const int gx = x + w + k, gy = y + j;
                    const int tileIdx = textArea->tileId + (gy / 8) * rowSize + (gx / 8);
                    setTilesetPixel(2, tileIdx, gx % 8, gy % 8, CN_INK);
                }
            }
            w += CN_FONT_SIZE;
        } else if (u.codepoint < 128) {
            u16 character = font3x5[u.codepoint - 32];
            int drop = character & 1;
            int counter = 0;
            for (int j = 0; j < 5; j++) {
                for (int k = 0; k < 3; k++) {
                    if ((character >> (15 - counter)) & 1) {
                        const int gx = x + w + k, gy = y + j + drop;
                        const int tileIdx = textArea->tileId + (gy / 8) * rowSize + (gx / 8);
                        setTilesetPixel(2, tileIdx, gx % 8, gy % 8, colorIndex);
                    }
                    counter++;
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
                const int hi = bits[j * 2], lo = bits[j * 2 + 1];
                for (int k = 0; k < CN_FONT_SIZE; k++) {
                    const bool on = (k < 8) ? ((hi >> (7 - k)) & 1)
                                            : ((lo >> (15 - k)) & 1);
                    if (!on) continue;
                    const int gx = x + w + k, gy = y + j;
                    setSpritePixel(tileId, gx / 8, gy / 8, tileWidth, gx % 8,
                                   gy % 8, CN_INK);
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
