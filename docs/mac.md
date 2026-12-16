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

Both builds use the same screen map, renderer and transition. The top panel
traces the ribbon, brings up the controls, then sends a soft highlight
around the loops. A small travelling light on the lower panel indicates activity.
A single panel gets the mark. Boot is silent.

- `stage/splash/front.png` is a trimmed 768 px copy of the front render of the
  approved 3D model. Recreate it with
  `git -C ~/GitHub/marketing show 99aadc6:models/upstream/assets/front.png | convert - -trim +repage -resize 768x -strip -depth 8 stage/splash/front.png`.
- `stage/splash/build.sh devices/qemu.screens.toml OUT` builds for the container's
  architecture. Use the trixie tools image and substitute the rgds map for DSI.
  Python bakes only the two moving rectangles. Each pixel stores BGR plus a
  position on the ribbon, shared by the reveal and highlight. At 640×480
  the two patches total 152,628 bytes. The C renderer uses monotonic time
  and skips missed frames. The early service writes to dumb buffers and
  flushes virtual outputs for virtio. Physical DSI panels scan out directly.
- The serial-console kernel command line disables DRM fbdev emulation so
  fbcon cannot repaint the panels when the compositor opens its VT.
  `eternalos-session` signals the KMS service to drop master. It retains the
  framebuffer handles until the fade ends. The compositor reuses the
  animation epoch, so a delay skips ahead instead of restarting the reveal.
- The shared object in `/usr/local/lib` is loaded only for sway or cage. It
  adds a scene layer when the compositor creates each output, before the
  first render. This uses the unstable **wlroots 0.18** ABI pinned by trixie.
  Recompile against the compositor's headers when changing releases. Keep
  an unmodified compositor available for recovery by omitting LD_PRELOAD.
- The first NDM ResumeDaemons line arms a small client texture probe on
  each output. Both panels fade together over 350 ms once HOME is visible.
  If the marker is missing, probes start after 40 s. For GPU surfaces without
  usable readback, allow two seconds after the first visible sibling, or
  give up after 150 s if neither panel can be read. The boot timer waits
  for the fade to finish and measures the top panel.
- Check with `run.sh --two-screens --keep` and `tools/splashwatch.py` on
  the QMP socket. Compare both heads across startup, including before
  Wayland is up. The splash service logs its first frame and achieved
  update rate. The compositor logs per-output readiness and fade timestamps.
- `tests/splash-gap.sh` boots the two-screen VM and samples both heads over QMP; any frame after the first splash pixel with
  more than 50% black pixels (every channel < 8; splash frames have under 5%) fails. It is red on main: one or two black
  samples (0.01-0.1 s, 54-100% black, either head, about 2 boots in 3) around guest t = 5.4-6.0 s, when sway takes over.
- Handoff timeline (guest clock, Mac VM): splash starts 1.0-1.6 s; kiosk.service (sway) starts about 5.2 s; the splash drops
  master about 0.1-0.5 s later; sway's first commit lands about 0.15 s after its outputs exist; HOME ready about 15 s, fade 0.35 s.
  With `drm.debug=0x14` the kernel shows, at sway's first commit, `[CRTC:43:crtc-1] mode changed` then `disable_outputs` and
  `crtc_set_mode`: a full modeset of Virtual-2 (bottom) while Virtual-1 commits without one. virtio-gpu blanks the scanout
  during that modeset. Not yet fixed. Ruled out: a modeset commit without a buffer (sway's commits all carry one, bits
  BUFFER|DAMAGE), damage-only uploads (forcing full damage on the first six commits changed nothing), and the splash picking a
  different 60 Hz timing for Virtual-2 (both timings still modeset). Next: dump `/sys/kernel/debug/dri/0/state` before sway
  to compare crtc-1's mode with the one wlroots sets.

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
