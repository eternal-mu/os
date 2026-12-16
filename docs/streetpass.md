# StreetPass between EternalOS devices: design (no code yet)

Azahar has no StreetPass exchange to hook into (survey in `docs/local-play.md` section 1, files below), so this is a design for the relay EternalOS would add. Written 2026-12-16;
stopped here on purpose (spec step 4). Nothing in it needs a Nintendo file or a game name.

## 1. What Azahar has today (pin `2127.1.1`)
- `src/core/hle/service/cecd/cecd.cpp` (HLE `cecd:u/s/ndm`): keeps each title's StreetPass **message boxes** in the CEC system save (`data:/CEC/<box id>/InBox___/_<msg id>`,
  `OutBox__/_<msg id>`, `BoxInfo_____`, `OBIndex_____`, `MBoxList____`; `cecd.h` `CecDataPathType`), reads/writes them for the game, and walks the daemon state machine
  (`CecCommand::Start/StartScan/Stop...`, `CecState::Scan..Receive`). **No code in it sends or receives anything**: no socket, no room, no UDS beacon.
- `src/core/hle/service/nwm/nwm_cec.cpp`: one unimplemented function (`SendProbeRequest`). Real StreetPass is probe/beacon frames on Wi-Fi channels 1/6/11; none exist.
- LLE `cecd` (the real module) can be switched on with the online-LLE option (PR #1842) but needs LLE `act`/`nim`/`nwm` support that crashes on our image (`NOTES.md` finding 2),
  and it still has no radio underneath. Open issue #2832: Mii Plaza panics when it writes the CEC outbox (missing `OutBox__` directory), so even local box writes are fragile on 2127.x.
- Conclusion: StreetPass in Azahar is "boxes on disk, never exchanged". An exchange layer has to be added by EternalOS.

## 2. Where the data lives and what a relay moves
- Outbox messages a title wrote (`OutBox__/_<id>`) are the things to hand to other consoles; the receiving console's cecd puts them in the matching title's `InBox___`.
  A message is opaque to EternalOS: a `CecMessageHeader` (message id, sizes, flags, a sender id) plus the title's own payload. EternalOS never parses or edits the payload.
- Where to read and write: **inside the emulator**, through new sysbridge-HLE commands in Azahar's patch (`cec.outbox.list`, `cec.outbox.read id`, `cec.inbox.deliver blob`),
  not by touching the save files from outside: the emulator owns those files while it runs (same rule as the DSi NAND, `docs/ds-dsi-integration.md` 2.2), and the HLE already holds
  the box locks. An exchange therefore only happens while Azahar runs a title that registered a box.
- EternalOS-side state: `<storage>/eternalos/streetpass/{peers.json,seen.json}`: paired peers, and the (sender id, message id) pairs already delivered, capped (4096 entries, oldest dropped).

## 3. The exchange
1. **Pairing first, then exchange.** A LAN has strangers on it (cafe Wi-Fi). Default: exchange only with *paired* EternalOS devices. Pairing = the Local wireless page shows a 6-digit code on
   one device and the other types it (the code seeds a shared secret; HMAC over each message so a stranger cannot inject into an inbox). An "anyone nearby" mode is a separate, off-by-default row
   with a warning.
2. **Discovery** reuses the local-play beacon (`sysbridge/localplay.py`, UDP 7065) with a second datagram kind `sp` (id, paired-peer hint). Same gates: Wi-Fi linked, setting on.
3. **Transfer**: TCP on a EternalOS port (7066) between the two devices, one short exchange: each side sends its list of (title box id, message id, size); the other asks for what it lacks and has
   room for; blobs capped at 64 KiB each and 256 KiB per exchange, one exchange per peer per 10 minutes (what a real StreetPass encounter does anyway).
4. **Delivery**: the receiver calls `cec.inbox.deliver` per blob. The HLE checks the box exists and the title opted in, writes the message with the "received" counters/flags a
   real receive would set, and bumps the box's unread state. A message already in `seen.json` is dropped.
5. **Opt-in per title**: a StreetPass row per title on the Local wireless page (off by default), keyed by the box id the title registered. No title, no exchange.

## 4. Privacy
- StreetPass messages carry what the game puts in them: usually a Mii, a name, a greeting, a score. They go to paired devices on the same Wi-Fi only, never to a server, never over the internet,
  never logged. The beacon has no game or box id, only the nickname the user chose.
- Messages are not kept after the title reads them beyond what the title itself stores; `seen.json` holds ids only, no content.
- The relay stays off with the Local wireless setting off, and stops with the Wi-Fi link.

## 5. Risks and unknowns
- Whether a title accepts a message the HLE wrote directly into its inbox (flags, counters, the "received over radio" markers, any MAC the title checks with a console-unique key).
  Unverified; the proof is a homebrew that writes an outbox and reads an inbox through `cecdu` (libctru), no commercial title needed.
- Real StreetPass is passive and ambient; ours needs two EternalOS devices with the setting on and a title running. Say so in the row text.
- Azahar bug #2832 must be fixed (or patched: create `OutBox__` on first write) before any of this is testable.
- The CEC save layout is the emulator's; a pin bump needs a re-check (`cecd.h` `CecDataPathType`).

## 6. Effort (work step)
1. Patch: `cec.*` HLE commands + the `OutBox__` fix (1). 2. `sysbridge/streetpass.py`: pairing, HMAC, exchange, `seen.json`, tests with fakes (1-2). 3. Settings rows and overlay
indicator (1). 4. libctru CEC homebrew proof on two Azahar instances (1). Order: after local play's Azahar room hookup (`docs/local-play.md` 5), since both need the same Azahar patch work.
