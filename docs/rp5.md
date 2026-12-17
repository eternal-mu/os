# EternalOS on the Retroid Pocket 5: the first device run (prepared 2026-12-17)

Status: **prepared, not run.** Nothing here was read from the device. Every fact that is not from the maker's published spec or a cited source is marked
**unverified**, and the first boot confirms or corrects it. Background and sources: `docs/spikes/rp5-bringup.md` (boot path in section 1, hardware in section 2).

Decided (Kyle, 2026-12-17): first boot is ROCKNIX's SM8250 image on a **spare** microSD card, started through Retroid's stock Vol+ boot menu. No ABL or
OpenABL, no write to the internal storage, Android untouched. Dual-screen homes on the one panel are **swappable only**: one screen full size, a button flips
top and bottom, no stacked layout. Single-screen homes (the PSP home) use the panel directly.

## 1. What is already in the repo (no device needed)
| Piece | File | State |
|---|---|---|
| Device profile | `devices/rp5/device.json` | capabilities `psp-home`, `3ds-home`, `dsi-home`, `ds-home`; one 1920x1080 screen; `swap_one_screen`; paths and names **unverified** |
| Screen map | `devices/rp5.screens.toml` | one output (`DSI-1`, 1920x1080, **unverified**); no `[bottom]`, so `tools/screens_conf.py` sets `one_screen` |
| Buttons | `devices/rp5/buttons.toml` | stub, `verified = false`: pad and key names are placeholders until `evtest` |
| Swap policy | `modes/common/swapview.py` (tests `modes/tests/test_swapview.py`) | flip, touch routing, top first at start, the gate |
| Emulator settings | `modes/common/modelib.py` (`build_config(view=)`, `azahar_view_ini`) | melonDS: one window, TopOnly or BotOnly; Azahar: SingleScreen layout |
| Flip button | `devices/rp5/buttons.toml` + `sysbridge/buttons.py` | HOME + L = `swap_screens`; HOME + R = screenshot as on every device |

### How the swap layout behaves
- The DS family homes (3DS HOME Menu, DSi Menu, DS menu) show **one screen at a time**, 4:3, centered, pillarboxed on the 16:9 panel (1440x1080 at x = 240).
- The **top screen shows at start**, every start, whatever was shown last. A home start resets `screen.swap` to false.
- HOME + L flips. The flip toggles `screen.swap` (Azahar already follows that key live) and taps melonDS's swap key (N, `HK_SwapScreens`).
- Touch counts for the bottom screen **only while it is shown**, and only inside its picture; the pillarbox bars and the whole panel while the top screen shows are not touches for the game. The emulators do that hit test themselves; `swapview.route_touch` is the rule they are checked against.
- The gate (`swapview.active`) needs all three: `swap_one_screen` in `device.json`, no `[bottom]` in the screen map, at most one compositor output. The RG DS has two panels in its map, so it stays as it is, even if only one output is up.

## 2. What Kyle does (one sitting, about 15 minutes)
1. A **spare** microSD card (it is wiped; use nothing that holds data). Download ROCKNIX's SM8250 image for the Retroid Pocket 5 from rocknix.org (`.img.gz`). Check the file name says SM8250 / RP5.
2. Write the image to the card from the Mac or any computer (Balena Etcher, or `gunzip -c <image>.img.gz | sudo dd of=/dev/rdiskN bs=4m` after `diskutil unmountDisk`). Triple-check the disk number: the target is the card, never the internal disk.
3. Power the RP5 off. Insert the card.
4. Power on while holding **Vol+** until the small-text boot menu shows. Pick the **Retroid Pocket 5** entry. (Per the rp5-dualboot guide Android stays the default; the Retro Game Corps guide says the card always wins. **Unverified** which applies to this unit: note what happens.)
5. Let ROCKNIX do its first boot (it splits the card into a small FAT `ROCKNIX` and an ext4 `STORAGE`; this takes a few minutes). If the screen is dark or sideways, say so: it is a panel-variant or transform question (section 3).
6. Connect it to Wi-Fi (ROCKNIX settings) and turn SSH on, then tell the keeper the IP. Leave the pad idle until asked to press things.
7. To go back to Android: hold power, reboot, do not hold Vol+. Pull the card.

the keeper does **not** touch the RP5 over adb in this run: Android's storage is not part of any step here.

