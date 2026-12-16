# ds-os dev host: Apple-silicon Mac

The Mac is arm64 like the RG DS, so the guest is an **arm64 Debian image with an arm64 Azahar**, run under QEMU with **HVF**
(native speed, no emulation). Everything Linux-y (apt, the Azahar compile, image assembly) runs in a **colima** container VM,
so the build needs no root, no loop devices and nothing outside Homebrew. (Chosen over a hand-managed Linux VM: `stage/Dockerfile`
is reused as is, `mke2fs -d`/`mcopy` build the disk without mounts, and colima is one `brew install`.) The Linux/x86 path is untouched;
`run.sh` hands over to `host/mac/run.sh` on macOS.

## Setup from scratch
```
brew install qemu colima docker          # qemu is probably there already; colima = the Linux VM for containers
mkdir -p ~/eternalos/work ~/eternalos/private-src   # work dir (~15 GB with caches) + your own 3DS files (dir mode 700)
```
Settings (defaults in `host/mac/env.sh`, override in the environment):
- `ETERNALOS_WORK` (default `~/eternalos/work`): image, VM sockets, screenshots, Azahar source/binary, caches. Also `$R` for `run.sh`, `tools/*`, `tests/*`.
- `ETERNALOS_PRIVATE` (default `~/eternalos/private-src/mnt/build/eternalos/private`): **your own** system files and game, the Linux layout
  `fixes/{nand,sdmc,sysdata}/ america/*.cia game/game.3ds`. Read-only input; the only copy is the one baked into your local image.
  Keep `$ETERNALOS_WORK` and the image out of git, shares and logs. The Linux `build.sh` reads the same setting (default `$R/private`).

## Build (one command, ~15 min first time, under 1 min after)
```
host/mac/build.sh        # starts colima if needed; --azahar-only to stop after the compile; --jobs N
```
Steps: Azahar 2127.1.1 + `azahar/patches/*.patch` built for arm64 in Debian trixie (ccache volume `eternalos-ccache`, build volume
`eternalos-azahar-build`; output `$ETERNALOS_WORK/azahar-out/azahar`, plus `runtime-packages.txt` = the apt libs the guest installs) ->
firmware+game into `$ETERNALOS_WORK/userdata` (`tools/userdata.sh`, shared with Linux `build.sh`) -> rootfs from `stage/Dockerfile`
(amd64 kernel/grub swapped for arm64, plus sysbridge, NetworkManager/hostapd/hwsim bits, `stage/overlay`) -> `$ETERNALOS_WORK/out/eternalos.img`
(GPT, 200 MiB ESP with a standalone GRUB EFI, ext4 root labelled `eternalos-root`; 4.5 GB sparse, ~1.6 GB used).

## Run
```
host/mac/run.sh --headless --shot home.png      # cold boot, prints power-on -> first HOME frame, screenshots, powers off  (same as ./run.sh on a Mac)
host/mac/run.sh --headless --keep               # leave running; QMP $ETERNALOS_WORK/qmp.sock, serial $ETERNALOS_WORK/ser.sock
source host/mac/env.sh; tools/qmp.py $R/qmp.sock tap X Y;  tools/gx.py 'cmd'   # drive it; tests/wifi.sh works the same way
```
The disk is opened `snapshot=on` (every boot is cold from the baked state; `--persist` writes back).
Differences from Linux: `-machine virt -accel hvf`, edk2 UEFI from Homebrew, console is `ttyAMA0` (PL011), `virtio-gpu-pci`
with **no GL**: Homebrew's QEMU has no virglrenderer/egl-headless, so the guest renders with Mesa llvmpipe (CPU). HOME is fine;
a heavy game will be slower than on the Linux box's virgl GPU path.

## Numbers (M2 Pro, 4 vCPU, 4 GB guest)
Power-on to first HOME frame (includes UEFI): **18.2 / 18.8 / 18.9 s** (guest uptime 12.7-13.3 s) with a warmed user dir (`host/mac/warm.sh`);
23.6-26.8 s on a freshly built image with no warm-up. Linux x86 KVM: about 19 s (median 17.8). Azahar compile: ~12 min with 8 jobs.

