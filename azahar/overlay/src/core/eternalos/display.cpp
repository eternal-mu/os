// ds-os: live display settings (see display.h). Reads `settings.all` from sysbridge on a background thread; the emulation thread applies it.
#include "core/eternalos/display.h"

#include <chrono>
#include <mutex>
#include <string>
#include <thread>
#include "common/logging/log.h"
#include "common/settings.h"
#include "core/3ds.h"
#include "core/core.h"
#include "core/eternalos/autores.h"
#include "core/eternalos/mini_json.h"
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

void AdjustLayout(Layout::FramebufferLayout& l, bool is_secondary) {
    (void)is_secondary;
    const auto& st = Display();
    if (!st.active || l.width == 0 || l.height == 0 || !l.is_rotated)
        return; // not ours yet, or upright (rotated layouts are left alone)
    const auto layout_option = Settings::values.layout_option.GetValue();
    const auto mode_top = static_cast<ScreenMode>(st.top.load());
    const auto mode_bottom = static_cast<ScreenMode>(st.bottom.load());
    auto to = [](const Common::Rectangle<u32>& r) { return Rect{r.left, r.top, r.right, r.bottom}; };
    auto from = [](const Rect& r) { return Common::Rectangle<u32>{r.left, r.top, r.right, r.bottom}; };
    const Rect whole{0, 0, l.width, l.height};
    if (layout_option == Settings::LayoutOption::SeparateWindows) {
        // one screen per window: the slot is the whole window
        if (l.top_screen_enabled)
            l.top_screen = from(Fit(whole, Core::kScreenTopWidth, Core::kScreenTopHeight, mode_top, to(l.top_screen)));
        if (l.bottom_screen_enabled)
            l.bottom_screen = from(Fit(whole, Core::kScreenBottomWidth, Core::kScreenBottomHeight, mode_bottom, to(l.bottom_screen)));
    } else if (layout_option == Settings::LayoutOption::Default && l.top_screen_enabled && l.bottom_screen_enabled) {
        const Rect t = to(l.top_screen), b = to(l.bottom_screen);
        l.top_screen = from(Fit(StackedSlot(l.width, l.height, t), Core::kScreenTopWidth, Core::kScreenTopHeight, mode_top, t));
        l.bottom_screen = from(Fit(StackedSlot(l.width, l.height, b), Core::kScreenBottomWidth, Core::kScreenBottomHeight, mode_bottom, b));
    }
}

namespace {
struct Snapshot {
    bool valid = false;
    std::string top = "original", bottom = "original", res = "auto";
    bool swap = false;
};
std::mutex g_mutex;
Snapshot g_snap;
std::atomic<bool> g_started{false};

void PollLoop() {
    for (;;) {
        const std::string r = SbRoundTrip("{\"id\":1,\"cmd\":\"settings.all\"}", 400);
        if (Field(r, "ok") == "true") {
            Snapshot s;
            s.valid = true;
            s.top = Field(r, "screen.top.mode").value_or("original");
            s.bottom = Field(r, "screen.bottom.mode").value_or("original");
            s.res = Field(r, "gfx.resolution").value_or("auto");
            s.swap = Field(r, "screen.swap") == "true";
            std::scoped_lock lock{g_mutex};
            g_snap = s;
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
    if (st.top != top || st.bottom != bottom) {
        st.top = top;
        st.bottom = bottom;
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
