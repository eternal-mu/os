// ds-os: local play room glue (see localplay_room.h). Runs on sysbridge's poll thread, like the Qt dialogs run on theirs: Room::Create and
// RoomMember::Join are safe off the emulation thread (the member has its own loop thread).
#include <chrono>
#include <thread>
#include "core/core.h"
#include "core/eternalos/localplay_room.h"
#include "core/hle/service/ac/localplay_room.h"
#include "core/hle/service/cfg/cfg.h"
#include "network/network.h"
#include "network/room.h"
#include "network/room_member.h"
#include "network/verify_user.h"

namespace Service::AC {

namespace {

bool Joined(const std::shared_ptr<Network::RoomMember>& m) {
    const auto s = m->GetState();
    return s == Network::RoomMember::State::Joined || s == Network::RoomMember::State::Moderator;
}

// Join() returns at once and the member's loop thread moves Joining -> Joined (or back to Idle on a refusal).
bool WaitJoined(const std::shared_ptr<Network::RoomMember>& m, int timeout_ms) {
    for (int t = 0; t < timeout_ms; t += 50) {
        if (Joined(m))
            return true;
        if (m->GetState() != Network::RoomMember::State::Joining && t > 200)
            return false;
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
    }
    return Joined(m);
}

} // namespace

std::string LocalPlayRoomOp(Core::System& sys, const std::string& op, const std::string& addr, int port, const std::string& nick, int max,
                            const std::string& password) {
    auto room = Network::GetRoom().lock();
    auto member = Network::GetRoomMember().lock();
    if (!room || !member)
        return "no_network";
    const std::string hash = Service::CFG::GetConsoleIdHash(sys);
    const auto cmd = EternalOS::LocalPlay::MakeRoomCmd(op, addr, port, nick, max, password, hash.substr(0, 2));
    using Op = EternalOS::LocalPlay::RoomCmd::Op;
    switch (cmd.op) {
    case Op::None:
        return "bad_request";
    case Op::Leave:
        // Leave() and Destroy() join threads that only exist after a successful join / Create (a null deref otherwise): guard both
        if (member->IsConnected())
            member->Leave();
        if (room->GetState() == Network::Room::State::Open)
            room->Destroy();
        return {};
    case Op::Host: {
        if (member->IsConnected() || room->GetState() == Network::Room::State::Open)
            return "busy";
        if (!room->Create("EternalOS", "", "", static_cast<u16>(cmd.port), cmd.password, static_cast<u32>(cmd.max), cmd.nick,
                          "", 0, std::make_unique<Network::VerifyUser::NullBackend>())) // the Qt dialog always passes a backend; Room dereferences it on every join
            return "create_failed";
        member->Join(cmd.nick, hash, "127.0.0.1", static_cast<u16>(cmd.port), 0, Service::CFG::GetConsoleMacAddress(sys), cmd.password);
        if (!WaitJoined(member, 5000)) {
            if (member->IsConnected())
                member->Leave();
            room->Destroy();
            return "join_failed";
        }
        return {};
    }
    case Op::Join:
        if (member->IsConnected() || member->GetState() == Network::RoomMember::State::Joining)
            return "busy";
        member->Join(cmd.nick, hash, cmd.addr.c_str(), static_cast<u16>(cmd.port), 0, Service::CFG::GetConsoleMacAddress(sys), cmd.password);
        if (!WaitJoined(member, 8000)) {
            // Join() is synchronous up to its connect timeout and starts the loop thread only on success: a refused join has no thread to Leave()
            if (member->IsConnected())
                member->Leave();
            return "join_failed";
        }
        return {};
    }
    return "bad_request";
}

std::string LocalPlayRoomJson() {
    auto room = Network::GetRoom().lock();
    auto member = Network::GetRoomMember().lock();
    if (!room || !member || !member->IsConnected())
        return EternalOS::LocalPlay::RoomStateJson("none", 0);
    return EternalOS::LocalPlay::RoomStateJson(room->GetState() == Network::Room::State::Open ? "host" : "member",
                                          static_cast<int>(member->GetMemberInformation().size()));
}

} // namespace Service::AC
