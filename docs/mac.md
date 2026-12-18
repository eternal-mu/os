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
opens the Fold and settles into the Outfit lockup in 1.2 seconds. A small
travelling light on the lower panel indicates activity. Boot is silent.

- Run `python3 tools/brand/fold3d/bake.py` with Blender, Pillow and librsvg to
  regenerate the pose sheet and outlined wordmark. HOME uses the same rig.
- `stage/splash/build.sh devices/qemu.screens.toml OUT` builds for the container's
  architecture. Use the trixie tools image and substitute the rgds map for DSI.
  Python bakes only the two moving rectangles. Each pixel stores BGR plus a
  highlight phase. The 24 top poses and lower bar together fit in 2 MB at
  640×480. The C renderer uses monotonic time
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
- `tests/splash-gap.sh` boots the two-screen VM and fails on either of two things. (1) The compositor's handoff line
  (`splash handoff <output> adopted|modeset`, from `overlay.c`): wlroots must adopt the CRTC mode the splash left, else its
  first commit is a kernel modeset (`mode changed`, `disable_outputs`, `crtc_set_mode`) that blanks the panel. (2) Any head
  more than 50% black (every channel < 8; splash frames have under 5%) for 0.1 s or longer after the splash first shows.
- Cause, found with `drm.debug=0x14` and `debugfs/dri/0/state`: wlroots opens the card with the aspect-ratio client cap, so the
  connector's Virtual-2 mode carries `PIC_AR_4_3` (flags `0x8000a`); the splash did not set the cap, so its CRTC mode had
  flags `0xa`. wlroots adopts the CRTC's current mode only on a byte-for-byte match (`connect_drm_connector`), so Virtual-2
  had no current mode and its first commit modeset. Virtual-1's mode has no aspect bits and always matched. Fix:
  `drmSetClientCap(DRM_CLIENT_CAP_ASPECT_RATIO)` in the splash before it reads modes.
- Numbers (Mac VM, guest clock): before, Virtual-2 modeset at sway's first commit (about 5.3 s, one 0.01-0.1 s black sample on
  either head in about 2 boots in 3, `mode changed` in dmesg); after, `adopted` on both panels, no kernel modeset after the
  splash's own, 5 of 5 test runs pass (red on the old splash). What remains is a 40-50 ms single-frame blip in some runs:
  a fresh swapchain buffer scanned out part drawn by llvmpipe, 55-100% black. Forcing full damage and pre-filling new buffers
  with the splash colour did not change it; it is tolerated by the 0.1 s rule. Not seen on a GPU path: check on the RG DS.
- Handoff timeline (guest clock, Mac VM): splash starts 1.0-1.6 s; kiosk.service (sway) about 5.2 s; the splash drops master
  0.1-0.5 s later; sway's first commit about 0.15 s after its outputs exist; HOME ready about 15 s, fade 0.35 s.

## Priming and what does not work yet
- The kiosk's 20 s sd_notify watchdog kills Azahar under QEMU + llvmpipe (every ~20 s, black screen). The Mac image carries a drop-in
  (`/etc/systemd/system/kiosk.service.d/mac.conf`, `WatchdogSec=0`, from `host/mac/Dockerfile.rootfs.tail`).
- The first-run HOME dialogs (Theme Shop notice, notifications) reappear every boot. On Linux they were dismissed by hand once and the
  state baked in; on the Mac, dismissing them (taps over QMP, poweroff) did not stick (cause not found; Azahar segfaulted once on Ctrl+Q).
  Easiest fix: copy the Linux image's `/home/kiosk/.local/share/azahar-emu` to `$ETERNALOS_WORK/primed/azahar-emu`; `build.sh` then
  bakes it in (`save-primed.sh` does the reverse, extracting that dir from the Mac image).
