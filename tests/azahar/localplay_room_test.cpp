// Host test for azahar/overlay/src/core/eternalos/localplay_room.h (no Azahar needed).
#include <cstdio>
#include "localplay_room.h"
using namespace EternalOS::LocalPlay;
static int runs = 0, fails = 0;
#define CHECK(c) do { ++runs; if (!(c)) { ++fails; std::printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #c); } } while (0)

static bool NickOk(const std::string& n) {
    if (n.size() < 4 || n.size() > 20) return false;
    for (char c : n) if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '.' || c == '_' || c == '-')) return false;
    return true;
}

int main() {
    // nicknames: the server's own rule (4..20 of [A-Za-z0-9._-]), unique per device through the salt
    CHECK(RoomNick("Ann", "") == "Ann_");
    CHECK(RoomNick("Annabelle", "") == "Annabelle");
    CHECK(RoomNick("Ann", "k7") == "Ann_k7");
    CHECK(RoomNick("A", "") == "A___");
    CHECK(RoomNick("Ann Lee", "") == "Ann_Lee");
    CHECK(RoomNick("", "") == "EternalOS" && RoomNick("\x01\x02", "") == "EternalOS" && RoomNick("a;b", "") == "EternalOS");
    CHECK(RoomNick(std::string(40, 'x'), "").size() == 20 && RoomNick(std::string(40, 'x'), "k7").size() == 20 && RoomNick(std::string(40, 'x'), "k7").substr(18) == "k7");
    for (const char* n : {"Ann", "", "x", "Ann Lee", "a;b", "0123456789012345678901234", "é☃"})
        for (const char* s : {"", "k7", "zz"}) CHECK(NickOk(RoomNick(n, s)));
    CHECK(RoomNick("Ann", "k7") != RoomNick("Ann", "m2"));
    CHECK(RoomNick("Ann", "k;") == "Ann_"); // a bad salt is dropped, not passed on

    // addresses: dotted IPv4 only
    CHECK(ValidAddr("10.0.0.7") && ValidAddr("127.0.0.1") && ValidAddr("255.255.255.255"));
    for (const char* a : {"", "evil.example.com", "10.0.0", "10.0.0.256", "010.0.0.1", "10.0.0.7:24872", "10.0.0.7 ", "::1", "1.2.3.4.5", "a.b.c.d", "10..0.7"}) CHECK(!ValidAddr(a));

    // commands
    auto h = MakeRoomCmd("room_host", "", 24872, "Ann", 4, "", "");
    CHECK(h.op == RoomCmd::Op::Host && h.port == 24872 && h.nick == "Ann_" && h.max == 4 && h.password.empty());
    auto j = MakeRoomCmd("room_join", "10.0.0.7", 24872, "Ann", 0, "", "k7");
    CHECK(j.op == RoomCmd::Op::Join && j.addr == "10.0.0.7" && j.port == 24872 && j.nick == "Ann_k7");
    CHECK(MakeRoomCmd("room_leave", "", 0, "", 0, "", "").op == RoomCmd::Op::Leave);
    CHECK(MakeRoomCmd("room_host", "", 24872, "Ann", 2, "s3cret", "").password == "s3cret" && MakeRoomCmd("room_host", "", 24872, "Ann", 16, "", "").max == 16);
    CHECK(MakeRoomCmd("room_host", "", 0, "Ann", 4, "", "").op == RoomCmd::Op::None);
    CHECK(MakeRoomCmd("room_host", "", 70000, "Ann", 4, "", "").op == RoomCmd::Op::None);
    CHECK(MakeRoomCmd("room_host", "", 24872, "Ann", 1, "", "").op == RoomCmd::Op::None && MakeRoomCmd("room_host", "", 24872, "Ann", 17, "", "").op == RoomCmd::Op::None);
    CHECK(MakeRoomCmd("room_host", "", 24872, "Ann", 4, "has space", "").op == RoomCmd::Op::None && MakeRoomCmd("room_host", "", 24872, "Ann", 4, std::string(40, 'p'), "").op == RoomCmd::Op::None);
    CHECK(MakeRoomCmd("room_join", "evil.example.com", 24872, "Ann", 0, "", "").op == RoomCmd::Op::None && MakeRoomCmd("room_join", "", 24872, "Ann", 0, "", "").op == RoomCmd::Op::None);
    CHECK(MakeRoomCmd("room_join", "10.0.0.7", 0, "Ann", 0, "", "").op == RoomCmd::Op::None);
    CHECK(MakeRoomCmd("save", "", 0, "", 0, "", "").op == RoomCmd::Op::None && MakeRoomCmd("", "", 0, "", 0, "", "").op == RoomCmd::Op::None && MakeRoomCmd("room_x", "", 0, "", 0, "", "").op == RoomCmd::Op::None);

    // the state every poll carries
    CHECK(RoomStateJson("host", 2) == R"({"mode":"host","members":2})");
    CHECK(RoomStateJson("member", 3) == R"({"mode":"member","members":3})");
    CHECK(RoomStateJson("none", 0) == R"({"mode":"none","members":0})");
    CHECK(RoomStateJson("weird", 5) == R"({"mode":"none","members":5})");

    std::printf("localplay_room_test: %d checks, %d failed\n", runs, fails);
    return fails ? 1 : 0;
}
