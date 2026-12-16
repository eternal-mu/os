// ds-os: live display settings (see display.h). Reads `settings.all` from sysbridge on a background thread; the emulation thread applies it.
#include "core/eternalos/display.h"

#include <chrono>
#include <mutex>
#include <optional>
#include <string>
#include <thread>
#include "common/logging/log.h"
#include "common/settings.h"
#include "core/3ds.h"
#include "core/core.h"
#include "core/eternalos/autores.h"
#include "core/eternalos/mini_json.h"
#include "core/eternalos/panels_json.h"
#include "core/eternalos/sb_client.h"
#include "core/frontend/framebuffer_layout.h"
#include "core/perf_stats.h"
#include "video_core/gpu.h"
#include "video_core/renderer_base.h"

namespace EternalOS {

DisplayState& Display() {
    static DisplayState s;
    return s;
}

namespace {
std::mutex g_mutex;
std::optional<Panels> g_panels; ///< both panels' sizes (display.panels), empty until sysbridge says them: Matched is Fit then
std::optional<Panels> GetPanels() {
    std::scoped_lock lock{g_mutex};
    return g_panels;
}
/// A screen not in Matched (or Matched without sizes) is laid out like Fit.
ScreenMode FitOr(ScreenMode m) { return m == ScreenMode::Matched ? ScreenMode::Fit : m; }
} // namespace

void AdjustLayout(Layout::FramebufferLayout& l, bool is_secondary) {
    const auto& st = Display();
    if (!st.active || l.width == 0 || l.height == 0 || !l.is_rotated)
        return; // not ours yet, or upright (rotated layouts are left alone)
    const auto layout_option = Settings::values.layout_option.GetValue();
    const auto mode_top = static_cast<ScreenMode>(st.top.load());
    const auto mode_bottom = static_cast<ScreenMode>(st.bottom.load());
    auto to = [](const Common::Rectangle<u32>& r) { return Rect{r.left, r.top, r.right, r.bottom}; };
    auto from = [](const Rect& r) { return Common::Rectangle<u32>{r.left, r.top, r.right, r.bottom}; };
    const Rect whole{0, 0, l.width, l.height};
    const bool integer = st.integer.load();
    const auto panels = GetPanels();
    const bool matched = mode_top == ScreenMode::Matched && mode_bottom == ScreenMode::Matched;
    const u32 tw = Core::kScreenTopWidth, th = Core::kScreenTopHeight, bw = Core::kScreenBottomWidth, bh = Core::kScreenBottomHeight;
    if (layout_option == Settings::LayoutOption::SeparateWindows) {
        // one screen per window: the slot is the whole window
        if (matched && panels) {
            // both panels at one physical scale: the primary window is the top panel, the secondary the bottom one (sway rules, tools/screens_conf.py)
            const bool swap = Settings::values.swap_screen.GetValue();
            const u32 pw = swap ? bw : tw, ph = swap ? bh : th, sw = swap ? tw : bw, sh = swap ? th : bh;
            const double s = MatchedScaleMm(panels->top, pw, ph, panels->bottom, sw, sh, integer);
            Panel here = is_secondary ? panels->bottom : panels->top;
            here.w_px = l.width; // the window may differ from the panel's native mode; the physical size is the panel's
            here.h_px = l.height;
            if (l.top_screen_enabled)
                l.top_screen = from(PlaceMatched(whole, here, tw, th, s));
            if (l.bottom_screen_enabled)
                l.bottom_screen = from(PlaceMatched(whole, here, bw, bh, s));
            return;
        }
        if (l.top_screen_enabled)
            l.top_screen = from(Fit(whole, tw, th, FitOr(mode_top), integer, to(l.top_screen)));
        if (l.bottom_screen_enabled)
            l.bottom_screen = from(Fit(whole, bw, bh, FitOr(mode_bottom), integer, to(l.bottom_screen)));
    } else if (layout_option == Settings::LayoutOption::Default && l.top_screen_enabled && l.bottom_screen_enabled) {
        const Rect t = to(l.top_screen), b = to(l.bottom_screen);
        if (matched) { // one panel: the same scale for both screens, sized so the pair fits
            const Pair p = MatchedStacked(whole, tw, th, bw, bh, integer);
            l.top_screen = from(p.top);
            l.bottom_screen = from(p.bottom);
            return;
        }
        l.top_screen = from(Fit(StackedSlot(l.width, l.height, t), tw, th, FitOr(mode_top), integer, t));
        l.bottom_screen = from(Fit(StackedSlot(l.width, l.height, b), bw, bh, FitOr(mode_bottom), integer, b));
    }
}

namespace {
struct Snapshot {
    bool valid = false;
    std::string top = "fit", bottom = "fit", res = "auto";
    bool swap = false, integer = false;
};
Snapshot g_snap;
std::atomic<bool> g_started{false};

void PollLoop() {
    bool have_panels = false;
    for (;;) {
        const std::string r = SbRoundTrip("{\"id\":1,\"cmd\":\"settings.all\"}", 400);
        if (Field(r, "ok") == "true") {
            Snapshot s;
            s.valid = true;
            s.top = Field(r, "screen.top.mode").value_or("fit");
            s.bottom = Field(r, "screen.bottom.mode").value_or("fit");
            s.res = Field(r, "gfx.resolution").value_or("auto");
            s.swap = Field(r, "screen.swap") == "true";
            s.integer = Field(r, "screen.integer") == "true";
            std::scoped_lock lock{g_mutex};
            g_snap = s;
        }
        if (!have_panels) { // asked until answered (sysbridge may start after us); an empty answer is final: this device's sizes are unknown
            const std::string pr = SbRoundTrip("{\"id\":2,\"cmd\":\"display.panels\"}", 400);
            if (Field(pr, "ok") == "true") {
                have_panels = true;
                std::scoped_lock lock{g_mutex};
                g_panels = ParsePanels(pr);
            }
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(500));
    }
}
} // namespace

void StartPolling() {
    if (g_started.exchange(true))
        return;
    std::thread(PollLoop).detach();
}

void Tick(Core::System& system) {
    Snapshot s;
    {
        std::scoped_lock lock{g_mutex};
        s = g_snap;
    }
    if (!s.valid)
        return;
    auto& st = Display();
    bool relayout = !st.active;
    st.active = true;
    const int top = static_cast<int>(ParseMode(s.top)), bottom = static_cast<int>(ParseMode(s.bottom));
    if (st.top != top || st.bottom != bottom || st.integer != s.integer) {
        st.top = top;
        st.bottom = bottom;
        st.integer = s.integer;
        relayout = true;
    }
    static bool had_panels = false;
    if (GetPanels().has_value() != had_panels) { // sysbridge answered display.panels: Matched can take effect now
        had_panels = !had_panels;
        relayout = true;
    }
    if (Settings::values.swap_screen.GetValue() != s.swap) {
        Settings::values.swap_screen.SetValue(s.swap);
        relayout = true;
    }

    // internal resolution: fixed 1x-4x, or Auto from live frame times
    static AutoRes auto_res;
    static bool auto_on = false;
    static auto t0 = std::chrono::steady_clock::now();
    u32 want = Settings::values.resolution_factor.GetValue();
    if (s.res == "auto") {
        if (!auto_on) {
            auto_res.Reset(static_cast<int>(want == 0 || want > 4 ? 2 : want));
            auto_on = true;
        }
        if (system.perf_stats) {
            const double budget = 1.0 / 59.83; // the 3DS refresh
            const double busy = std::chrono::duration<double>(system.perf_stats->GetLastSystemFrameTime()).count();
            const double now = std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
            want = static_cast<u32>(auto_res.Update(busy / budget, now));
        } else {
            want = static_cast<u32>(auto_res.Level());
        }
    } else {
        auto_on = false;
        want = s.res == "2x" ? 2 : s.res == "3x" ? 3 : s.res == "4x" ? 4 : 1;
    }
    if (Settings::values.resolution_factor.GetValue() != want) {
        LOG_INFO(Service, "EternalOS: internal resolution {}x ({})", want, s.res);
        Settings::values.resolution_factor.SetValue(want);
    }
    if (relayout && system.IsPoweredOn()) {
        system.GPU().Renderer().UpdateCurrentFramebufferLayout();
    }
}

} // namespace EternalOS