- **Primed state for `tests/home-cycle.sh` (2026-12-16).** The test needs an image whose HOME and test-game first-run state is already dismissed, so
  no run sees a pop-up. Recipe (done once per image, in a private copy of `$ETERNALOS_WORK`): `run.sh --headless --keep --persist`; on HOME tap the
  Theme Shop tutorial away (X at the bottom left), close the "new notifications" box (Close), tap each gift tile and Unwrap (the test game and
  the settings app), Open the test game and step through its dialogs (Next ..., Cancel on the SpotPass question, OK, Solo Play), press HOME and
  A on "Software suspended", resume, HOME again, Close, OK; wait ~40 s so late notifications arrive and are dismissed; `gx.py poweroff`.
  The persisted image is the primed state: tile page = the game's page (HOME remembers it), gifts unwrapped. **Run `e2fsck -fy` on its root
  partition before booting it** (the image has no journal and `fsck.mode=skip`: after a persisted run the block-bitmap counts are off, udev
  fails and the boot sits in emergency mode). `save-primed.sh` + `build.sh` bake the same state into a rebuilt image. The test finds the
  game from the installed title list (sdmc `title/00040000/*` minus the settings app), touches tiles one at a time and accepts only the
  `PrepareToStartApplication` line with that title id. `VM_MEM` (default 4096) sets the guest RAM: at 4 GB Azahar is OOM-killed when HOME opens over the game (anon-rss 3.68 GB at the kill).
  Measured at 6 GB: game running VmHWM 3.45 GB, HOME over the game VmHWM 3.83 GB (anon 3.56 GB), HOME alone 2.23 GB; cage 0.13 GB, everything else <20 MB each; no swap, no zram.
  This is a device risk (RG DS has 2956 MB), not fixed here: the test just uses 6144.
- `tests/wifi.sh` on the Mac: the 7 sysbridge/hwsim checks pass (scan, status, wrong password, WPA3 refuse, rfkill, idle pill); the 7
  UI-driven ones (ScanAPs, save profile, join, pill, re-join) fail. Not diagnosed: the HOME dialogs above likely eat the first taps,
  and llvmpipe timing may need longer `TAPWAIT`. (The base branch already had 3 checks failing on Linux.)
- Game launch from HOME (`tools/play.sh`) not tried: the game tile was not found on HOME's first pages.
- Colima VM disk is capped at 60 GB (sparse); keep `$ETERNALOS_WORK` and `~/.colima` off backups.

- A Mac image without `.firstboot-installed` in the Azahar directory opens Azahar with no title (`firstboot.py home-app` is empty): one log line, no frame.
  `host/mac/mkimage.sh` writes the marker and `tools/imgsync-mac.sh` adds it to an older image that has HOME installed.
- `tools/imgsync-mac.sh` flushes only its own mount (`sync -f /m`): a bare `sync` waits for every filesystem in the colima VM, and one wedged container (a hung `mkdisk.sh`) blocks it for good.

