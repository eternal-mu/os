// ds-os: local play (docs/local-play.md): what sysbridge may ask of Azahar's rooms, validated before anything touches the network. Pure, host-tested
// (tests/azahar/localplay_room_test.cpp). The glue that calls Network::Room / RoomMember is core/hle/service/ac/localplay_room.cpp.
#pragma once
#include <string>

namespace EternalOS::LocalPlay {

struct RoomCmd {
    enum class Op { None, Host, Join, Leave } op = Op::None;
    std::string nick, addr, password;
    int port = 0, max = 0;
};

/// A room nickname: Azahar's server wants 4..20 of [A-Za-z0-9._-] and one per member. Anything else is replaced, short ones padded with `_`, and `salt`
/// (two characters of the console hash) is appended for a joiner so two devices called the same never collide. Empty `salt` = the host's.
inline std::string RoomNick(const std::string& raw, const std::string& salt) {
    auto ok = [](char c) { return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-'; };
    std::string n;
    for (char c : raw) n += c == ' ' ? '_' : c;
    bool good = !n.empty();
    for (char c : n) good = good && ok(c);
    if (!good) n = "EternalOS";
    std::string sl;
    for (char c : salt) sl += ok(c) ? c : '\0';
    if (sl.find('\0') != std::string::npos || sl.size() > 4) sl.clear(); // a bad salt is dropped, not passed on
    if (!sl.empty()) sl = "_" + sl;
    if (n.size() > 20 - sl.size()) n.resize(20 - sl.size());
    if (n.size() + sl.size() < 4) n.append(4 - n.size() - sl.size(), '_');
    return n + sl;
}

inline bool ValidAddr(const std::string& s) {
    int parts = 0, val = 0, digits = 0;
    bool lead0 = false;
    for (size_t i = 0; i <= s.size(); ++i) {
        const char c = i < s.size() ? s[i] : '.';
        if (c >= '0' && c <= '9') {
            if (digits == 0) lead0 = c == '0';
            if (++digits > 3 || (digits > 1 && lead0)) return false; // getaddrinfo reads 010 as octal
            val = val * 10 + (c - '0');
        } else if (c == '.' && digits > 0 && val <= 255) {
            ++parts, val = 0, digits = 0;
        } else {
            return false;
        }
    }
    return parts == 4;
}

/// The `want` of an app.poll answer -> a checked command. Op::None for anything out of range or unknown (the caller acks `bad_request`).
inline RoomCmd MakeRoomCmd(const std::string& op, const std::string& addr, int port, const std::string& nick, int max, const std::string& password,
                           const std::string& salt) {
    RoomCmd c;
    auto port_ok = port >= 1 && port <= 65535;
    if (op == "room_leave") {
        c.op = RoomCmd::Op::Leave;
    } else if (op == "room_host" && port_ok && max >= 2 && max <= 16) {
        bool pw = password.size() <= 32;
        for (char ch : password) pw = pw && ((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9'));
        if (!pw) return c;
        c.op = RoomCmd::Op::Host, c.port = port, c.max = max, c.password = password, c.nick = RoomNick(nick, "");
    } else if (op == "room_join" && port_ok && ValidAddr(addr)) {
        c.op = RoomCmd::Op::Join, c.port = port, c.addr = addr, c.password = password.size() <= 32 ? password : std::string(), c.nick = RoomNick(nick, salt);
    }
    return c;
}

/// The `room` object every poll carries: mode none|host|member, members in the room (this device included).
inline std::string RoomStateJson(const std::string& mode, int members) {
    const char* m = mode == "host" ? "host" : mode == "member" ? "member" : "none";
    return std::string(R"({"mode":")") + m + R"(","members":)" + std::to_string(members) + "}";
}

} // namespace EternalOS::LocalPlay
