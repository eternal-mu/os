# DSperate as the DSi home (prototype, RG DS only)

A prototype: DSperate as the DSi home on the RG DS, off by default; melonDS keeps the DS home and every game, and stays the fallback. Not for beta.1. Numbers and the reasons are in
`docs/performance.md` section 8.1 (the DSi Menu heavy scene: 6.4 ms/frame on DSperate against 23.5 ms on melonDS with the JIT).

## What is where
| Piece | Where |
|---|---|
| Pinned build, unmodified | `dsperate/PIN` (commit `6e87946`), `dsperate/build.sh` (aarch64 cross build in a container, same recipe as the measurements in `docs/performance.md`), GPL-3.0-or-later in `licences/` |
| Device gate | `devices/<dev>/device.json` `capabilities` lists `dsperate-dsi` (the RG DS does). `tools/home_gate.py` drops the `dsperate` section of `modes.json` and `image/build-system.sh` drops the binary for any device without it (`tests/unit/test_dsperate_package.py`) |
| Backend choice | `modes.json` `modes.dsi.home_backend` (`melonds` default) and the setting `dsi.home_backend` (Developer page of the DS/DSi applet, only on a device with the capability). `modes/common/dsperatehome.py` `pick` |
| Supervisor shim | `modes/common/dsperateshim.py`: DSperate's `OSPERATE` contract, spoken from outside, no patch to DSperate |
| NAND and firmware | their own copies under `eternalos/state/dsi-dsperate/` |
| HOME | `agent.py`: HOME in the DSperate DSi Menu runs `eternalos-mode applet` |

Rebuild: `dsperate/build.sh` (`DSP_SRC=<checkout at the pin>` skips the clone). Add the `dsperate` step to `tools/rc-build.sh` by hand; it is not in the default steps.

## What runs on which backend
Only the DSi Menu itself (mode `dsi`, no game) runs on DSperate, when the setting says so. Everything else stays on melonDS: the DS home (Games cart), TWiLight Menu++, the settings applets, every launch of a game from the Games list or a cart, and hardcore RetroAchievements (RetroArch, `docs/ra-hardcore.md`).

### Launching from the DSi Menu (item 5)
A title started from DSperate's DSi Menu (DSiWare installed in its NAND copy) runs inside DSperate, so it stays on the same backend with no launch hook. What does **not** exist there: our DSi Menu tiles (EternalOS Settings and Games need melonDS' mailbox, so DSperate's NAND copy has none), the Games cart's launch hook (melonDS patch 0004, a NAND block hook), the mailbox, the Wi-Fi gate (patch 0008), the overlay and our RetroAchievements rows. DS cartridge games are not listed from DSperate's menu: they are started from the Games list, which is melonDS. If a game is started from the Games list while the home is DSperate, it runs on melonDS and HOME returns to DSperate (`dsperatehome.home_plan`).
Later, if DSperate becomes the home for good: either a `--dsi-menu` entry that reads our game list, or a DSperate-side loader cart (`tools/mkcart.py` in DSperate builds one).

