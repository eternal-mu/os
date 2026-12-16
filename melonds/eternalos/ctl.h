// ds-os melonDS patch: the local control line (Unix socket $ETERNALOS_CTL or /run/eternalos/melonds.sock): one text line in, one JSON line out.
// For the sleep hook, the key daemon and the VM tests; sysbridge stays the only thing the settings app talks to. Pure parser, host-tested.
//   lid open|closed          power hold|release|tap|off      overlay toggle|open|close     pause | resume
//   state save N | state load N (N = 0..9)                   ff on|off                     screenshot     status
//   ra hardcore on|off (RetroAchievements hardcore, mid-game on = reset)    ra fake (test hooks only: a fake unlock toast)
//   hang SECONDS | guestbright STEP (only with ETERNALOS_TEST_HOOKS=1: block the emulation loop for the liveness test; write the DSi's own brightness
//   register, as the guest would, for the one-value test)
#pragma once
#include <cstdlib>
#include <sstream>
#include <string>

namespace EternalOS {

struct CtlCmd {
    enum class T { Bad, Lid, Power, Overlay, Pause, Resume, StateSave, StateLoad, Ff, Screenshot, Status, Hang, GuestBright, RaHardcore, RaFake } t = T::Bad;
    std::string arg;
    int n = 0;
};

inline CtlCmd ParseCtl(const std::string& line) {
    std::istringstream in(line);
    std::string verb, a, b;
    in >> verb >> a >> b;
    CtlCmd c;
    auto set = [&](CtlCmd::T t, const char* const* ok, std::string v) {
        for (; *ok; ++ok)
            if (v == *ok) { c.t = t, c.arg = v; return; }
    };
    static const char* const lid[] = {"open", "closed", nullptr}, *const pw[] = {"hold", "release", "tap", "off", nullptr},
                             *const ov[] = {"toggle", "open", "close", nullptr}, *const ff[] = {"on", "off", nullptr}, *const none[] = {"", nullptr};
    if (verb == "lid") set(CtlCmd::T::Lid, lid, a);
    else if (verb == "power") set(CtlCmd::T::Power, pw, a);
    else if (verb == "overlay") set(CtlCmd::T::Overlay, ov, a);
    else if (verb == "ff") set(CtlCmd::T::Ff, ff, a);
    else if (verb == "ra" && a == "fake") c.t = CtlCmd::T::RaFake;
    else if (verb == "ra" && a == "hardcore") set(CtlCmd::T::RaHardcore, ff, b);
    else if (verb == "pause") set(CtlCmd::T::Pause, none, a);
    else if (verb == "resume") set(CtlCmd::T::Resume, none, a);
    else if (verb == "screenshot") set(CtlCmd::T::Screenshot, none, a);
    else if (verb == "status") set(CtlCmd::T::Status, none, a);
    else if (verb == "state" && (a == "save" || a == "load") && b.size() == 1 && b[0] >= '0' && b[0] <= '9') {
        c.t = a == "save" ? CtlCmd::T::StateSave : CtlCmd::T::StateLoad, c.n = b[0] - '0';
    } else if (verb == "guestbright" && a.size() == 1 && a[0] >= '0' && a[0] <= '4') {
        c.t = CtlCmd::T::GuestBright, c.n = a[0] - '0';
    } else if (verb == "hang" && !a.empty() && a.find_first_not_of("0123456789") == std::string::npos && a.size() <= 3) {
        c.t = CtlCmd::T::Hang, c.n = std::atoi(a.c_str());
    }
    return c;
}

} // namespace EternalOS
