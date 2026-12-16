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
    enum class T { Bad, Lid, Power, Overlay, Pause, Resume, StateSave, StateLoad, Ff, Screenshot, Status, Hang, GuestBright, RaHardcore, RaFake, LanHost, LanJoin, LanLeave, LanStatus } t = T::Bad;
    std::string arg, arg2; ///< lan host: arg = name; lan join: arg = address, arg2 = name
    int n = 0;
};

// `lan status` answer: mode off|host|client, players (this device included), max. Names stay inside the emulator.
inline std::string LanStatusJson(const std::string& mode, int players, int max) {
    const char* m = mode == "host" ? "host" : mode == "client" ? "client" : "off";
    return std::string(R"({"mode":")") + m + R"(","players":)" + std::to_string(players) + R"(,"max":)" + std::to_string(max) + "}";
}

// `lan host NAME N` (N = 2..16 players) | `lan join IPV4 NAME` | `lan leave` | `lan status`. NAME = 1..31 of [A-Za-z0-9_-]; nothing else reaches the emulator.
inline bool LanName(const std::string& n) {
    if (n.empty() || n.size() > 31) return false;
    for (char ch : n)
        if (!((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9') || ch == '_' || ch == '-')) return false;
    return true;
}
inline bool LanIPv4(const std::string& s) {
    int parts = 0, val = 0, digits = 0;
    bool lead0 = false;
    for (size_t i = 0; i <= s.size(); ++i) {
        const char ch = i < s.size() ? s[i] : '.';
        if (ch >= '0' && ch <= '9') {
            if (digits == 0) lead0 = ch == '0';
            if (++digits > 3 || (digits > 1 && lead0)) return false; // no leading zeros: getaddrinfo reads 010 as octal
            val = val * 10 + (ch - '0');
        } else if (ch == '.' && digits > 0 && val <= 255) {
            ++parts, val = 0, digits = 0;
        } else {
            return false;
        }
    }
    return parts == 4;
}
inline void ParseLan(CtlCmd& c, const std::string& a, const std::string& b, const std::string& c3, const std::string& d4) {
    if (!d4.empty()) return;
    if (a == "leave" && b.empty()) c.t = CtlCmd::T::LanLeave;
    else if (a == "status" && b.empty()) c.t = CtlCmd::T::LanStatus;
    else if (a == "host" && LanName(b) && !c3.empty() && c3.size() <= 2 && c3.find_first_not_of("0123456789") == std::string::npos) {
        const int n = std::atoi(c3.c_str());
        if (n >= 2 && n <= 16) c.t = CtlCmd::T::LanHost, c.arg = b, c.n = n;
    } else if (a == "join" && LanIPv4(b) && LanName(c3)) c.t = CtlCmd::T::LanJoin, c.arg = b, c.arg2 = c3;
}

inline CtlCmd ParseCtl(const std::string& line) {
    std::istringstream in(line);
    std::string verb, a, b, c3, d4;
    in >> verb >> a >> b >> c3 >> d4;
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
    else if (verb == "lan") ParseLan(c, a, b, c3, d4);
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
