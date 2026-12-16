// ds-os quick overlay: the look, per emulator mode. Colours, radii, spacing, fonts and the layout of each screen live here and nowhere
// else, so a DS or DSi mode gets its own native style (a new Style) without touching the overlay logic or drawing code.
// This file is the 3DS style: the theme (approved mockup, mockups/overlay/), drawn from our own art. Lengths are in design pixels:
// the top screen is 400x240 and the bottom 320x240 (the 3DS screens); the view scales them to the real window.
#pragma once
#include <cstdint>

namespace EternalOS {

struct Rgba {
    uint8_t r, g, b, a;
};
constexpr Rgba Rgb(uint32_t v, uint8_t a = 255) {
    return {static_cast<uint8_t>(v >> 16), static_cast<uint8_t>(v >> 8), static_cast<uint8_t>(v), a};
}

struct Palette {
    Rgba shade;                          ///< over the paused picture
    Rgba bg, surface, surface2, surface3; ///< sheet, row, option, pressed
    Rgba line, ink, inkSoft, inkDim;
    Rgba icon, accentInk, violet, onViolet;
    Rgba focus, glow, tab, tabInk, hintBg, hintInk;
};

struct Style {
    const char* name;
    const Palette& (*palette)(bool dark);
    const char* fontTitle;  ///< family list, first installed wins
    const char* fontBody;
    int topW, topH, botW, botH; ///< design size of each screen
    // top screen: the paused card (title + explanation) and the hint pill
    int cardL, cardR, cardT, cardB, cardRadius;
    int titleSize, bodySize, hintSize, hintH, hintBottom;
    // bottom screen: the sheet, page dots, rows, tabs
    int sheetInset, sheetRadius, dotSize, dotsY;
    int rowX, rowW, rowsY;
    int primaryH, primaryRadius, primaryGap;
    int pillH, pillRadius, pillGap;
    int sliderH, sliderGap, barW, barH;
    int rowFont, primaryFont, valueFont, tabFont, tabH;
    int focusRing;  ///< focus outline thickness
    int pressScale; ///< percent
    bool sounds;    ///< the 3DS applets are quiet in this overlay: no cues (Kyle 12-15: "sounds off")
};

inline const Palette& upstreamPalette(bool dark) {
    static const Palette d{Rgb(0x0C0C12, 158), Rgb(0x0C0C12), Rgb(0x1A1B23), Rgb(0x23242F), Rgb(0x2C2D3A),
                           Rgb(0xF4F4F8, 23), Rgb(0xF4F4F8), Rgb(0xA3A3B5), Rgb(0x5D5E70),
                           Rgb(0xB9A4F5), Rgb(0xB9A4F5), Rgb(0x8B5CF6), Rgb(0xFFFFFF),
                           Rgb(0x8B5CF6), Rgb(0x8B5CF6, 115), Rgb(0x1A1B23), Rgb(0xF4F4F8), Rgb(0x0C0C12, 204), Rgb(0xF4F4F8)};
    static const Palette l{Rgb(0xF4F4F8, 140), Rgb(0xF4F4F8), Rgb(0xFFFFFF), Rgb(0xEDEBF5), Rgb(0xE2DFEE),
                           Rgb(0x0C0C12, 26), Rgb(0x0C0C12), Rgb(0x55566A), Rgb(0xA3A3B5),
                           Rgb(0x6D44E8), Rgb(0x6D44E8), Rgb(0x8B5CF6), Rgb(0xFFFFFF),
                           Rgb(0x8B5CF6), Rgb(0x8B5CF6, 77), Rgb(0x1A1B23), Rgb(0xF4F4F8), Rgb(0x0C0C12, 204), Rgb(0xF4F4F8)};
    return dark ? d : l;
}

/// The 3DS system-applet style: rounded panels, top screen for status, bottom screen for touch controls.
inline const Style& Style3ds() {
    static const Style s{"3ds", &upstreamPalette, "Outfit, Inter, DejaVu Sans", "Inter, DejaVu Sans",
                         400, 240, 320, 240,
                         36, 36, 26, 36, 16,
                         20, 15, 12, 20, 14,
                         6, 14, 18, 8,
                         18, 272, 30,
                         42, 14, 10,
                         30, 11, 8,
                         28, 8, 7, 14,
                         14, 19, 13, 14, 28,
                         2, 97, false};
    return s;
}

} // namespace EternalOS
