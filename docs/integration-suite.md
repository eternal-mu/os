# DS OS integration suite

One suite, two real backends (and a third for developing the suite itself). Each test is written once against `Target`
(`tests/suite/core.py`): `boot() shell(cmd) press(button, ms) tap(screen,x,y) shot(screen) state() reboot() power_off()
set_usb_power(on) wait_for(pred, timeout)`, plus `bridge()/call()` for sysbridge, `emu()` for the Azahar hook, `suspend_for()`.
Screens are addressed in **native 3DS pixels** (top 400x240, bottom 320x240); `shot()` returns the picture cropped to that screen.

```
python3 tests/suite/run.py --backend vm|device|host [--area A] [--id PREFIX] [--soak] [--list] [--no-write] [--fail-on-red]
python3 tests/unit/test_suite.py        # the suite's own logic (host backend + a scripted fake display), no VM or device
```
Output: `results/<backend>-<date>.json` and `.md` (test, area, pass/fail/not run, seconds, reason) and one line: `vm: 20 pass, 18 fail, 8 not run of 46 in 1900s`.
`results/` is gitignored except `baseline-*.json`; copy a run there to move the baseline.

## Rules
- **Failing tests stay failing.** No skips, no xfail. A test for something not built runs and fails with its reason (`sysbridge led.set -> error 'unknown_cmd'`).
- **`not run: <why>`** only when the backend cannot run the test at all (needs capability X). Never counts as a pass.
- Tests assert on facts (`state()`, sysbridge, sysfs) first; pictures only as colour probes, blank checks and change diffs. No reference pictures in git (`tests/refs/README.md`).

## Backends
| | `vm` | `device` | `host` |
|---|---|---|---|
| What | QEMU/KVM from `run.sh`; QMP keys/taps (`tools/qmp.py`), guest shell over serial (`tools/gx.py`), shots via grim | RG DS on ROCKNIX from microSD over ssh; virtual pad and touch via uinput (`tests/suite/dev/`), `grim -o DSI-1/2` | the real sysbridge in-process on fakes; no display |
| Run | `R=/mnt/build/eternalos python3 tests/suite/run.py --backend vm` | see below | anywhere, seconds |
| Has | sysbridge, display, input, fake battery, Wi-Fi fixture (hwsim+hostapd), suspend (needs S3 in QEMU) | display, input, mixer, backlight, real SD, real hardware; sysbridge once our image runs there | sysbridge, fake battery |
| Not run | USB power, mixer, backlight, camera, second device, button pusher, real SD/hardware | button pusher, second device, camera scene, bench AP, USB power (until `ETERNALOS_*` set), anything needing sysbridge/our image (today ROCKNIX's Azahar runs, not our image) | everything needing a display, input, hardware |

**Device**: `ETERNALOS_DEVICE_CMD` is the ssh prefix (default `ssh rgds-rocknix`; from another host
`remote ssh rgds-rocknix -- ssh -F "$BENCH_SSH_CONFIG" rgds-rocknix`, which takes the lock `/tmp/device.lock`). Azahar is started with
`/storage/azahar-home.sh`. The mixer is set to 0 before anything else (no audio ever) and both panels are blanked and Azahar killed by its recorded pid at the end.
Never fastboot, never writes a block device. Optional fixtures: `ETERNALOS_UHUBCTL='uhubctl -l 1-1 -p 2'` (charge on/off), `ETERNALOS_BUTTON_PUSHER=1`,
`ETERNALOS_SECOND_DEVICE=1`, `ETERNALOS_CAMERA_SCENE=1`, `ETERNALOS_BENCH_AP=1`. Deliberately not implemented: reaching Android by blanking the SD idblock
(it needs a `dd` to a block device, which the device rules forbid); no test needs it.

## Azahar test hook (the contract; not built, so `platform.hook` and the hook-based tests are red)
Azahar writes `/run/eternalos/state.json` about 4 times a second:
`{"applet":"home|game|power_menu|settings|...","title":"<title id>","suspended_title":"<id or null>","frame":N,"fps":F,"touch":{"x":..,"y":..}|null,"error":null|"sd_full","pid":P}`
(`frame` = presented frames, `touch` = last touch in native bottom-screen pixels, `error` = the user-visible error shown).

## Other contracts the red tests expect (each is a to-do for the teammate)
`motion.read` -> `{accel:[x,y,z] m/s2, gyro:[x,y,z] rad/s}`; `led.set {name, brightness}` / `led.get {name}` -> `{on}` (names `notif`, `charging`);
held power button (KEY_POWER >= 1 s) opens the power menu (applet `power_menu`; Power Off / Restart taps at `ui.py` constants, a guess until built);
HOME button bound (VM: key `home`; device pad: BTN_MODE); `logind` must not act on KEY_POWER itself.

## Tests (46)
platform (hook, sysbridge) · boot (HOME on both panels within the limit, clock) · game (launch, frames advance, A changes the picture, FPS over 60 s) ·
wifi (scan, join, wrong password, WPA3 refused, 3DS connection test, status bars, wireless toggle) · power (sleep/resume same frame, power menu off and restart,
HOME suspend/resume) · battery (level, charging, status-bar icon) · display (brightness store and backlight) · audio (volume store, mixer monitor) ·
clock (both directions, time zone) · screens (two panels, touch calibration) · sensors (accel, gyro) · leds (notification, charging) · storage (SD mount, full card) ·
hw (raw hardware facts, device only) · recovery (crash, hang watchdog) · local (two-device wireless) · soak (opt-in `--soak`, `ETERNALOS_SOAK_SECONDS` shortens).
`tests/*.sh` (wifi, battery, recover) are the earlier shell checks; the suite supersedes them.

## Assumptions to confirm on the first real run
VM window geometry (top x 307..973, bottom x 373..907 of 1280x800, derived from `tests/lib.sh` taps); device letterbox (top 640x384 at y 48, bottom fills 640x480);
sdmc path on ROCKNIX; Azahar default keys (A=a B=s X=z Y=x L=q R=w Start=m Select=n D-pad t/f/g/h); battery/pill probe positions (from `tests/lib.sh`).
