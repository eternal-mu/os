# Local play: DS and 3DS wireless between two EternalOS devices

Survey of the pinned emulators (Azahar `2127.1.1` / `5f88522`, melonDS `068ef39`), what EternalOS adds, and what is built. Written before the code (spec 12-16).
Sources read: both emulators' source trees at the pins (paths below are inside those trees), public GitHub issue/PR pages for Azahar. No game, account or
Nintendo file is involved anywhere. Online services (WFC, Pretendo) are `docs/online-play.md`; StreetPass is `docs/streetpass.md`.

## 1. What the emulators give us

### melonDS (DS, DSi): `src/net/`
- Three multiplayer back ends behind `MPInterface` (`net/MPInterface.cpp`): **LocalMP** (`LocalMP.cpp`: several instances of one host, shared memory, the default,
  `main.cpp:396`), **LAN** (`LAN.cpp`: hosts on one IP network) and **Netplay** (`Netplay.cpp`, ENet to a server). Netplay's menu entries are commented out in
  this pin (`Window.cpp:1758-1771`), so it is not usable.
- **LAN is the one we need.** It emulates the Wi-Fi *local* layer (the same frames as a real DS-to-DS session: Download Play, multi-card games) over ENet:
  - host: `LAN::StartHost(playername, numplayers)` binds ENet **UDP 7064** (`kLANPort`), 2..16 players (`Config.cpp` range of `LAN.HostNumPlayers`);
  - client: `LAN::StartClient(playername, hostaddress)`;
  - discovery: a host broadcasts a `DiscoveryData` beacon (magic `LAND` 0x444E414C, version 1, `"<name>'s game"`, players/max) to `255.255.255.255` **UDP 7063**
    once a second (`LAN.cpp:405-440`); `LAN::StartDiscovery` listens and keeps a list. A beacon is 4+4+4+64+3 = 79 bytes.
  - It is lockstep with a receive timeout (`MP.RecvTimeout`, default 25): both emulators must be running and reasonably in step. A slow or paused peer stalls the other.
- **The only entry points are the Qt dialogs** (`LANDialog.cpp`: `LANStartHostDialog::done` -> `lan().StartHost`, `setMPInterface(MPInterface_LAN)`). There is no
  CLI flag and no config key that starts a session. EternalOS must add a hook (our `eternalos/` hooks already have a control line, `docs/melonds-patch.md`): `lan host NAME N`,
  `lan join ADDR NAME`, `lan leave`, `lan status` calling the same functions on the emulation thread. Same shape as the existing `state save|load` lines.
- Independent of this, `LAN.DirectMode` / `LAN.Device` (libpcap) bridges the guest's Wi-Fi to a host adapter. Not needed: guests reach the internet through libslirp
  (`Net_Slirp.cpp`, subnet 10.64.0.0/24, DNS .2) whenever the host is online.

### Azahar (3DS): `src/core/hle/service/nwm/`, `src/network/`
- 3DS local wireless is **UDS** (`nwm_uds.cpp`, 1753 lines: networks, beacons, connections, data frames; `uds_beacon.cpp`, `uds_data.cpp`). Azahar HLE-emulates it and, when
  a *room* is joined, sends the 802.11 frames to the room instead of keeping them in-process: `SendWifiPacket` on `Network::GetRoomMember()` (`nwm_uds.cpp:82-87`).
  So **a room is how UDS crosses machines.**
- A room is `Network::Room` (host side, `room.cpp`, ENet, default **port 24872**, `DefaultRoomPort`, `network_version 4`, up to 254 members) plus `Network::RoomMember`
  (`room_member.cpp`; `Join(nickname, console_id_hash, addr, port, client_port, preferred_mac, password, token)`, `room_member.h:164`). `Room::Create(name, description,
  server, port, password, max_connections, host_username, preferred_game, ...)` (`room.h:143`) is what the Qt "Create Room" dialog calls.