## VM on the Mac (shared harness)
Every `tests/*.sh` VM check runs on the Mac (QEMU + HVF, arm64 guest) without you building anything. One build is **SHARED** under
`~/eternalos/work/shared` (system image `img-out/disk-qemu-arm64.qcow2`, the monolithic `out/eternalos.img`, Azahar, melonDS, applets, forwarder template,
the builder VM). **Never rebuild, move or delete it** (not in cleanup either): `tools/vm-ready.sh` is the only thing that touches it.
- `tools/vm-ready.sh` prints the ref and input hash the shared build comes from and exits 0 when it is ready. It rebuilds only when the git tree
  hashes of the build inputs on `REF` (default `origin/main`) changed since the last build (an unrelated commit does not rebuild), under a lock
  (`mkdir` + pid: a second caller waits for the first build, ~25 min warm, 60 cold; a dead owner's lock is taken over). `--check` never builds
  (exit 3 = stale), `--force` rebuilds, `--stamp` records a manual build of the same inputs. The build log is `shared/build.log`.
- `tools/vm-ready.sh --private NAME` makes `~/eternalos/work/NAME` (APFS clones of the shared outputs: free until written, so every run has its own copy)
  and prints the exports. **One line to start a VM test:**
  `cd <checkout> && eval "$(tools/vm-ready.sh --private $(basename $PWD))" && tests/<name>.sh   # ETERNALOS_WORK, DISK, SHOTS set; a VM test needs nothing else`
  Run VM tests one at a time (4 vCPU + 4 GB each; two at once slow each other's timing checks). Delete your private dir when done
  (`find ~/eternalos/work/NAME -mindepth 1 -delete`); the shared one stays.
- Needs on the Mac: `brew install qemu colima docker coreutils`, colima started (`host/mac/build.sh` does it), the user's own files under `~/eternalos/private-src`
  (never in the repo, screenshots or logs: screenshots go to `$SHOTS`, outside the repo). Everything the tests mount must sit under `~/eternalos/work` (the colima mount).
- Image choice per test: the **shared system image** (`DISK=...`, what the device runs; 7-partition test disk): modes (`SHARED=1`), games-vm, forwarders-vm, applets-vm,
  storage-grow. The **monolithic image** (`$ETERNALOS_WORK/out/eternalos.img`, `host/mac/run.sh`): the rest.

### Which VM scripts pass on the Mac (2026-12-16, HVF, M2 Pro, shared build of branch `eternalos-vm-batch`)
| Script | Result | Image | Note |
|---|---|---|---|
| `modes.sh` (`SHARED=1`) | 36/36 | shared disk | needs the card copy of the 3DS files (`modes-disk.sh` puts one real package + `aes_keys.txt` in `system/3ds`) |
| `mode-transition.sh` | 32/32 | monolithic | |
| `fast-forward.sh` | 6/6 | monolithic | |
| `melonds-hooks.sh`, `ds-dsi-applets.sh` | 25/25, 36/36 | monolithic | |
| `storage-grow.sh`, `splash-gap.sh`, `zram-vm.sh`, `ssh.sh`, `update-saves-vm.sh`, `overlay.sh` | all pass | mixed | |
| `sleep.sh`, `power.sh` | pass, S3 part skipped | monolithic | S3 (suspend-to-RAM) does not exist on QEMU's arm64 `virt`: **device only** |
| `system-update.sh` | 15 checks pass, then aborts at step 5 (`screenshot transfer failed` while the install dialog is up) | monolithic | not diagnosed; steps 1-5 (install staged, reboot_required) pass |
| `games-vm.sh`, `forwarders-vm.sh`, `applets-vm.sh`, `home-cycle.sh` | HOME-tapping checks fail, the rest pass | shared disk | **need a primed HOME** (the Theme Shop / notification pop-ups dismissed once, `Priming` above); no primed user dir exists yet, so they see the dialogs |
| `firstboot.sh` | ported, not yet run on the Mac | monolithic | the image edit goes through `tools/img-edit.sh` (container loop mount on the Mac, `losetup` on Linux); `tests/firstboot/img-edit-test.sh` covers the helper with fakes. Needs `IMG_EDIT_EXTRA_RO` = your private files dir (set by the script from `PRIV`; `PRIV=~/eternalos/private-src/mnt/build/eternalos/private`) |
| `confirm-vm.sh`, `poweroff-screen.sh` | pass (2026-12-18, after `tools/imgsync-mac.sh`) | monolithic | `imgsync-mac.sh` lays down what `imgsync.sh` does (modes, usbbridge, games, device key profiles, `buttons.service`, the first-boot install marker); `poweroff-screen.sh` waits for HOME instead of a fixed time |
| `buttons.sh`, `adb.sh` | Linux only | | `adb.sh` needs `dummy_hcd` + configfs + FunctionFS (a Linux kernel); `buttons.sh`: see its header |
| music (`music-vm.sh`) | not on main yet | | |
**Device only** (the RG DS run): S3 suspend and the RTC wake, the real DWC3 USB gadget (usbbridge/adb/ssh over USB), real panels (brightness, 60 fps, colour), the hardware buttons and lid, audio out. Private screenshots stay in `$SHOTS`.
