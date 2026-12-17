# melonDS patch: the system hooks that need the emulator (D4/D5)

`melonds/patches/` (5 patches; 0005 is the 6-line ARM7 emulator-ID answer that TWiLight Menu++'s own SD driver needs, see `docs/homebrew.md` 2.2) wires `melonds/eternalos/` (new files, copied into `src/frontend/qt_sdl/eternalos/` by `melonds/build.sh`) into the
pinned melonDS. One `EternalOS::Hooks` per instance; the emulation thread calls `Tick()` once per pass of its loop (running or paused). Sockets live on
three other threads (sysbridge jobs, a poller, the control line), so a slow sysbridge never stalls a frame and a hung loop never keeps beating.

| Hook | What the patch does | Source of truth |
|---|---|---|
| Mailbox (guest <-> sysbridge) | `Tick` polls the guest's block in main RAM, hands one request line to the jobs thread (`SbRoundTrip`, 5 s), writes the reply back on the emulation thread | `mailbox.h` (layout below), guest side `mailbox_guest.h` |
| Liveness | `app.beat` every 3 s, queued from `Tick`. `modes/common/agent.py` stops beating (and stops answering `app.poll`) while `melonds-status.json` is fresh and names the running melonDS | `Tick`, `agent.patched()` |
| Battery | `power.status` every 2 s. DS: `SetBatteryLevelOkay(percent > 10)`. DSi: BPTWL level 0..5 -> 0/1/3/7/B/F and charging. Re-asserted every 100 ms (melonDS resets them to its config on a reset) | `hw_map.h` |
| Brightness (DSi) | One value: `display.brightness` 1..100 <-> BPTWL 0x41 step 0..4 (10/30/50/75/100 %). Store moved -> guest follows; the guest's own setting moved -> `settings.set` with that step's percentage, store reads ignored for 4 s so the stale value cannot undo it. DS has no guest brightness register (nothing to mirror) | `hw_map.h`, `ApplyHardware` |
| Lid | Control line `lid closed/open` (the sleep hook / logind glue) or an optional `lid` field of `power.status`: guest `SetLidClosed`, and a close also sends `power.sleep` (the hybrid-sleep path) | `Run` |
| Power button (DSi) | `power hold/release/tap/off`: `SetPowerButtonHeld/Released` (tap = guest reset to the DSi Menu, hold >= 0.5 s = the guest's own clean shutdown). DS has no button: `off` stops the emulator | `Run`, `PowerButton` |
| Wi-Fi link gate | The sysbridge poll thread asks `wifi.status` (at most every 2 s) and feeds `EternalOS::WifiLinkGate()`; `melonds/patches/0008` makes the emulated access point (DS `WifiAP`, DSi `DSi_NWifi`) silent while the host link is down, so the guest's connection test fails at the first stage. Fail open: no sysbridge or no `linked` flag = linked (`docs/home-settings.md` "Connection test") | `wifi_gate.h`, `PollLoop` |
| Save states | `app.poll` every 500 ms (backs off 10 s on `unknown_cmd`); `save`/`load` run melonDS's own `saveState/loadState` on the state path melonDS uses, slot from sysbridge's `want.slot` when 0..9, else `ETERNALOS_STATE_SLOT` (default 8, the keeper's reserved slot), then `app.ack` with `state`, `title_id`, `boot_file` (from `$ETERNALOS_RUN/launch.json`), `error` (`state_missing`, `load_failed`, `save_timeout`). Same protocol as Azahar's patch 0005 (`docs/sleep.md`) | `AnswerPoll` |
| Overlay | `overlay.state` counter (the key daemon's `overlay.toggle`) opens it; pauses with `emuPause`; one popup per window over both screens (Role Both when only one window shows); rows = `overlay.rows` filtered by `ds_rows.h` (Resume, Save/Load state, Fast forward, Screenshot, Brightness, Volume, Swap, Wi-Fi, Sleep, "Settings" (`applet.open`: direct-boots this system's settings applet, asks first), "Return to menu"); navigation by arrows/Enter/Esc, the user's own key map, and the pad mask the emulation loop already reads | `overlay_qt.cpp`, `style_ds.h` |
| Screenshot | melonDS has none: grabs each visible window, stacks them into one PNG in `$ETERNALOS_SHOT_DIR` (default `/storage/eternalos/screenshots`) | `Screenshot` |
| Fast forward | `emuInstance->fastForwardToggled` | overlay row, `ff on/off` |

## Mailbox wire format (little-endian, 16-byte aligned block anywhere in main RAM)
`+0 "ETOSMBX1"` (written last) `+8 version=1 +12 req_cap +16 rep_cap` (64..4096 / 64..16384) `+20 req_seq +24 req_len +28 rep_seq +32 rep_len +36 status`,
`+64 req[req_cap]` then `rep[rep_cap]`. The guest writes the request bytes and `req_len`, then bumps `req_seq`, and waits for `rep_seq == req_seq`.
The emulator finds the block by its magic (a scan every 30 frames while unbound, a header check every frame once bound), copies at most one request,
and writes reply bytes, `rep_len`, `status` (0 ok, 2 request too long, 3 reply too big), then `rep_seq` last. A request with sysbridge down gets sysbridge's
own `{"ok":false,"error":"unavailable"}` line as the reply, so the applet's codec sees well-formed JSON. `settings-app/nds/source/transport_melonds.c` is
`eternalos_mbx_roundtrip()` from `mailbox_guest.h` behind `sb_transport`.

## Control line and status (for the sleep hook, the key daemon, tests)
`$ETERNALOS_CTL` (default `$ETERNALOS_RUN/melonds.sock`, `/run/eternalos`): one text line in, one JSON line out: `lid open|closed`, `power hold|release|tap|off`,
`overlay toggle|open|close`, `pause`, `resume`, `state save|load N`, `ff on|off`, `screenshot`, `status`, and local play (`docs/local-play.md` 3b) `lan host NAME N` / `lan join IPV4 NAME` / `lan leave` / `lan status`; with `ETERNALOS_TEST_HOOKS=1` also `hang SECONDS`
and `guestbright STEP`. `melonds-status.json` in `$ETERNALOS_RUN` is the same object as `status`, written every second (pid, `ticks`, `beats`, battery/lid/
brightness as sent and as the guest has them, mailbox counters, overlay, states, screenshots, `lan`: mode/players/max). sysbridge address: `$ETERNALOS_SYSBRIDGE` (default `/run/sysbridge.sock`).

## Tests
- `tests/melonds/headless-lan.sh`: two patched melonDS processes on one host (docker, offscreen Qt), LAN host/join/leave through sysbridge's `lpemu.MelondsLink` (`docs/local-play.md` section 4).
- `tests/melonds/run.sh`: host unit tests, 143+ checks (incl. the `lan` lines) (codec incl. bad headers, wrap, oversize, header destroyed mid-request; battery/brightness maps and
  the one-value round trip; control parser; DS rows through the real `OverlayModel`), the guest header's layout as C99, and `agent.patched()` gating (7 tests).
- `tests/melonds-hooks.sh` (Mac, HVF VM, own scratch dir, a fake sysbridge `tests/guest/fake-sysbridge.py`, our own homebrew stub `tests/guest/mkmbx.py`
  that carries a finished mailbox block): DS part on FreeBIOS needs no user files; the DSi part runs when the user's own files are in `DS_FILES` and
  the whole scratch dir (with the copies) is deleted when the run ends. `KEEP=1` leaves the VM up, `SETUP_ONLY=1` stops after install.

## Left / not verified
- DS has no guest brightness register in melonDS, so only the DSi mirrors it.
- Lid and `power hold/tap/off` need a caller: the sysbridge `power.status` has no `lid` field and the key daemon does not send `power.*` to melonDS yet.
  Today the sleep hook or logind glue must run `lid closed|open` on the control socket (follow-up in `modes/common/sleep-hook`, not touched here).
- The overlay's DS/DSi look is Style3ds scaled to 256x192 with squarer radii on the DS (`style_ds.h`); a design pass is open. Checked by eye only in a
  windowed VM run (menu bar visible), not fullscreen on a device.
- Screenshots are verified on the software renderer (the session default); the OpenGL renderer path (`QWidget::grab` of a GL panel) is not.
- `overlay_qt.cpp` is a copy of Azahar's `eternalos_overlay.cpp` with the host struct, pad polling and style swapped; Azahar's patch is untouched. Follow-up: one
  shared library under `overlay/` once 0004 may change.
- No device run. `tests/guest/mkhomebrew.py`'s `loop.nds` (used by `tests/modes.sh`) is under melonDS's 4 KiB minimum and is rejected by `loadROM`, so that
  test only proves the command line and config, not a boot; `mkmbx.py` pads to 8 KiB.
- Goldens that should move: none (no 3DS screen changed).

## RetroAchievements (patch 0003)

Design, rules, settings and RA approval: `docs/retroachievements.md`. The patch adds the hardcore gates (`Hooks::Allow`) and `Hooks::OnReset`; everything else is
new files (`eternalos/ra_*.{h,cpp}`). New control lines: `ra hardcore on|off`, `ra fake` (needs `ETERNALOS_TEST_HOOKS=1`: a fake unlock toast). `status` gains a `"ra"` object.
Headless proof (patched melonDS in docker, Qt offscreen, our homebrew .nds, fake RA server): `tests/melonds/headless-ra.sh`.