- **Every entry point is Qt UI** (`citra_qt/multiplayer/host_room.cpp`, `direct_connect.cpp`, `lobby.cpp`). The `--multiplayer` command-line option exists but is a stub that
  prints "not yet implemented for the Qt frontend; Ignoring" (`citra_qt.cpp:381`). A standalone `azahar-room` server exists (`docker/azahar-room`, `-DENABLE_ROOM_STANDALONE`)
  but is not in the official AppImage we run in the VM. **No discovery**: rooms are found through Citra's public web lobby, which Azahar does not run (issue #47 text), so EternalOS must
  announce rooms itself.
- **Config keys** (Qt ini `[Multiplayer]` group, `config.cpp:614`): `ip`, `port`, `room_name`, `room_port`, `host_type`, `max_player`, `game_id`, `room_description`. They only remember
  the dialogs' last values; nothing in the ini starts a session. The nickname key was not found (`username` is the ban-list entry), so the nickname comes from the 3DS user name.
- Both devices must run the same game; UDS carries frames only, game logic is the game's. Open Azahar issues show rough edges (#1633 a game disconnects,
  #1393 unimplemented local-multiplayer protocols), so expect some titles not to work. Not verified on a device here.
- **StreetPass (CECD): none that exchanges data.** HLE `CECD` (`cecd.cpp`, 62 KB) keeps the message boxes under `CEC/<program id>/{InBox___,OutBox__}` and answers the
  daemon state commands, but nothing in it touches a socket or room; `nwm::CEC` has one unimplemented function (`SendProbeRequest`, `nwm_cec.cpp`), and no UDS beacon carries a
  CEC payload. LLE CECD (the real module) can be enabled with the online-LLE option (PR #1842, "fixes compatibility issues with SpotPass and StreetPass") but it needs the
  LLE `act`/`nim` modules, which crash on our image (`NOTES.md` finding 2). Open issue #2832 (Mii Plaza panics on a CEC outbox write). Design: `docs/streetpass.md`.

## 2. What EternalOS must add

| Piece | Where | Needs |
|---|---|---|
| **Discovery** of other EternalOS devices on the Wi-Fi: who is nearby, which system, which emulator port | new `sysbridge/localplay.py` (one UDP beacon service) | nothing from the emulators; works for DS and 3DS. Built (section 3) |
| **Session state machine** (idle / hosting / joining / active), refusal when Wi-Fi is off or the system has no local play | same module | built (section 3) |
| **Settings row** "Local wireless" (the Developer page, the advanced one, off by default) in the DS/DSi and 3DS applets, plus a "Nearby" line in the DS/DSi one (the 3DS page has no room for a tenth row) | `sysbridge/schema.py` (`localplay.enabled`), pages regenerated | built |
| **melonDS hookup**: `lan host\|join\|leave\|status` on the control line, calling `LAN::StartHost/StartClient/EndSession` on the emulation thread | `melonds/eternalos/{ctl.h,eternalos_hooks.cpp}`, no melonDS source patch (LAN is public API) | built (section 3b) |
| **Azahar hookup**: `room_host` / `room_join` / `room_leave` ops on the `app.poll` answer, calling `Network::GetRoom()->Create(...)` / `GetRoomMember()->Join(...)` | `azahar/patches/0010-localplay-room.patch` + `azahar/overlay/.../ac/localplay_room.*` | built (section 3b) |
| **Overlay**: "Nearby" rows (who, join/leave) | `modes/common/overlay.py` + both overlays' row filters | after the hookups |
| **Firewall** | sysbridge already runs on the host; open UDP 7065 (our beacon), 7064 (melonDS LAN) and 24872 (Azahar room) for the Wi-Fi interface only, only while a session is on | with the hookups |

Order (survey result): **DS + 3DS local play first, StreetPass after.** StreetPass is not cheap: Azahar has no exchange layer at all (section 1), so it is a design (`docs/streetpass.md`), not a slice.

## 3. Built in this slice: transport and state, no emulator patch

`sysbridge/localplay.py` (tests `tests/unit/test_localplay.py`):
- **Beacon**: one UDP datagram, JSON, magic `ETERNALOSLP1`, port **7065** (chosen not to collide with 7063/7064/24872; not in any registry I checked, so a clash is possible but unlikely),
  sent to the subnet broadcast every 2 s *only while the service is on and a session is hosted*, and answered to a `who` probe so a joiner sees hosts at once. Fields: `v`, `id` (random per boot,
  not the MAC), `name` (the user nickname, <=10 chars), `sys` (`ds`/`dsi`/`3ds`), `emu` (`melonds`/`azahar`), `port` (the emulator's own port), `slots`, `free`. No game name, no title id,
  nothing that identifies a person beyond the nickname the user chose. Datagrams over 512 bytes, bad JSON, wrong magic or version, own `id`, and a different `emu` are dropped.
- **Nearby table**: entries expire after 6 s without a beacon; capped at 32 entries.
- **State machine**: `off` (setting off) / `idle` / `hosting` / `joining` / `active`. Refusals are results `{ok:false,error}` that start nothing: `disabled`, `wifi_off` (Wi-Fi off or not linked), `unsupported_system`
  (`hb` has no local play; `twilight` plays as `ds`), `not_wired` (no emulator hookup yet), `busy`, `not_found` (host's beacons stopped), `different_system` (DS/DSi meet each other, never a 3DS),
  `full`, `start_failed`. The setting going off or the Wi-Fi link dropping ends a session (`ended: disabled|wifi_lost`). Commands: `localplay.status|nearby|host|join|leave` (`docs/sysbridge-api.md`).
- **Service**: `localplay.Service` opens the UDP socket only while the setting is on, sends a `who` probe when idle (every 10 s) so hosts answer at once, and runs from `sysbridge.main()`.
- The emulator hookup is a callback pair `(start, stop)` the sysbridge wires to the control line / HLE command; here a fake. That seam is the next slice.

## 3b. Built in this slice: the emulator hookups (spec 12-16, `eternalos-localplay-emu-hooks`)

- **melonDS** (`melonds/eternalos/ctl.h`, `eternalos_hooks.cpp`): control line `lan host NAME N` (N 2..16), `lan join IPV4 NAME`, `lan leave`, `lan status` -> `{"ok":true,"lan":{"mode":"off|host|client","players":N,"max":M}}`
  (also in `melonds-status.json`). NAME is `[A-Za-z0-9_-]{1,31}` and the address dotted IPv4 without leading zeros, checked by the parser; anything else is `bad_command`. The interface swap
  (`MPInterface::Set(LAN|Local)`) runs on the emulation thread, where `Process()` runs every pass; `StartHost` runs there, `StartClient` (blocks up to 5 s) on the control thread so
  the frame loop and the liveness beat keep going (`Process()` ignores a LAN that is not `Active`). No melonDS source patch was needed: `LAN` and `MPInterface` are public and the new code
  is in `eternalos/`. `players` counts Host and Client entries of `LAN::GetPlayerList()` (this device included), refreshed every 250 ms.
- **Azahar** (`azahar/patches/0010-localplay-room.patch`, `overlay/src/core/hle/service/ac/localplay_room.*`, `overlay/src/core/eternalos/localplay_room.h`): the emulator is a client of sysbridge, so the
  request rides the existing `app.poll`/`app.ack` channel (`docs/sleep.md`): ops `room_host{port,nick,max,password}`, `room_join{addr,port,nick,password}`, `room_leave`. `room_host` creates a
  `Network::Room` and joins it as a member over 127.0.0.1 (what the Qt "Create Room" dialog does); `room_join` is the "Direct Connect" dialog. Nicknames are made to the room's rule (4..20 of
  `[A-Za-z0-9._-]`, unique: a joiner gets `_<2 hex of its console hash>`). Every poll carries `room:{mode:none|host|member,members:N}` back. The password is plumbed end to end but sysbridge
  passes none: the room is only up while a session is on, on the local Wi-Fi, and a password would have to travel in the beacon. Ops are answered only while a title is running (the poll loop idles otherwise),
  which is also when UDS needs the room.
- **sysbridge** (`sysbridge/lpemu.py`, wired in `sysbridge.main()`): `MelondsLink` (control line) and `AzaharLink` (the sleeper's `EmuLink`, refusing to overwrite a pending sleep save) behind
  `LocalPlay`'s `start/stop`, plus `probe`: once a second a session asks the emulator what it has and follows it (second player in -> `active`, host's beacon `free` = slots minus players, the joiner's host gone
  or the emulator's session ended -> idle with `ended: session_ended`). `not_wired` now only appears when no hookup is given (tests, a Bridge built without `localplay=`).

## 4. Proof

- **Transport**: `tests/unit/test_localplay.py::Loopback` runs two `LocalPlay` instances over real UDP sockets on 127.0.0.1 (two ports standing in for two devices) and shows B listing A
  within one beacon interval and dropping it after expiry. This proves discovery and the state machine only.
- **melonDS, two processes on one host** (`tests/melonds/headless-lan.sh`, Qt offscreen, our own homebrew .nds, driven by sysbridge's `lpemu.MelondsLink`): A hosts, B joins 127.0.0.1, each reports two players in its own LAN session, B leaves (A back to one), rejoin, A leaves (B notices), a join to nobody fails and leaves B off. This is the emulator's own session, not a game: DS wireless traffic between games is the game's.
- **Azahar, two processes on one host** (`tests/azahar/headless-room.sh`, Xvfb + llvmpipe, scratch user dirs, no 3DS system files, our own `tests/homebrew/lptest` homebrew; a stand-in sysbridge serves `app.poll`/`app.ack` through the real `sleep.EmuLink`, driven by `lpemu.AzaharLink`): A hosts a room, B joins 127.0.0.1, each emulator's own room lists two members (`room:{host,2}` / `room:{member,2}` in their polls), B leaves (A back to one), rejoins, A closes the room (B is out too), a join to nobody fails and leaves B without a room. The proof caught two crashes in the first cut, both Azahar internals the Qt dialogs avoid: `Room::Create` needs a verify backend (`VerifyUser::NullBackend`) or the server thread dereferences null on the first join, and `RoomMember::Leave()` / `Room::Destroy()` join threads that exist only after a successful join / Create. The glue now passes the backend and guards both.
- **Not proven**: an actual DS or 3DS game session. No homebrew test ROM exists in the repo that exercises local wireless (`tests/guest/mkhomebrew.py` builds stubs for the mailbox and boot, not
  Wi-Fi), and the spec forbids commercial games. The two-instance run needs (a) the melonDS control-line patch, (b) a libnds homebrew that opens a local wireless session
  (DSWifi's `Wifi_MultiplayerHost`-style API; not written), then both instances in one host with `LAN` mode on 127.0.0.1. For 3DS, a homebrew using `udsInit` / `udsCreateNetwork` / `udsConnectNetwork`
  (libctru) in two Azahar processes joined through a room on 127.0.0.1. Both are follow-up slices, listed in section 5.

## 5. Left (work step, measured by the `estimate` skill's velocity)

1. ~~melonDS `lan` control line~~ and the two-instance run: done (3b). Left: the same with a libnds homebrew that really uses local wireless (below).
2. libnds local-wireless homebrew (host + client, prints a counter over the session) and a libctru UDS one, built from our own source (1 run each).
3. ~~Azahar room host/join~~: done (3b); the proof status is in section 4.
4. Overlay "Nearby" rows and the firewall rule (1 run).

## 6. Risks
- melonDS LAN is lockstep: Wi-Fi jitter shows as stutter on both sides; `MP.RecvTimeout` may need raising per device.
- A DS Download Play child needs the host's game: that is the game's own feature, EternalOS only moves frames.
- Broadcast is dropped by some access points (client isolation) and by phone hotspots: discovery then shows nobody. A manual "join by address" row is the fallback (same state machine, `join` with an address).
- Local play over the same Wi-Fi exposes ENet and room ports to that network while a session is on: off by default, closed when the session ends.
