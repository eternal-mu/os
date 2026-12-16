// ds-os: per-screen display modes. Pure geometry (no Azahar types), unit-tested on the host: tests/azahar/layout_fit_test.cpp.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string_view>

namespace EternalOS {

enum class ScreenMode : int { Original = 0, Fill = 1, Integer = 2 };

inline ScreenMode ParseMode(std::string_view s) {
    return s == "fill" ? ScreenMode::Fill : s == "integer" ? ScreenMode::Integer : ScreenMode::Original;
}

struct Rect {
    uint32_t left, top, right, bottom;
    uint32_t W() const { return right - left; }
    uint32_t H() const { return bottom - top; }
    bool operator==(const Rect& o) const { return left == o.left && top == o.top && right == o.right && bottom == o.bottom; }
};

/// Where a screen of native size nw x nh goes inside `slot`, given the stock layout's own rectangle `stock`.
///  Original: the stock rectangle (the 3DS aspect, letterboxed by Azahar's own layout).
///  Fill:     the whole slot (stretched; the aspect is given up).
///  Integer:  the largest whole-number multiple of the native size that fits, centred (aspect fit when the slot is smaller than 1x).
inline Rect Fit(const Rect& slot, uint32_t nw, uint32_t nh, ScreenMode mode, const Rect& stock) {
    switch (mode) {
    case ScreenMode::Fill:
        return slot;
    case ScreenMode::Integer: {
        const double s = std::min(static_cast<double>(slot.W()) / nw, static_cast<double>(slot.H()) / nh);
        const double k = s >= 1.0 ? std::floor(s) : s;
        const uint32_t w = static_cast<uint32_t>(std::lround(nw * k)), h = static_cast<uint32_t>(std::lround(nh * k));
        const uint32_t l = slot.left + (slot.W() - w) / 2, t = slot.top + (slot.H() - h) / 2;
        return {l, t, l + w, t + h};
    }
    default:
        return stock;
    }
}

/// The stacked layout (3DS top above bottom): the slot a screen belongs to is the half of the window its stock rectangle sits in.
inline Rect StackedSlot(uint32_t win_w, uint32_t win_h, const Rect& stock) {
    const bool upper = (stock.top + stock.bottom) / 2 < win_h / 2;
    return upper ? Rect{0, 0, win_w, win_h / 2} : Rect{0, win_h / 2, win_w, win_h};
}

} // namespace EternalOS
