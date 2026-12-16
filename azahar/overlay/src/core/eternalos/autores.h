// ds-os: Auto internal resolution. Pure logic (no Azahar types) so it is unit-tested on the host: tests/azahar/autores_test.cpp.
// Fed once per tick with the host load (host time spent per emulated frame / frame budget; 1.0 = no headroom) it steps the internal
// resolution scale 1x..4x. Down fast (a stutter is worse than a soft picture), up slowly and only with proven headroom; a level that
// failed soon after being entered is not retried for a while (hysteresis, so it never flaps between two levels).
#pragma once
#include <algorithm>
#include <cmath>

namespace EternalOS {

class AutoRes {
public:
    struct Config {
        int min_level = 1;
        int max_level = 4;
        int start_level = 2;
        double tick_s = 0.25;       ///< seconds between Update() calls
        double window_s = 1.0;      ///< loads are averaged over this
        double down_load = 0.90;    ///< window mean above this counts as over budget
        double panic_load = 1.25;   ///< window mean above this steps down at once
        int down_windows = 2;       ///< consecutive over-budget windows before stepping down
        double up_load = 0.72;      ///< predicted load at the next level must be below this
        int up_windows = 10;        ///< consecutive windows with headroom before stepping up
        double recent_s = 30.0;     ///< a down step within this long of entering a level bans that level...
        double ban_s = 120.0;       ///< ...for this long
    };

    AutoRes() : AutoRes(Config{}) {}
    explicit AutoRes(const Config& c) : cfg(c), lvl(std::clamp(c.start_level, c.min_level, c.max_level)) {}

    int Level() const {
        return lvl;
    }

    /// One tick. `load` = host frame time / frame budget at the current level; `now_s` = monotonic seconds. Returns the level to use.
    int Update(double load, double now_s) {
        sum += load;
        ++n;
        if (n * cfg.tick_s + 1e-9 < cfg.window_s) {
            return lvl;
        }
        const double mean = sum / n;
        sum = 0;
        n = 0;
        if (mean > cfg.panic_load || mean > cfg.down_load) {
            ++over;
            under = 0;
            if ((mean > cfg.panic_load || over >= cfg.down_windows) && lvl > cfg.min_level) {
                if (now_s - entered_at < cfg.recent_s && came_up) {
                    banned_level = lvl;
                    banned_until = now_s + cfg.ban_s;
                }
                Step(-1, now_s, false);
            }
            return lvl;
        }
        over = 0;
        if (lvl < cfg.max_level) {
            const double r = static_cast<double>(lvl + 1) / lvl;
            const double predicted = mean * r * r; // GPU cost goes with pixels; the CPU part does not, so this errs high
            const bool banned = banned_level == lvl + 1 && now_s < banned_until;
            if (predicted < cfg.up_load && !banned) {
                if (++under >= cfg.up_windows) {
                    Step(+1, now_s, true);
                }
            } else {
                under = 0;
            }
        }
        return lvl;
    }

    /// Forget measurements (a new game started, or Auto was just switched on).
    void Reset(int level) {
        lvl = std::clamp(level, cfg.min_level, cfg.max_level);
        sum = 0;
        n = over = under = 0;
        came_up = false;
        banned_level = 0;
    }

private:
    void Step(int d, double now_s, bool up) {
        lvl = std::clamp(lvl + d, cfg.min_level, cfg.max_level);
        entered_at = now_s;
        came_up = up;
        over = under = 0;
    }

    Config cfg;
    int lvl;
    double sum = 0;
    int n = 0, over = 0, under = 0;
    double entered_at = -1e9;
    bool came_up = false;
    int banned_level = 0;
    double banned_until = 0;
};

} // namespace EternalOS