## Boot splash
Both panels show the infinity mark (top) on a plain `#0B0814` background (bottom plain) from early boot until HOME has drawn, then HOME fades in over ~350 ms. No sound.
- **Early stage: `eternalos-splash`** (`stage/splash/eternalos-splash.c`, started by `eternalos-splash.service` at sysinit, guest uptime ~1.7 s): a ~100-line DRM/KMS client that paints
  a dumb buffer per connector and sets the mode itself. Chosen over plymouth (needs initramfs/theme plumbing, one display) and a Wayland client (the compositor
  only starts ~7 s in): it is the lightest thing that reaches both panels, needs only libdrm, and the connector names/modes come from the device profile.
  It drops DRM master so sway can take over, and exits when `/run/eternalos/splash-done` appears.
- **Hand-over: sway.** Its background is the same picture (`output <top> bg splash-top.png`), the Azahar windows start at `opacity 0` and `eternalos-splash-fade`
  steps them to 1 over `FADE_MS` once Azahar's log shows the HOME Menu's first NDM call (+0.3 s settle; give-up after 40 s). Sway's modeset blanks the panels for
  ~2 s (llvmpipe VM, Azahar starting at the same time) before swaybg paints, so the mark flickers off/on once there.
- **Build-time assets:** `tools/splash_render.py <favicon.svg> devices/<dev>.screens.toml <rootfs>` renders the mark (from `$ETERNALOS_BRAND`, default `~/eternalos/brand/favicon.svg`;
  nothing is copied into the repo) to PNG + raw per panel, using the toml's output names, modes and transforms, and writes `/etc/eternalos/splash.conf`.
  A new device needs only its `.screens.toml`. `host/mac/build.sh` bakes `DEVICE` (default `qemu`) and now also installs the sway two-screen session from `devices/`.
- **Check:** `host/mac/run.sh --two-screens --keep` plus `tools/splashwatch.py $R/qmp.sock <dir> $(cat $R/t0) 30 1,12,21,24` (screendumps both heads over QMP).
  M2 Pro VM: first splash pixel 8.7-9.0 s after QEMU starts (about 6.9 s of that is edk2; guest uptime 1.7 s), black gap when sway starts, fade 0.39-0.43 s.
- Also fixed: `eternalos-azahar dual` never got the separate-windows layout (its `sed` matched nothing in a config without `[Layout]`); it appends the key now.
- Limits: the HOME-drawn trigger is a log marker, not pixels (they cannot be read through a transparent window); `firstframe`'s HOME probe still reports after the fade.
  The single-output `cage` path has no splash fade.

## Priming and what does not work yet
- The kiosk's 20 s sd_notify watchdog kills Azahar under QEMU + llvmpipe (every ~20 s, black screen). The Mac image carries a drop-in
  (`/etc/systemd/system/kiosk.service.d/mac.conf`, `WatchdogSec=0`, from `host/mac/Dockerfile.rootfs.tail`).
- The first-run HOME dialogs (Theme Shop notice, notifications) reappear every boot. On Linux they were dismissed by hand once and the
  state baked in; on the Mac, dismissing them (taps over QMP, poweroff) did not stick (cause not found; Azahar segfaulted once on Ctrl+Q).
  Easiest fix: copy the Linux image's `/home/kiosk/.local/share/azahar-emu` to `$ETERNALOS_WORK/primed/azahar-emu`; `build.sh` then
  bakes it in (`save-primed.sh` does the reverse, extracting that dir from the Mac image).
- `tests/wifi.sh` on the Mac: the 7 sysbridge/hwsim checks pass (scan, status, wrong password, WPA3 refuse, rfkill, idle pill); the 7
  UI-driven ones (ScanAPs, save profile, join, pill, re-join) fail. Not diagnosed: the HOME dialogs above likely eat the first taps,
  and llvmpipe timing may need longer `TAPWAIT`. (The base branch already had 3 checks failing on Linux.)
- Game launch from HOME (`tools/play.sh`) not tried: the game tile was not found on HOME's first pages.
- Colima VM disk is capped at 60 GB (sparse); keep `$ETERNALOS_WORK` and `~/.colima` off backups.
