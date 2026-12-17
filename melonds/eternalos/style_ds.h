// ds-os quick overlay: the DS and DSi styles. Same EternalOS palette and the same layout rules as Style3ds (overlay_style.h), scaled to the
// 256x192 screens; the DS is more squared (small radii, stylus-sized rows), the DSi rounder (like its menu). Built from Style3ds so a
// change to the palette or the layout logic reaches all three systems.
#pragma once
#include "core/eternalos/overlay_style.h"

namespace EternalOS {

inline const Style& StyleDs(bool dsi) {
    auto scaled = [](bool dsi) {
        Style s = Style3ds();
        const auto k = [](int v) { return (v * 4 + 2) / 5; }; // x0.8: the bottom screens are 320x240 -> 256x192
        s.name = dsi ? "dsi" : "ds";
        s.topW = 256, s.topH = 192, s.botW = 256, s.botH = 192;
        s.cardL = s.cardR = 16; // the 3DS top screen is 400 wide, the DS one 256: the margins scale with the width (x0.64)
        s.cardT = k(s.cardT), s.cardB = k(s.cardB), s.cardRadius = dsi ? k(s.cardRadius) : k(s.cardRadius) / 2;
        s.titleSize = k(s.titleSize), s.bodySize = s.bodySize * 2 / 3, s.hintSize = s.hintSize * 3 / 4, // the card is 0.64x as wide: its text shrinks more than the rest
         s.hintH = k(s.hintH), s.hintBottom = k(s.hintBottom);
        s.sheetInset = k(s.sheetInset), s.sheetRadius = dsi ? k(s.sheetRadius) : k(s.sheetRadius) / 2, s.dotSize = k(s.dotSize), s.dotsY = k(s.dotsY);
        s.rowX = k(s.rowX), s.rowW = 256 - 2 * s.rowX, s.rowsY = k(s.rowsY);
        s.primaryH = k(s.primaryH), s.primaryRadius = dsi ? k(s.primaryRadius) : k(s.primaryRadius) / 2, s.primaryGap = k(s.primaryGap);
        s.pillH = k(s.pillH), s.pillRadius = dsi ? k(s.pillRadius) : k(s.pillRadius) / 2, s.pillGap = k(s.pillGap);
        s.sliderH = k(s.sliderH), s.sliderGap = k(s.sliderGap), s.barW = k(s.barW), s.barH = k(s.barH);
        s.rowFont = k(s.rowFont), s.primaryFont = k(s.primaryFont), s.valueFont = k(s.valueFont), s.tabFont = k(s.tabFont), s.tabH = k(s.tabH);
        return s;
    };
    static const Style ds = scaled(false), dsi_s = scaled(true);
    return dsi ? dsi_s : ds;
}

} // namespace EternalOS
