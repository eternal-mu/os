// ds-os: per-screen display modes. Pure geometry (no Azahar types), unit-tested on the host: tests/azahar/eternalos_test.cpp.
// The Matched maths mirrors sysbridge/screenfit.py (melonDS side); the numbers in both tests must agree.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <string_view>

namespace EternalOS {

enum class ScreenMode : int { Fit = 0, Fill = 1, Matched = 2 };

/// "original" is the old name of Fit (a settings file not yet migrated); anything unknown is Fit.
inline ScreenMode ParseMode(std::string_view s) {
    return s == "fill" ? ScreenMode::Fill : s == "matched" ? ScreenMode::Matched : ScreenMode::Fit;
}

struct Rect {
    uint32_t left, top, right, bottom;
    uint32_t W() const { return right - left; }
    uint32_t H() const { return bottom - top; }
    bool operator==(const Rect& o) const { return left == o.left && top == o.top && right == o.right && bottom == o.bottom; }
};

/// Where a screen of native size nw x nh goes inside `slot`, given the stock layout's own rectangle `stock`.
///  Fit:      the stock rectangle (the 3DS aspect, letterboxed by Azahar's own layout); with `integer`, the largest whole-number
///            multiple of the native size that fits, centred (aspect fit when the slot is smaller than 1x).
///  Fill:     the whole slot (stretched; the aspect is given up; Integer scale does not apply).
/// Matched is placed by MatchedScaleMm + PlaceMatched (or MatchedStacked), not here.
inline Rect Fit(const Rect& slot, uint32_t nw, uint32_t nh, ScreenMode mode, bool integer, const Rect& stock) {
    if (mode == ScreenMode::Fill)
        return slot;
    if (!integer)
        return stock;
    const double s = std::min(static_cast<double>(slot.W()) / nw, static_cast<double>(slot.H()) / nh);
    const double k = s >= 1.0 ? std::floor(s + 1e-9) : s;
    const uint32_t w = static_cast<uint32_t>(std::lround(nw * k)), h = static_cast<uint32_t>(std::lround(nh * k));
    const uint32_t l = slot.left + (slot.W() - w) / 2, t = slot.top + (slot.H() - h) / 2;
    return {l, t, l + w, t + h};
}

/// The stacked layout (3DS top above bottom): the slot a screen belongs to is the half of the window its stock rectangle sits in.
inline Rect StackedSlot(uint32_t win_w, uint32_t win_h, const Rect& stock) {
    const bool upper = (stock.top + stock.bottom) / 2 < win_h / 2;
    return upper ? Rect{0, 0, win_w, win_h / 2} : Rect{0, win_h / 2, win_w, win_h};
}

/// A panel: its pixels and its physical size as installed.
struct Panel {
    uint32_t w_px, h_px;
    double w_mm, h_mm;
};

struct Pair {
    Rect top, bottom;
};

namespace detail {
/// Largest mm per emulated pixel a screen fits its panel at, and the mm per panel pixel along the limiting axis.
inline void Limit(const Panel& p, uint32_t nw, uint32_t nh, double& s, double& d) {
    const double sw = p.w_mm / nw, sh = p.h_mm / nh;
    if (sw <= sh) { s = sw; d = p.w_mm / p.w_px; } else { s = sh; d = p.h_mm / p.h_px; }
}
} // namespace detail

/// Matched on two panels: ONE physical scale (mm per emulated pixel), the largest that fits both. With `integer`, the limiting screen gets a
/// whole number of its panel's pixels per emulated pixel (when that is at least 1) and the other matches its physical size.
inline double MatchedScaleMm(const Panel& a, uint32_t aw, uint32_t ah, const Panel& b, uint32_t bw, uint32_t bh, bool integer) {
    double sa, da, sb, db;
    detail::Limit(a, aw, ah, sa, da);
    detail::Limit(b, bw, bh, sb, db);
    const double s = std::min(sa, sb), d = sa <= sb ? da : db;
    if (integer) {
        const double k = std::floor(s / d + 1e-9);
        if (k >= 1.0)
            return k * d;
    }
    return s;
}

/// The picture of an nw x nh screen at `s_mm` per emulated pixel on panel `p`, centred in `slot` (the panel's window).
inline Rect PlaceMatched(const Rect& slot, const Panel& p, uint32_t nw, uint32_t nh, double s_mm) {
    const uint32_t w = std::min<uint32_t>(slot.W(), static_cast<uint32_t>(std::lround(nw * s_mm * p.w_px / p.w_mm)));
    const uint32_t h = std::min<uint32_t>(slot.H(), static_cast<uint32_t>(std::lround(nh * s_mm * p.h_px / p.h_mm)));
    const uint32_t l = slot.left + (slot.W() - w) / 2, t = slot.top + (slot.H() - h) / 2;
    return {l, t, l + w, t + h};
}

/// Matched on one panel (both screens in one window, stacked): one pixel scale for both, the largest that fits the pair (a whole number
/// with `integer` when at least 1), the pair centred as a block, each screen centred over the other.
inline Pair MatchedStacked(const Rect& slot, uint32_t tw, uint32_t th, uint32_t bw, uint32_t bh, bool integer) {
    double k = std::min(static_cast<double>(slot.W()) / std::max(tw, bw), static_cast<double>(slot.H()) / (th + bh));
    if (integer && k >= 1.0)
        k = std::floor(k + 1e-9);
    auto px = [&](uint32_t n) { return static_cast<uint32_t>(std::lround(n * k)); };
    const uint32_t tpw = px(tw), tph = px(th), bpw = px(bw), bph = px(bh);
    const uint32_t y0 = slot.top + (slot.H() - (tph + bph)) / 2;
    const uint32_t tl = slot.left + (slot.W() - tpw) / 2, bl = slot.left + (slot.W() - bpw) / 2;
    return {{tl, y0, tl + tpw, y0 + tph}, {bl, y0 + tph, bl + bpw, y0 + tph + bph}};
}

} // namespace EternalOS