## NAND ownership (item 4)
melonDS writes its working copy (`state/dsi/nand.bin`) in place. DSperate opens the NAND read-only and keeps changes beside it (`nand.bin.ovr`, `firmware.ovr`, title saves `<code>.pub/.prv`, photos in `<nand>.photos/`) and puts them back on the next boot. So the prototype gives DSperate its **own** copy of the user's NAND and firmware (`workcopy.prepare(..., m=dsperatehome.mode_def())`, same rules as melonDS' copy: made from the user's file, remade when that changes, the user's file only read, refused when empty, never the user's own path). The two backends do not share DSi settings, DSiWare or saves; flipping the setting back and forth shows two separate DSis.
Which side should own the NAND later: DSperate. Its overlay model (read-only base plus a small `.ovr`) cannot corrupt the base and is cheap to back up or reset, and melonDS then reads the same base through a one-way merge at launch (apply the `.ovr`, hand melonDS a throwaway copy) only for the cases where melonDS still runs a DSi title. That needs an `.ovr` reader on our side (its format is in DSperate's `docs/`) and a decision on the Games cart tiles, so it is left for after the device pass.

## Supervisor shim
`dsperateshim.py --run-dir DIR -- dsperate <args>` starts DSperate with `OSPERATE=1`, `OSPERATE_RUN=DIR` and `OSPERATE_CONTROL=<fd>` (a SOCK_SEQPACKET pair) and:
- `suspend` -> sysbridge `power.sleep`, waited out (`sleep.status` back to `awake`), reply `resumed`. The power key and lid reach our button daemon as well, which suspends at once; a `suspend` that arrives right after a wake (CLOCK_BOOTTIME jumped) is answered `resumed` without sleeping again.
- `wifi-status`, `wifi-scan`, `wifi-join` -> `wifi.status`, `wifi.scan`, `wifi.join` (security names mapped both ways, SSIDs escaped as DSperate expects, the passphrase never logged). Anything else: `unknown`.
- `app.beat` every 3 s while DSperate's CPU time moves (30 s without: stop, so a hung emulator trips the 45 s watchdog). `app.poll`: a `save` request is refused at once (no state slot we can drive from outside), so a deep sleep does not wait 30 s on it.
- exit 72: relaunch from `$OSPERATE_RUN/next` (only arguments are taken from it, the binary is ours) or the home again, at most 5 in 30 s; exit 70: `power.off`; SIGTERM: stop DSperate (it saves its overlay and settings on SIGTERM) and end, no relaunch; anything else: the code passed on and a crash record written.
`runtime.Real` stops DSperate by signalling the shim (`<run>/dsperate/shim.pid`), not by closing the window (measured on the RG DS: a window close ends DSperate with code 0, so the shim just ends, and the NAND overlay is not flushed the way SIGTERM flushes it). Exit 70 comes only from DSperate's own POWER OFF menu row and the DSi's power-off.

### Hardware ownership
Under `OSPERATE=1` DSperate also opens the volume keys, the power key and the lid, drives the backlight and LEDs, sets the clock and switches ALSA PCMs on the headphone jack. Our daemons own all of those, so the generated `dsperate.ini` turns off what has a switch (`audio.jack`, `emu.host_backlight`, `emu.host_leds`, `emu.rtc_system_clock`). The volume keys and the power key have no switch: both daemons see the press (volume moves twice, once in DSperate's console volume and once in ALSA; sleep is de-duplicated by the shim as above). Verify on the device; a one-line DSperate patch is the fix if the double volume is real.

## Device proof (RG DS, 2026-12-17, one-shot runs from /tmp)
The binary and this `modes/` tree ran from /tmp with `ETERNALOS_DSI_HOME_BACKEND=dsperate`, a `device.json` listing `dsperate-dsi` and a storage root under `/storage/eternalos/run/` holding copies of the BIOS, firmware and NAND files (read from the user's folder, never written there).
- DSi Menu: **59.8 fps (100%)**, emu 3.6 ms, present 0.1 ms, 12.7 ms idle per frame; about 40% of one core in `top`, 152 MB RSS. Cold start to first frame about 1 s after the process starts (about 20 s from the command with the transition off).
- HOME out and back: `eternalos-mode applet` replaced it with melonDS' settings applet (11.7 s), `eternalos-mode return` brought DSperate back at 59.8 fps (5.5 s). These are the two commands the keeper runs on HOME; the HOME key itself was not pressed.
- Sleep/wake: a power-key press injected into the power-key input device (RTC alarm armed by the bench helper, 25 s) gave one suspend (the journal shows one), 23.7 s asleep, then DSperate logged `sleep: woke` and ran at 59.8 fps again.
- Stop: SIGTERM to the shim ended DSperate in under 1 s. A window close ends it with code 0 (not 70).
- Power-off: **not exercised for real.** Only the shim's mapping on the device (a stand-in child exiting 70, power-off logged, never sent to sysbridge). DSperate's own POWER OFF row was not driven.
- Not checked: volume keys (DSperate and our daemon both see them), the lid switch, headphone jack, Wi-Fi requests from DSperate's menus, a game launch from the DSi Menu.
- Found on the way: the installed keeper (`agent.py`) died on every beat on this image with `KeyError: 'other'` (the RG DS image has no other section); `sync_origin` is guarded now.

## Known gaps (prototype)
No RetroAchievements token yet (casual only when added: `--cheevos-token`), no `dsi-sd` folder, no overlay, no sleep-state resume (DSperate's own auto slot on quit is the only resume), no Wi-Fi gate, audio opened directly on ALSA (nothing else plays at the same time), `power.off` from DSperate really shuts the handheld down.
