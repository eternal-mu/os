# Microphone and motion (DS, DSi and 3DS games)

Some games listen (blow, shout, tap the mic) and some 3DS games read the gyro and accelerometer. This page is the design and the facts.
Nothing here has run on the RG DS yet (release checklist row 3 lists what to check).

## RG DS hardware (from the pinned ROCKNIX device tree `rk3568-anbernic-rg-ds.dts`, copied into the kernel by `devices/rgds/card/kernel.sh`; nothing probed on the device)
| | fact |
|---|---|
| Codec | `rk817` (`rockchip,rk817`, I2C0 0x20), card `simple-audio-card` named `rk817_ext`, I2S1; `simple-audio-card,routing` has `"MICL", "Mic Jack"`, widget `"Microphone", "Mic Jack"` (`docs/rgds-card-boot.md` Audio) |
| Capture | one ALSA capture path, the codec's left mic input `MICL`; the tree names only the **headset jack mic**. Whether a body microphone is wired to `MICL` is **not in the tree**: confirm on the device (`arecord -l`, `amixer -c rk817_ext`, speak into the body). Until then the RG DS profile should say `audio.mic.source: null` (no mic), so `device` hears silence and `blow` is the way to play |
| IMU | `invensense,icm42607p` (ICM-42607-P) on I2C2 at 0x68, no interrupt line in the tree (so polled, or ROCKNIX patch `0033-iio-imu-inv_icm42607-add-triggered-buffer-support.patch`, listed in `devices/rgds/card/rocknix-files.txt`), `mount-matrix = -1,0,0; 0,1,0; 0,0,-1` (chip face down and mirrored in x: the matrix is applied in userspace) |
| Driver | IIO `inv_icm42607` (ROCKNIX patch set, kernel 7.3.5): `/sys/bus/iio/devices/iio:deviceN`, `name` = `icm42607p`, `in_accel_{x,y,z}_raw`, `in_anglvel_{x,y,z}_raw`, `in_*_scale`, `in_accel_mount_matrix`. Attribute names follow the inv_icm42600 family and are **unverified on the 42607 driver**; `IioImu` falls back to the profile matrix and reads `_offset` when present |
| Orientation | both panels `transform = "normal"` (`devices/rgds/rgds.screens.toml`); top panel above bottom, so the natural frame is the picture frame (`rotate: 0`) |

## Microphone
One master switch and one choice, both in the settings store and the same for every system:

- `audio.mic` (bool, existing): off = every game hears silence.
- `audio.mic.input` = `device` | `blow` | `off` (existing for DS/DSi, now also read for 3DS). Row **Microphone** on the DS and DSi Audio page and on the 3DS Settings Overlay page.
- sysbridge turns both plus the profile (`audio.mic.source`, null = no mic) into **`audio.status.mic.mode`**: `device` (capture source), `blow` (steady noise, needs no mic) or `off` (silence). A device with no mic never gives `device`. `mic.active` stays: true only for `device`.
- DS and DSi: `modes/common/modelib.py` writes melonDS `Mic.InputType` 1 / 2 / 0 for device / blow / off. melonDS captures from SDL's default input, which on the card is the system's default source (WirePlumber).
- 3DS: `azahar/patches/0003-audio.patch` polls `audio.status` and sets Azahar's input type to Cubeb (device), Static (blow) or Null (off); the mic opens only when a game starts sampling. Not compiled in this change (see Left).

**Left, not built:** "blow = hold a button". `blow` is steady noise for the whole game, which suits "keep blowing" and is wrong for games that also need quiet. A hold needs the emulator to see the key (the status poll is 1 s, too slow), so it is an emulator hotkey (melonDS `HK_*` and an Azahar shortcut) that switches the input between Static and Null while held. spec for a later agent.

## Motion (3DS only; DS has no motion hardware)
`sysbridge/motion.py` reads the IMU and serves it to Azahar's existing **DSU (otherhook) client** on `127.0.0.1:26760`, so Azahar needs no motion patch.

- Profile (`/etc/eternalos/device.json`): `"motion": {"iio": "icm42607p", "rotate": 0, "mount_matrix": [[-1,0,0],[0,1,0],[0,0,-1]]}`. `iio` null or no block = no IMU: no server, no row. `rotate` = degrees clockwise the picture is rotated from the natural frame (a sway `transform`). `mount_matrix` is the fallback when sysfs has none. **The RG DS profile does not exist in the repo yet**: add this block with it.
- Setting `input.motion` (bool, default on), row **Motion controls** on the 3DS Settings **Overlay** page (the 3DS home stays at seven tiles). The page model is compiled into the applet, so the row shows on a device without an IMU too and does nothing there; hiding it per device needs a flag in the applet model (follow-up). `motion.status` returns `{available, enabled, port, rotate}`.
- The sensor is polled (100 Hz) only while a client asked for pad data in the last 5 s, so nothing runs outside a motion game. Off: the pad reads disconnected and zero.
- Azahar side: `eternalos-mode azahar-ff` also merges `modelib.azahar_motion_ini` into `qt-config.ini`: input profile 1 `motion_device=engine:otherhookudp`, address 127.0.0.1, port 26760 (and `profiles\size=1` on a first boot with no profile array). Turned off, it writes Azahar's stock motion device back, so no UDP client runs. Read at Azahar start: toggling the setting mid-game changes the data (zero) but not the device.
- Frames: IMU raw x scale, then the mount matrix, then `rotate`, giving the device frame (x right, y up the top edge, z out of the screen). On the wire: accel in g as the gravity vector in (right, out of the screen, down) axes (flat face up = (0, -1, 0)), gyro (pitch, yaw, roll) in deg/s. Derived from Azahar's frame comment (`core/frontend/input.h`) and the sign flips in `udp/client.cpp`; covered by `tests/unit/test_motion.py` (each orientation, packet layout, CRC), **signs unconfirmed on a real device**.

## Checks on the device (release checklist row 3)
1. Mic: speak and blow into the body (or headset) with a DS game that listens; `audio.status.mic.mode` is `device`; `blow` and `off` change what the game hears.
2. Motion: a 3DS game that uses the gyro (or Azahar's own input test): tilt left/right and forward/back, and confirm the directions; flat on a table must read steady. If an axis is flipped, fix `to_dsu` and its test together.
