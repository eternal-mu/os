// ds-os: the `display.panels` reply -> two Panels (see layout_fit.h). Pure; tested in tests/azahar/eternalos_test.cpp.
#pragma once
#include <optional>
#include <string>
#include <string_view>
#include "layout_fit.h"
#include "mini_json.h"

namespace EternalOS {

struct Panels {
    Panel top, bottom;
};

/// {"panels": {"top": {"w_px":..,"h_px":..,"w_mm":..,"h_mm":..}, "bottom": {...}}}; nullopt when either is missing or not positive
/// (the reply holds `"panels": {}` for a device whose sizes are unknown: Matched then behaves as Fit).
inline std::optional<Panels> ParsePanels(std::string_view reply) {
    const size_t t = reply.find("\"top\""), b = reply.find("\"bottom\"");
    if (t == std::string_view::npos || b == std::string_view::npos || b < t)
        return std::nullopt;
    auto one = [](std::string_view s) -> std::optional<Panel> {
        const auto w = Field(s, "w_px"), h = Field(s, "h_px"), wm = Field(s, "w_mm"), hm = Field(s, "h_mm");
        if (!w || !h || !wm || !hm)
            return std::nullopt;
        Panel p{static_cast<uint32_t>(std::atol(w->c_str())), static_cast<uint32_t>(std::atol(h->c_str())), std::atof(wm->c_str()), std::atof(hm->c_str())};
        if (p.w_px == 0 || p.h_px == 0 || !(p.w_mm > 0) || !(p.h_mm > 0))
            return std::nullopt;
        return p;
    };
    const auto pt = one(reply.substr(t, b - t)), pb = one(reply.substr(b));
    if (!pt || !pb)
        return std::nullopt;
    return Panels{*pt, *pb};
}

} // namespace EternalOS
