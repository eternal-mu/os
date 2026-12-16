// The handheld's own buttons arrive as a gamepad (evdev), not as keyboard keys: this turns them into the wizard's A / B / X and
// the D-pad. Nintendo-style positions: the right button is A, the bottom one B, the top/left one X. Defaults only; a device whose
// pad differs gets its own map through the system-key daemon's profile later (docs/firstboot.md). Reads, never grabs, the devices.
#pragma once
#include <atomic>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <functional>
#include <linux/input.h>
#include <poll.h>
#include <string>
#include <sys/ioctl.h>
#include <thread>
#include <unistd.h>
#include <vector>

#include "model.h"

class EvdevPad {
public:
    using Fn = std::function<void(Fb::Key)>;
    explicit EvdevPad(Fn f) : fn_(std::move(f)) { t_ = std::thread([this] { run(); }); }
    ~EvdevPad() { stop_ = true; if (t_.joinable()) t_.join(); }
    /// Pure mapping, unit-tested: returns true and sets `out` for an event the wizard uses.
    static bool map(int type, int code, int value, Fb::Key& out) {
        if (type == EV_KEY && value == 1) {
            switch (code) {
            case BTN_EAST: out = Fb::Key::A; return true;
            case BTN_SOUTH: out = Fb::Key::B; return true;
            case BTN_NORTH: case BTN_WEST: out = Fb::Key::X; return true;
            case BTN_DPAD_UP: out = Fb::Key::Up; return true;
            case BTN_DPAD_DOWN: out = Fb::Key::Down; return true;
            case BTN_DPAD_LEFT: out = Fb::Key::Left; return true;
            case BTN_DPAD_RIGHT: out = Fb::Key::Right; return true;
            default: return false;
            }
        }
        if (type == EV_ABS && code == ABS_HAT0X && value != 0) { out = value < 0 ? Fb::Key::Left : Fb::Key::Right; return true; }
        if (type == EV_ABS && code == ABS_HAT0Y && value != 0) { out = value < 0 ? Fb::Key::Up : Fb::Key::Down; return true; }
        return false;
    }

private:
    Fn fn_; std::atomic<bool> stop_{false}; std::thread t_;
    static bool has(int fd, int type, int code) {
        unsigned char bits[(KEY_MAX / 8) + 1]; std::memset(bits, 0, sizeof(bits));
        if (ioctl(fd, EVIOCGBIT(type, sizeof(bits)), bits) < 0) return false;
        return bits[code / 8] & (1 << (code % 8));
    }
    void run() {
        std::vector<int> fds;
        if (DIR* d = opendir("/dev/input")) {
            while (auto* e = readdir(d)) {
                if (std::strncmp(e->d_name, "event", 5)) continue;
                const int fd = open((std::string("/dev/input/") + e->d_name).c_str(), O_RDONLY | O_NONBLOCK | O_CLOEXEC);
                if (fd < 0) continue;
                if (has(fd, EV_KEY, BTN_SOUTH) || has(fd, EV_KEY, BTN_DPAD_UP) || has(fd, EV_ABS, ABS_HAT0X)) fds.push_back(fd); else close(fd);
            }
            closedir(d);
        }
        while (!stop_ && !fds.empty()) {
            std::vector<pollfd> p; for (int fd : fds) p.push_back({fd, POLLIN, 0});
            if (poll(p.data(), p.size(), 200) <= 0) continue;
            for (auto& q : p) if (q.revents & POLLIN) { input_event ev; while (read(q.fd, &ev, sizeof(ev)) == sizeof(ev)) { Fb::Key k; if (map(ev.type, ev.code, ev.value, k)) fn_(k); } }
        }
        for (int fd : fds) close(fd);
    }
};