## 3. What the keeper reads (over SSH on ROCKNIX; read-only except the last line)
| Read | Command | Fills in |
|---|---|---|
| Kernel | `uname -r` | which kernel the card's userland must match |
| Board | `cat /proc/device-tree/model; tr '\0' '\n' < /proc/device-tree/compatible` | the DT model (Visionox panel variant or not) |
| Outputs | `swaymsg -t get_outputs` | the connector name, mode and transform for `devices/rp5.screens.toml` |
| Touch | `swaymsg -t get_inputs`, `cat /proc/bus/input/devices` | `[touch] bottom` in `rp5.screens.toml`, `inputs.pointer` |
| Pad and keys | `evtest` (each device; ask Kyle to press each button once, then HOME, power, Vol+, Vol-) | `devices/rp5/buttons.toml` names and key codes, the face-button layout (the A/B/X/Y positions are **unverified**) |
| GPU | `vulkaninfo --summary` | that Turnip is the driver (Adreno 650); the Vulkan version |
| Power | `ls /sys/class/power_supply; cat /sys/class/power_supply/*/{type,capacity,status}` | `battery.path` |
| Backlight | `ls /sys/class/backlight` | `backlight.path` |
| Audio | `aplay -l`, `amixer`, `evtest` on the jack switch | `audio.mixer.card`, `audio.jack.name` |
| Suspend | one `systemctl suspend` (ask Kyle first; note whether the screen, pad and sound come back) | the sleep hook's behavior (`docs/sleep.md`) |

Then the keeper corrects `devices/rp5/device.json`, `devices/rp5.screens.toml` and `devices/rp5/buttons.toml` (dropping `verified = false` only for what was read), and records the answers in `docs/rp5.md`.

## 4. How EternalOS gets onto the card without writing Android's storage
Everything lands on the spare card. The internal storage and Android's partitions are never mounted by the keeper. The plan, in order, each step **unverified** until tried:

1. **Where it can live.** After ROCKNIX's first boot the card holds a FAT `ROCKNIX` partition (kernel, DTB and the squashfs `SYSTEM`) and an ext4 `STORAGE` partition (ROCKNIX's `/storage`). The FAT partition is readable and writable from the Mac; the ext4 one is not.
2. **Stage the files on the card's `STORAGE`** over SSH/rsync from the build host: the EternalOS system image (`system-arm64`, the shared image) and the RP5 device layer (`devices/rp5/device.json` as `/etc/eternalos/device.json`, the screen map, the buttons profile) in `/storage/eternalos-test/`. Nothing replaces ROCKNIX yet; it still boots as shipped.
3. **First EternalOS boot, still ROCKNIX's kernel.** The kernel and its modules, firmware and Mesa come from ROCKNIX; EternalOS supplies the userland. Two ways to start it, to be chosen after step 3 of section 3 shows what ROCKNIX's boot allows:
   - run the EternalOS rootfs from `STORAGE` under ROCKNIX's kernel (a `chroot` or `switch_root` from a ROCKNIX shell, with `/lib/modules`, firmware and the GPU stack bind-mounted from ROCKNIX), or
   - replace the card's `SYSTEM` file with an EternalOS squashfs that carries ROCKNIX's modules and firmware (keep the original as `SYSTEM.rocknix` so the card can be put back by renaming two files).
   Nothing about either is tested; the first is reversible by rebooting, so it goes first.
4. **Games and saves** live on a games partition or a folder on `STORAGE` labeled for EternalOS (`ETERNALOS` is the exFAT label on the RG DS card; the RP5's layout is not decided).
5. Anything that would write the boot chain (OpenABL, ABL partition, internal install) is **out of scope** for this run and needs Kyle's go-ahead after a full backup.

## 5. What the first device run must confirm
Board and boot: the Vol+ menu entry works and Android stays untouched; kernel version; DT model; which boot-menu behavior applies.
Screen: connector name, mode, transform (portrait native panel?) and the 16:9 pillarbox look in each emulator; the panel variant.
Input: pad and key names and codes; HOME, power, volume; the touch controller name, and that its taps map to the one panel.
Swap layout: top screen first on every start; HOME + L flips in melonDS (does `HK_SwapScreens` swap a TopOnly view, **unverified**) and in Azahar (is `layout_option` value 1 SingleScreen in the shipped build, **unverified**); touch lands on the bottom screen only while it shows; the RG DS is unaffected (checked in the tests, not on a device).
Speed and drivers: Turnip from `vulkaninfo`; Azahar and melonDS speed (unmeasured); PSP home speed.
Power: battery path and gauge, charging, backlight, audio card and jack, one suspend and resume.
