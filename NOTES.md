# eternalos-os spike notes

**Result:** works end to end on x86_64 under QEMU/KVM. Power-on -> Azahar HOME Menu (full screen, no input) -> launch game from HOME -> frames advance, pad input changes the picture.
`tools/play.sh` proves it (cold boot, A, A, two shots 3 s apart differ, A press differs).

## Stack
- Debian 13 (trixie) minimal rootfs built from a `debian:trixie-slim` container (`stage/Dockerfile`), GPT + UEFI + GRUB, 3.5 GB sparse / 1.6 GB used.
- systemd boots `kiosk.service`: user `kiosk` (PAM session via logind, no getty/login) runs `cage -s -- azahar -f <HOME menu .app>`. cage is the only Wayland client; Azahar uses its bundled Qt6 wayland plugin.
- Azahar 2127.1.1 official `azahar.AppImage` (sha256 0338235f2391744ec4ce11b624e5d4b1ff59b344175f91d5e7d7c2c65fd59641), extracted (`--appimage-extract`) into /opt/azahar. OpenGL 4.3 core via Mesa virgl; guest renderer reports `virgl (AMD ... radeonsi)`.
- Guest has no audio device; Azahar audio output set to null.
- QEMU: q35, KVM, `-device virtio-vga-gl -display egl-headless,rendernode=/dev/dri/renderD128` (AMD iGPU), `-device virtio-keyboard-pci -device virtio-tablet-pci`, `-nic none`, serial on a unix socket, QMP on a unix socket. Disk opened `snapshot=on`, so every run is a cold boot from the baked state (`--persist` writes back).

## Files
- `build.sh` image build (needs docker, sudo for loop devices/mounts, `private/` inputs). `run.sh` boot (`--headless --shot out.png`, `--keep`, `--persist`). `tools/play.sh` end-to-end proof.
- `tools/decrypt_cia.py` CIA + NCCH decrypt, `tools/install_cias.py` writes decrypted CIAs into the NAND dir, `tools/make_title.py` installs the game as an SD title with a synthetic TMD + cloned ticket.
- `tools/qmp.py` (screendump attempt, keys, touch taps), `tools/guestshot.py` (screenshot via grim over serial), `tools/boottime.py`, `tools/ser.py` (root shell over serial).

## Findings that cost time (read before changing things)
1. **Azahar >= 2120 refuses encrypted CIAs** ("CIA is encrypted"). The firmware CIAs are retail-encrypted, so they are decrypted first with the keys from `sysdata/aes_keys.txt` (`decrypt_cia.py`). `azahar -i` starts the whole Qt GUI per file and never exits (minutes under load), so `install_cias.py` writes `title/<hi>/<lo>/content/{00000000.tmd,<cid>.app}` and `dbs/ticket.db/<tid>.<ticketid>.tik` directly (checked byte-identical to Azahar's own install for .app and .tik; TMD differs only in the content-info hash).
2. **Do not install the five LLE sysmodules** (act 3802, boss 3402, cecd 2602, frd 3202, nim 2C02). Azahar auto-loads them as LLE when present in NAND, and LLE `act` dies with `ERR:f` (PID 0xB, Module 83, Desc 351) right after failing to open `sysdata/00010038/*.dat`, which shows Azahar's "Fatal error" dialog. The HLE services work. `install_cias.py` skips them (`ETERNALOS_LLE=1` installs them).
3. **System Setup route (asked by the maintainer) was tried and does not fix #2.** There is no ini key for it: "Run System Setup when Home Menu is launched" is a GUI checkbox (Configure > System, `toggle_system_setup`) that sets a flag in the 3DS config savegame. With it set and LLE modules installed, the setup applet runs (after clicking Continue on the fatal dialog) and completes, but the next boot still hit the same act fatal and `sysdata/00010038` stayed empty. What did fix it: removing the LLE sysmodules (HLE act). The completed setup is still baked into the image (name `eternalos`, bday 1/1, no internet, no parental controls), which also removes the first-boot wizard.
   The setup wizard's 3D check needs the slider up: `factor_3d=100` in qt-config.ini (left in; harmless, render_3d stays off).
4. HOME first-boot tutorial dialogs, "new software" notice and the gift-wrapped (unwrap) new-title icon were dismissed once with taps/A over QMP and the state baked into the image.
5. The game (the test game, a decrypted NCSD) can't become a CIA with makerom ("Content 0 is corrupt"). Instead partition 0 is copied to `sdmc/Nintendo 3DS/<0*32>/<0*32>/title/00040000/0007ae00/content/00000000.app` with a synthetic TMD, plus a ticket cloned from a system ticket. HOME lists a title only if it has a ticket.
6. QMP `screendump` returns "no surface" with GL scanout (`egl-headless`, QEMU 8.2). Screenshots are taken in the guest with `grim` (cage supports screencopy) and pulled over the serial console as base64 (`guestshot.py`). Input is QMP `input-send-event` (keyboard = Azahar defaults: A=`a`, D-pad `t/f/g/h`, circle pad `i/j/k/l`, Start `m`; touch = absolute pointer taps on the bottom screen).
7. In `build.sh`, the chroot bind mounts are `--make-rslave`. A lazy unmount of shared rbind mounts once unmounted the host's /dev/pts, /dev/shm and cgroup mounts (restored by hand). Never `umount -l` them.

## Priming (not scripted)
`build.sh` produces an image that boots HOME with the first-run wizard/tutorials still pending. The shipped image was primed by hand once: `run.sh --keep --persist`, enable System Setup in Configure > System (needs the non-kiosk Azahar window: stop `kiosk`, `systemd-run ... cage -- azahar`, Ctrl+comma), walk the wizard with taps, dismiss the HOME notices, poweroff cleanly. Prime with the LLE sysmodules absent.

## Numbers
- Power-on to first HOME frame (QEMU launch -> probe sees a letterboxed non-black frame; includes OVMF + GRUB + kernel + systemd + Azahar boot): quiet host 16.2 / 17.8 / 19.0 s, median 17.8 s (guest uptime ~10.3 s of that). Under heavy host load (load avg 50-100) the same boot took 24-29 s.
- FPS not measured (Azahar FPS overlay off). Game frames advance (1.8k px differ between shots 3 s apart; menu is mostly static).

## aarch64 / Retroid Pocket Duo: what changes
- Azahar: use the aarch64 build (the official Linux release is x86_64 only; the Android arm64 build or a source build with the arm64 dynarmic/Oaknut JIT is needed). Renderer: Vulkan or GLES (Adreno) instead of virgl GL 4.3.
- Boot chain: no UEFI/GRUB. Qualcomm ABL/fastboot with a kernel + DTB for the Duo (vendor kernel, Adreno via msm/freedreno or the vendor KGSL userspace blob), Android-style boot image. Userspace (Debian arm64 + cage + Azahar) carries over; the `decrypt_cia.py`/`install_cias.py` pipeline is arch independent.
- Two screens: **done in the VM, see `docs/screens.md`** (sway, separate windows, per-device screen map). Original plan: cage is single-output here and Azahar draws both 3DS screens in one window. On the Duo the two panels are two DRM outputs: run Azahar with its "separate windows" layout (secondary display layout) and pin each window to an output (cage can't; use sway/labwc with output rules, or a tiny wlroots compositor), or use `Layout_SecondaryDisplayLayout` and a compositor that maps the secondary window to the lower panel. Touch input of the lower panel must map to that output.
- Input: the Duo's built-in gamepad (evdev) replaces the QMP keyboard; map to Azahar's controller bindings; the 3D slider (`factor_3d`) and the HOME button need bindings.
