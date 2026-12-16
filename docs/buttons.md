# System keys (`sysbridge/buttons.py`, `devices/<id>/buttons.toml`)

Each handheld has different physical keys; the 3DS system keys must work on all of them. Profiles are **data**: adding a device
= adding `devices/<id>/buttons.toml` (plus the `"buttons": "<id>"` line in its `device.json`). No code change.

## Actions
| action | what happens |
|---|---|
| `home` | key tap on the daemon's virtual keyboard = Azahar's HOME binding (B). With a `[home]` table it fires on release (a tap shorter than the hold) |
| `power` | short press -> sysbridge `power.sleep`; held `power_long_ms` (default 1000, like a 3DS) -> tap of Azahar's Power binding (V), which opens the HOME power menu (Power Off goes to `power.off`) |
| `screenshot` | sysbridge `screenshot.take`: grim PNG of the whole layout (both screens) in `/storage/screenshots/HNI_<date>_<time>.png`, own shutter cue (synthesised, no Nintendo audio) through pw-play/paplay/aplay if present |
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

Sleep policy is not here: a short power press just calls `power.sleep`.

## Profile format
```toml
name = "Device"; verified = false          # verified = someone pressed the real keys
inherit = "qemu"                           # optional: take everything this file leaves unset
[[input]]  names = ["substring of evdev name"]  grab = true
[keys]     home = "BTN_MODE"  power = "KEY_POWER"  volume_up = ["KEY_VOLUMEUP"]   # action -> key name(s) or numbers
[home]     hold = "overlay"  hold_ms = 1000       # optional (needs a home key); hold/with actions: overlay | screenshot
[home.with] BTN_TR = "screenshot"                 # HOME + key
[timing]   power_long_ms = 1000  home_hold_ms = 1000  volume_step = 5
```
- `grab = true` grabs the device (EVIOCGRAB) and re-emits everything but the system keys through a uinput clone, so a held system
  key never reaches the game. `grab = false` is for devices that carry no game input (side keys) and the VM.
- START/SELECT and face buttons are never system keys (the loader's tests enforce it); the only game button in a profile is R,
  and only while HOME is down. `[[chord]]` is rejected by the loader.
- Profile choice: `buttons` in `/etc/eternalos/device.json`, else the first profile whose input names match a present device, else
  `qemu` with a log line. Devices sharing an InputPlumber DualSense (RG DS, RG DDS) must set `buttons`.
- Key names are in `CODES` in buttons.py (add one line for a new key; numbers work too).

## Status
| profile | state |
|---|---|
| `qemu`, `qemu-arm64` | verified by `tests/buttons.sh` (VM only; F9 home (held = overlay, F9+F8 = screenshot, the HOME scheme), F10 power, F11 screenshot, F12 overlay, volume keys) |
| `rgds` | **unverified**: names from devices/rgds.md (InputPlumber DualSense pad); gpio-keys/pwrkey names are guesses |
| `duo` | **unverified**: from docs/os-base.md, no evdev dump exists |
| `thor`, `dds` | **stubs, unverified** |

## RG DS bring-up (not run this round)
On the device: `cat /proc/bus/input/devices` (names, handlers), `evtest /dev/input/eventN` per node while pressing HOME, power
(short and 1 s), volume, and the chord keys. Put the real names in `[[input]]`, keys in `[keys]`, set `verified = true`.
Then: `journalctl -u buttons -f` shows `profile ...`, `reading /dev/input/eventN`, and one `action <name>` per press.
Check that holding HOME does not move the game cursor (grab worked) and that SELECT+START alone still reach the game.

## Tests
`python3 -m unittest discover -s sysbridge/tests` (profiles, HOME scheme, holds, fallback, actions, screenshot/overlay bridge) and
`tests/buttons.sh` (VM, QMP `input-send-event`; run after `tools/imgsync.sh`). The daemon's evdev/uinput code itself is only
exercised in the VM test.
