// ds-os: local play (docs/local-play.md): a room hosted or joined from sysbridge's app.poll answer instead of the Qt dialogs. Validation is
// core/eternalos/localplay_room.h (host-tested); this file only calls Network::Room / RoomMember.
#pragma once
#include <string>

namespace Core {
class System;
}

namespace Service::AC {

/// room_host | room_join | room_leave. "" = done (the room is up / joined / closed); otherwise the error code for `app.ack`:
/// bad_request, busy, no_network, create_failed, join_failed.
std::string LocalPlayRoomOp(Core::System& sys, const std::string& op, const std::string& addr, int port, const std::string& nick, int max,
                            const std::string& password);

/// {"mode":"none|host|member","members":N}: what every app.poll carries so sysbridge follows the real room.
std::string LocalPlayRoomJson();

} // namespace Service::AC
