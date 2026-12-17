# System keys (`sysbridge/buttons.py`, `devices/<id>/buttons.toml`)

Each handheld has different physical keys; the 3DS system keys must work on all of them. Profiles are **data**: adding a device
= adding `devices/<id>/buttons.toml` (plus the `"buttons": "<id>"` line in its `device.json`). No code change.

## Actions
| action | what happens |
|---|---|
| `home` | key tap on the daemon's virtual keyboard = Azahar's HOME binding (B). With a `[home]` table it fires on release (a tap shorter than the hold) |
| `power` | short press -> sysbridge `power.sleep`; held `power_long_ms` (default 1000, like a 3DS) -> tap of Azahar's Power binding (V), which opens the HOME power menu (Power Off goes to `power.off`) |
| `screenshot` | sysbridge `screenshot.take`: grim PNG of the whole layout (both screens) in `/storage/eternalos/screenshots/HNI_<date>_<time>.png`, own shutter cue (synthesised, no Nintendo audio) through pw-play/paplay/aplay if present |
| `overlay` | sysbridge `overlay.toggle` (counter; the overlay UI watches `overlay.state`) |
| `volume_up/down`, `mute` | `audio.volume` +-5 (repeats while held), `audio.mute`; the store applies it to the mixer |

## The HOME scheme (devices without dedicated overlay/screenshot keys)
System actions never use a key the 3DS game sees; they hang off HOME, which the game never sees:
| input | action |
|---|---|
| HOME tap | HOME Menu (on release) |
| HOME held 1 s | overlay (on by default) |
| HOME + R (R pressed while HOME is down) | screenshot; the R press, repeats and release are swallowed, so the game never sees it |
| HOME + volume up/down | volume, as without HOME |
| power short / long | sleep / power menu |
A device with a dedicated key for overlay or screenshot lists it under `[keys]` instead (the Duo's screenshot key). R held *before*
HOME stays with the game (it already saw the press), HOME + R after HOME is released is plain R. There are no L+R or START/SELECT chords.

A key released after its hold time counts as the hold even when the daemon only wakes at the release (a loaded host): a long power press never sleeps, a held HOME is the overlay, not HOME.

Sleep policy is not here: a short power press just calls `power.sleep`.

## Profile format
```toml
name = "Device"; verified = false          # true = real keys pressed; "names" = device names/codes read, keys not pressed
inherit = "qemu"                           # optional: take everything this file leaves unset
[[input]]  names = ["substring of evdev name"]  exclude = ["substrings to skip"]  grab = true
[keys]     home = "BTN_MODE"  power = "KEY_POWER"  volume_up = ["KEY_VOLUMEUP"]   # action -> key name(s) or numbers
[home]     hold = "overlay"  hold_ms = 1000       # optional (needs a home key); hold/with actions: overlay | screenshot
[home.with] BTN_TR = "screenshot"                 # HOME + key
[timing]   power_long_ms = 1000  home_hold_ms = 1000
```
- `grab = true` grabs the device (EVIOCGRAB) and re-emits everything but the system keys through a uinput clone, so a held system
  key never reaches the game. `grab = false` is for devices that carry no game input (side keys) and the VM.
- START/SELECT and face buttons are never system keys (the loader's tests enforce it); the only game button in a profile is R,
  and only while HOME is down. `[[chord]]` is rejected by the loader.
- Profile choice: `buttons` in `/etc/eternalos/device.json`, else the first profile whose input names match a present device, else
  `qemu` with a log line. Devices sharing an InputPlumber DualSense (RG DS, RG DDS) must set `buttons`.
- Key names are in `CODES` in buttons.py (add one line for a new key; numbers work too).

## Keys for the on-device confirmation (SR-06)
Every key press and release of a **physical** input device (not a uinput one: those are under `/sys/devices/virtual`, `physical_input`) also goes to `/run/sysbridge-input.sock` (`ConfirmFeed`), a root-only socket. sysbridge reads the chord (L + R by default) from there for the commands that open a way into the device (`docs/sysbridge-api.md`, "On-device confirmation"). No profile change is needed; a device without L and R names its keys in `device.json` `confirm`.

## Status
| profile | state |
|---|---|
| `qemu`, `qemu-arm64` | verified by `tests/buttons.sh` (VM only; F9 home (held = overlay, F9+F8 = screenshot, the HOME scheme), F10 power, F11 screenshot, F12 overlay, volume keys) |
| `rgds` | **names verified** (`verified = "names"`, 2026-12, `cat /proc/bus/input/devices` + evtest capabilities; keys not physically pressed): pad = InputPlumber DualSense (HOME = BTN_MODE, R = BTN_TR, grabbed; its Motion/Touchpad/Headset nodes are excluded), power = `rk805 pwrkey`, volume = `gpio-keys-volume`. The physical `gpio-keys-control` / `adc-keys-home` belong to InputPlumber and are never read. `adc-keys-play` (KEY_PLAYPAUSE) is unused |
| `duo` | **unverified**: from docs/os-base.md, no evdev dump exists |
| `thor`, `dds` | **stubs, unverified** |

## RG DS: what is left
Names are done. Left: press the keys. `journalctl -u buttons -f` shows `profile rgds`, `reading /dev/input/eventN ... grabbed`, one
`action <name>` per press. Check: HOME tap opens the HOME Menu, HOME held 1 s toggles the overlay, HOME + R takes a screenshot and the
game sees no R, volume keys step the volume, power short sleeps, power 1 s opens the power menu. Then `verified = true`.

## Tests
`python3 -m unittest discover -s sysbridge/tests` (profiles, HOME scheme, holds, fallback, actions, screenshot/overlay bridge) and
`tests/buttons.sh` (VM, QMP `input-send-event`; run after `tools/imgsync.sh`). The daemon's evdev/uinput code itself is only
exercised in the VM test.
