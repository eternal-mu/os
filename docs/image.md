# Shared system image and per-device boot pieces (2026-12-16)

One read-only **system image** for every device, one small **boot piece** per device. Built on top of
`docs/os-base.md` (own Debian userland on the OpenABL/ROCKNIX/Armada device layer). Compatible with the A/B plan in
`docs/ota.md` (the names below are the ones it uses: `system_a/b`, `boot_a/b`, one slot flag).

## What was built and proven (arm64 VM, Apple silicon, hvf)
`tools/build-vm.sh image arm64` builds in a Debian 13 arm64 VM under qemu (no Docker, no root on the host):
`system-arm64.img` 232.8 MiB (squashfs, zstd), boot piece `qemu-arm64`, a test disk, and boots it. Power-on to first HOME
frame with two virtual outputs: **25.4 / 23.1 s** on the first two boots (shader cache cold), **13.5 / 13.9 / 13.6 s,
median 13.6 s** afterwards (guest uptime 7.8 s of that; includes UEFI and GRUB; software GL, llvmpipe, 4 vCPU 4 GB).
`tools/test-two-screens.sh` (run with `RUN=tools/run-arm64.sh`): top screen on Virtual-1, bottom on Virtual-2, top
panel's touch disabled: PASS. The tap checks fail because the HOME state is not primed (first-run dialogs cover the
bottom screen; the old x86 image was primed by hand and priming is still not scripted, `NOTES.md`).
Not run: amd64 (`ARCH=amd64` is wired through the scripts, no x86 builder here), the A/B flip, the rgds and duo pieces on
hardware.

## Partition layout (GPT, names are the contract)
| # | GPT name | Content | Size (test disk) | Written by |
|---|---|---|---|---|
| 1 | `esp` | FAT. Boot loader files and the **slot flag** (`eternalos/grubenv` on qemu, `eternalos/env.txt` + `boot.scr` on the RG DS). Outside both slots, one copy. | 64 MiB | installer |
| 2 | `boot_a` | FAT image of the device's boot piece | 256 MiB | installer, then OTA |
| 3 | `boot_b` | same, other slot | 256 MiB | OTA |
| 4 | `system_a` | the shared system image, **raw squashfs** written at the start of the partition | image + 512 MiB (rounded to 16 MiB): room for a bigger image in a later OTA, because the partitions never move (empty slot space is zeros, it compresses away) | installer, then OTA |
| 5 | `system_b` | same, other slot | same | OTA |
| 6 | `data` | ext4 label `eternalos-data`: OS state only (`/home`, `/var`, sysbridge settings, OTA state, queued bug reports). **Fixed 4 GiB**, never grows, never touched by OTA. Why 4 GiB: Azahar's user dir (`/home/kiosk/.local/share/azahar-emu` = `/data/home`) holds the 3DS NAND and `sdmc`, so every title the user installs (CIA) lands here, plus OTA state and queued reports. melonDS's DSi NAND work copy and SD folder live on `games` (`/storage/eternalos`), which grows with the card, so they do not count. The size can never change after cards ship | 4 GiB | installer |
| 7 | `games` | **exFAT, volume label `ETERNALOS`, always the LAST partition.** What the user handles with a card reader (Windows and macOS cannot read ext4): mounted at `/storage/eternalos`. First boot grows it to fill the card | 1 GiB in the shipped image (so files can be copied onto it before the first start), then the rest of the card | installer; first boot grows it |

### The `games` volume (contract with Connect and first-boot setup)
Mounted at `/storage/eternalos` (exFAT, `uid/gid` 1000). Folder names are fixed:
`system/3ds`, `system/ds`, `system/dsi` (the user's own system files), `games/3ds`, `games/ds`, `games/dsi`, `saves/`, `updates/` (signed
update files for a manual update), `screenshots/`, `reports/` (queued bug reports may also stay on `data`).
`/etc/eternalos/storage.sh` (devpack, run by `eternalos-storage.service`) mounts it, creates the folders and, **once**, grows it: it extends
partition 7 to the end of the card (`sfdisk --relocate gpt-bak-std`, `sfdisk -N 7`) and makes a new exFAT (`mkfs.exfat -L ETERNALOS`; exFAT has no
resize tool), then writes `/data/.eternalos-games-grown`. It needs `fdisk` and `exfatprogs` in the system image (added to `image/packages.txt`); without
them it logs `grow skipped` to `/run/eternalos/storage.log` and the volume keeps its shipped size. The grow targets `games`, never `data`.

**The user's files survive the grow** (one insert: write the card, copy firmware and games to `ETERNALOS`, put the card in the device). The card ships
`games` at 1 GiB, formatted and empty (it compresses to almost nothing in the `.img.xz`). Connect writes at most 900 MiB to it before the first start.
- Empty volume: extend and format, as before.
- Files on it, partition still at a shipped size (128 MiB older images, 1 GiB now): any layout, any folders; the grow stashes everything on `data` at `/data/.eternalos-grow-stash/`,
  extends, formats, restores, verifies and deletes the stash. A bigger partition with files was grown already: left alone, mark set.
- **Room rule:** the stash needs the files' size + 64 MiB free on `data` (`df` available). If it does not fit, nothing is touched: no grow, no mark, a line in the log;
  every later boot measures again, so freeing space on `data` lets the grow happen at a later boot. A 4 GiB `data` on a fresh card has about 3.8 GiB available, so 900 MiB fits.
- State file `/data/.eternalos-grow-stash/state`, each step flushed before the next: `stashing` (copy; partition untouched, a cut redoes it) -> `stashed` (names, sizes and sha256 of every
  file match the list in `manifest`) -> `partitioned` -> `formatted` (mkfs only runs after the stash verified again) -> `restoring` (copy back; a cut repeats it whole) -> `restored`
  (the volume's list equals the stash list) -> stash deleted -> mark. Every boot reads the state first and continues. An unreadable or unknown state, a stash folder without a state
  file, a failed mount or a zero-length listing: nothing is touched and the stash stays. The first start of such a card takes longer (it reads and writes the files twice and hashes them three
  times): the storage unit has no start timeout and the splash stays up until it ends. Proof: `tests/unit/test_storage_grow.py` (fake tools, cuts after every state), `tests/storage-grow.sh` (VM).

Partition numbers 1/2/3 are fixed because the boot loader scripts address the slot's boot partition by number (GRUB and
U-Boot cannot search GPT names). Real devices: the Qualcomm/Android-style A/B of `docs/ota.md` maps `boot_a/b` to the same
names; only the boot-loader side differs. A raw squashfs needs no resize and no mount to be written, which is what
`docs/ota.md` wants (raw blobs streamed into the inactive slot, then sha256 read-back). One slot flag switches system and
boot together, as `docs/ota.md` says, so a kernel/modules/firmware change and a system change can never be mismatched.

## The system image (`image/build-system.sh`)
Debian 13 (`image/packages.txt` + Azahar's runtime libraries) with sway/cage, Azahar at `/opt/azahar/usr/bin/azahar`, the
kiosk session and the repo's `stage/overlay/` (taken by path), then `image/overlay/` (fstab).
**No kernel, no boot loader, no firmware, no device files**: `/usr/lib/modules`, `/usr/lib/firmware`,
`/usr/lib/eternalos-gpu` and `/data` are empty mount points. Read-only: nothing writes to it at run time.
Run time writable state: `/tmp` tmpfs; `/var` and `/home` are bind mounts of `/data/var`, `/data/home` (seeded from the
image on first boot; later boots only add files that are missing from `/data/home`, so a changed image default does not
overwrite the user's copy: settings migration belongs to sysbridge); `/etc` is an overlay with a tmpfs upper (changes do not
survive a reboot; machine-id is regenerated each boot, persist it later if a service needs it).
Also in the image (2026-12-16): sysbridge, OTA engine and USB bridge under `/opt/eternalos`, the first-boot client (`firstboot/build.sh`), `modes/` under
`/opt/eternalos` (`eternalos-mode` and the sleep hook linked), melonDS (`melonds/build.sh`) at `/opt/melonds/melonDS` with its runtime packages, the adb
daemon (`ewdbd`), and `python3`, NetworkManager, Wi-Fi tools. Our own settings-app CIA **is** in it, under provenance rules (next section). Inputs by env (`tools/build-vm.sh`): `AZAHAR_OUT`, `MELONDS_OUT`, `EWDB_OUT`, `FIRSTBOOT_BIN`, `APP_CIA` (its `.manifest.json` beside it), `APPLETS_OUT`.
The boot splash (`stage/splash`) is built by `image/build-system.sh` on the builder (gcc, libdrm-dev, libwlroots-0.18-dev, python3-pil, installed by `tools/build-vm.sh`): `/usr/local/bin/eternalos-splash`,
`/usr/local/lib/eternalos-splash.so` (the LD_PRELOAD hand-over library `eternalos-session` sets), `/etc/eternalos/splash.conf` and `/usr/share/eternalos/splash-{top,bottom}.bin` for the
qemu two-head map (`devices/qemu.screens.toml`, override with `SPLASH_DEVICE`). The screen map itself (`screens.json`, `sway.conf`) is **not** in the image; a device layer that
has another output layout puts its own `/etc/eternalos/splash.conf` over the default. `eternalos-splash.service` is enabled; `firstframe` then prints its `FF <uptime> <n>` marker, which `tools/boottime.py` and
`tools/run-arm64.sh` read. The RG DS devpack (`devices/rgds/boot/build.sh`) still masks the splash unit: nobody has driven the splash on that panel's DRM, which stays a device test.

**Power-off screen.** In a real shutdown the stop job lost the race (sway was already going down: `eternalos-transition` exit 3 "no wlr-layer-shell" or 4 "no output", both heads straight to "Display output is not active"). Now `eternalos-poweroff-watch.service` holds a logind **delay inhibitor** (`systemd-inhibit --what=shutdown --mode=delay`, `InhibitDelayMaxSec=5` in `logind.conf.d/eternalos.conf`) and watches `PrepareForShutdown` (`busctl monitor`, `/usr/local/bin/eternalos-poweroff-watch`): logind sends it before it starts `poweroff.target` and waits for the lock, so the watcher runs `/usr/local/bin/eternalos-poweroff` with sway whole and then exits (the lock goes). Every `systemctl poweroff|reboot` (Settings, `sysbridge/hw.py`, the OTA reboot, the rescue listener) goes through logind; the power key is ignored by logind. `eternalos-poweroff.service` (`After=kiosk.service`, `ExecStop`) stays as the fallback for routes that skip logind (`--force`); the script's stamp `/run/eternalos-poweroff-shown` (written after the client succeeded) stops a second fade. The script runs on poweroff, reboot and halt: it turns off systemd status (SIGRTMIN+21 to PID 1) and printk, unbinds the fbcon vtcon and blanks `/dev/fb*` (so nothing redraws the panels when sway exits, not even `reboot: Power down`), then runs `eternalos-transition --poweroff` as the kiosk user: each output is opaque black from the first frame (the layer never lets HOME show through, `render()` keeps the compositing alpha at 1 and fades only the logo colour) and the logo fades in on it (200 ms), holds, and dims to black over 600 ms (ease-out). `/etc/eternalos/reduce-motion` makes it a still logo, then black. The client stays mapped and black until sway's display dies. ttyS2 is untouched. Kernel args `vt.global_cursor_default=0` (all three command lines) and `quiet` (bench one-shot) keep the boot side free of cursor and status text. Proof: `tests/unit/test_poweroff_screen.py`, `tests/poweroff-screen.sh` (VM, QMP frame classes via `tools/poweroffwatch.py`: desktop, fade, logo, black, off, `fragment` = pieces of HOME that the VM's compositor leaves over the logo for a sample or two (WARN, not console text), TEXT = VGA-palette console text).
The test disk (`image/assemble-disk.sh`) has the same 7 partitions as the card (`games` last, exFAT `ETERNALOS`, 1 GiB; `GAMES_DIR=<dir>` copies a tree into it); `tests/storage-grow.sh` proves the first-boot grow in the VM, with and without files, and after a power cut mid-restore.
DS/DSi modes: `modes/` goes to `/opt/eternalos/modes` and, when `MELONDS_DIR` (melonDS binary + `runtime-packages.txt`, from `melonds/build.sh`) is set, the pinned melonDS to
`/opt/melonds/melonDS` with its runtime packages. The session starts through `eternalos-boot` (`eternalos-mode --boot`); user files live on the card under
`/storage/eternalos/system/<mode>/`, never in the image (`docs/ds-dsi-integration.md`, section 10).
amd64 keeps working for the old x86 VM tests through `build.sh`; this pipeline takes `ARCH=amd64`, unrun.

## What a boot piece must provide (`devices/<dev>/boot/build.sh` writes `$OUT/boot-<dev>.img`)
A FAT image, written raw to `boot_a` and `boot_b`, holding:
| File | What |
|---|---|
| kernel | `Image` (arm64, uncompressed or what the boot loader can start) |
| `initrd.img` | built by `image/mkinitramfs.sh`: busybox + `image/initramfs/init` + only the storage/filesystem modules of that kernel (`modules.txt`) |
| DTB | `dtb/<name>.dtb` if the loader needs one (U-Boot yes; UEFI/qemu no; OpenABL picks it from its "Device model") |
| `devpack.sqfs` | the **device layer**: `usr/lib/modules/<ver>` (this kernel's modules, `depmod` run), `usr/lib/firmware`, optionally `usr/lib/eternalos-gpu`, and `etc/` files that appear over the image's `/etc` (the screens map from `devices/<dev>.screens.toml` via `tools/screens_conf.py`, the console symlink, GPU ICD files, `modules-load.d`) |
| boot loader config | `extlinux/extlinux.conf` (U-Boot) or BLS entry/`grub.cfg`; kernel command line **must** carry `eternalos.slot=a|b` |
| `eternalos-boot.conf`, `kver` | device name, boot loader, kernel version (what the OTA engine compares) |

Why the modules, firmware and per-device `/etc` are in the boot piece, not in the system: one system image must run under
different kernels (Debian 7.3.4 on the VM, ROCKNIX 7.3.5 on the RG DS, Retroid's tree on the Duo), and a module tree must match
its kernel exactly (libmali's out-of-tree `mali_kbase.ko` makes that matter in practice).

### How the initramfs finds the active slot and assembles the root (`image/initramfs/init`)
1. The boot loader chose the slot and passes `eternalos.slot=a|b` (qemu: `grub.cfg` reads `boot_slot` from `eternalos/grubenv`; RG DS:
   `boot.scr` reads `eternalos/env.txt`; both keep `boot_slot`, `boot_try`, `boot_ok` exactly as `docs/ota.md` "UBootEnv").
   Retry logic is in the loader script: `boot_ok=0` costs a try, at 0 tries the other slot is taken. Marking a boot good
   (`boot_ok=1`) is the OTA engine's `BootControl` job: RG DS `ota/bootctl.py` `UBootEnv` writes `eternalos/env.txt` (docs/ota.md); the qemu
   test disk's grubenv writer is still not implemented.
2. It loads the modules in `/etc/modules.load`, finds partitions by GPT name from `/sys/class/block/*/uevent` (`PARTNAME=`),
   mounts `system_<slot>` (squashfs, ro) as root, `boot_<slot>` ro at `/run/eternalos/boot`, `devpack.sqfs` ro at `/run/eternalos/devpack`,
   `data` at `/data`, binds `/data/var` and `/data/home`, binds the devpack's `modules`, `firmware`, `eternalos-gpu`, overlays
   the devpack's `etc` over `/etc`, and `switch_root`s to systemd. It writes the slot to `/run/eternalos/slot`.
3. Any failure prints `eternalos-init: FATAL ...` on the console and drops to a shell.

### Compatibility with `docs/ota.md` (two system slots)
- Slots are `system_a/b` plus `boot_a/b`; the engine writes the inactive pair and flips one flag. A device whose boot
  piece did not change gets the active `boot_x` copied locally (the engine already does this).
- `ota` needs `target(kind, slot)` = `/dev/disk/by-partlabel/{system,boot}_<slot>`; `kind: raw` fits both (squashfs and FAT image).
- The engine reads `booted()` from `/run/eternalos/slot` (written by the initramfs); `mark_successful` writes the flag in the ESP (RG DS:
  `eternalos/env.txt` plain `key=value`, done in `UBootEnv`; qemu grubenv, 1 KiB text block, `grub-editenv` format: not implemented). Both files
  live on the shared `esp`, which the OTA never overwrites. The ESP itself (boot loader) is updated only by the installer or a
  separate, rare "boot loader" update.
- Slot B is empty on the test disk (`SLOT_B=copy image/assemble-disk.sh` fills it with a copy to test a flip; flip not run).

## Applets: our own titles on the card
`tools/release check` refuses every `*.cia` and every `sdmc`/`nand` installed-title path, because that is what Nintendo titles look like. Our own titles pass by **provenance**, never by a name list:
- `settings-app/3ds/build.sh` writes `eternalos-settings.manifest.json` next to the CIA (`tools/applet-manifest`): title id (from the CIA's ticket), sha256, source commit (`-dirty` when the tree was), and the sha256 of every file
  the installer will write (`title/<hi>/<lo>/content/*`, `dbs/ticket.db/*.tik`).
- The title-id range is defined once, with a comment, in `settings-app/titles.conf` (unique ids `0D5B0`..`0D5BF`, high word `00040000`; the settings app is `0D5B1`, a unit test ties `app.rsf` to it).
  `build_manifest` refuses a CIA outside it, and the check re-applies the range, so a hand-edited manifest cannot widen it.
- `check_artifact(..., manifest=)` / `tools/release check --manifest M` (and `release build --manifest M`) accept a `.cia`, a CIA found by its header under any name, or an installed-title file only when its sha256
  is in the manifest of the same build, the file name is the manifest's, and the title id is in range. Everything else stays FORBIDDEN, including the other patterns beside our CIA (`*.3ds`, keys, `sysdata`).
  Tests: `tests/unit/test_applets.py` (Nintendo-range id, hash not in the manifest, renamed CIA, our CIA, installed files, the installer).

**Where it is installed: first boot from the system image, not pre-installed into the card's data partition.** The CIA and manifest ride in the system image at `/usr/share/eternalos/applets/3ds/`;
`eternalos-applets.service` (oneshot, as `kiosk`, before `kiosk.service`) runs `tools/install_applets.py`, which re-verifies sha256, title id and range, installs into
`/home/kiosk/.local/share/azahar-emu` (the data partition, `/data/home`) and records the installed sha256 in `eternalos-applets.json` there. Why this and not a card-build-time install:
(1) the app is then exactly the build the running system image carries, so an OTA that ships a new settings app updates it on its next boot (the data partition is the user's and an OTA never touches it, so a pre-installed copy would stay old forever);
(2) the install lives in `data`, which survives a system-slot swap, and the stamp makes later boots a no-op until the image ships a different build; a rollback to the old slot reinstalls the old build;
(3) the card build needs no mount or root for the data partition and the card image holds no installed-title tree at all, so the check on the system image and on the card has nothing to exempt but one CIA.
A refused title (hash, id or range wrong) is logged and skipped; HOME still starts. The DS/DSi applets are `.nds` files read from `/usr/share/eternalos/applets` by melonDS mode, not titles, so they need no install and no manifest.

**Where HOME shows the tile: first page, put there by `eternalos-home-layout.service` (`tools/home_layout.py`).** Installing before HOME's first start is not enough: HOME (Nintendo's own code, run by Azahar) appends every title it has not
seen to the *end* of its grid, behind the 12 system apps, so on a fresh card the tile was the 14th/15th, four pages in, as a gift box next to the user's own title (found with a VM walk of the grid; the title was in HOME's list, it was just far away).
HOME keeps the grid in two files, each 360 title-id slots (u64 from 0x8) and one position per slot (u16 from `SaveData.dat` 0xCB0 / `Launcher.dat` 0xD9A, 0xFFFF = none): `SaveData.dat` and its `Cache.dat`/`CacheD.dat` in the SD extdata
`extdata/00000000/0000008F` (id by region), `Launcher.dat` in NAND `sysdata/0002008F`. The positions are only a sort key (the game card slot is always drawn second). Tests showed three things: HOME honours a patched file only when its `Cache.dat` already lists the title;
a collision with the system apps (they hold 0, 2..12) makes it move the new title to the end; and HOME writes `Launcher.dat` within seconds of its first start but its SD files (`SaveData.dat`, `Cache.dat`) only when a tile is launched (VM, 2026-12-17: the first-run notices, page flips and unwrapping do not; the claim here earlier that it writes them "soon after the notices" was wrong). A title installed later therefore stays out of those files until then; `docs/forwarders.md` "Folders" says how the folder pass lists it.
So the service waits for `Launcher.dat` (size stable), stops `kiosk`, shifts every position of `Launcher.dat` up by one, writes the SD extdata (as HOME itself makes it: `icon`, `metadata`, an empty `Cache.dat` knowing our title, a zero `CacheD.dat`, a `SaveData.dat` with our title at position 0), starts `kiosk` again, and stamps `home_layout` in `eternalos-applets.json`. HOME therefore restarts once, a few seconds after its first frame, before anyone has touched it;
a card where HOME already wrote its own layout gets the same shift patched in place. It is done once (the stamp), so the user's own moves are never undone, and the files are built from the slot/position tables only (no captured HOME bytes).
Why this and not the alternatives: pre-writing the whole layout before HOME's first start needs `Launcher.dat`'s default (region and system-title dependent) and HOME re-creates every file whose `Cache.dat` it does not recognise; a pad-driven "move to first page" by synthetic input would be timing-fragile (HOME is slow under llvmpipe); installing the CIA first changes nothing (it was already installed first).
**An updated applet keeps its old tile unless its icon-cache slot is emptied.** HOME shows the SMDH it cached per title (`CacheD.dat`, one 0x36C0-byte slot per slot of `Cache.dat`) and does not read the installed title again, so a card that was updated after the icon changed (old icon to Fold, 2026-12-16) kept the old tile although the CIA's SMDH was right. `install_applets.py` therefore calls `home_layout.refresh_icons` after installing a changed build: it zeroes the slots of that title id only, with HOME not yet running (`Before=kiosk`); every other title's icon, the title list and the layout stay as HOME wrote them, and a file of an unexpected size is not written. HOME refills an empty slot from the installed title, the state `prime` leaves a new title in. Not device-checked yet.

The tile is still a gift box on first sight (HOME's own "new software" wrapping; the wrapped flag lives in HOME state we do not write): D-pad left, A unwraps it to the Fold icon, A opens the app. Unit tests: `tests/unit/test_home_layout.py`; VM check: `tests/applets-vm.sh` (tile on the first page by a purple-pixel probe against our own icon, then D-pad and A open the app).

## Sizes (arm64, this build)
| Piece | Size |
|---|---|
| `system-arm64.img` | 244.1 MB (232.8 MiB), 10 093 inodes |
| `qemu-arm64` boot piece content | 139.5 MB: kernel Image 51.6, devpack 86.3 (all Debian modules), initrd 1.5 |
| `rgds` boot piece content | 77.8 MB: kernel Image 30.5, devpack 46.4 (mali + firmware + libmali 60 MB uncompressed), initrd 0.9, DTB 0.14 |
| `uboot-rgds.bin` | 16.7 MB (SD LBA 64..32767) |
| Azahar (arm64, from the Mac Docker build) | 33.6 MB |
| test disk (qcow2, slot A only, with the user's 547 MB data partition image) | 736 MB |
OTA download per update: system (244 MB, less if delta) + boot piece only if its sha256 changed (qemu 140 MB, rgds 78 MB).

## Build host (`tools/build-vm.sh`)
Needs `qemu-system-aarch64`, `qemu-img`, `curl`, `python3`, `ssh`, `rsync` on the host. Downloads Debian 13's arm64
genericcloud image (321 MB), boots it with cloud-init from a throwaway local HTTP seed, uses a tmpfs for big trees (builder
disk stays about 2.6 GB). Steps (`image/build-all.sh`): `data` (test only: the user's files into `data-private.img`,
decrypted with `tools/decrypt_cia.py`, never in the repo or in `system-*.img`), `system` (about 60 s), `boot` per device,
`disk` (GPT + `qemu-img convert`). Inputs by env: `AZAHAR_OUT` = dir with an arm64 `azahar` and `runtime-packages.txt`
(the Mac Docker volumes `eternalos-azahar-build`/`eternalos-ccache` of `host/mac/build.sh --azahar-only` on branch
`eternalos-mac-setup` produce exactly that, about 12 min first time), `PRIVATE_SRC` = `fixes/ america/ game/`.
`tools/run-arm64.sh` boots the disk (`--two-screens`, `--shot`, `--keep`, `--persist`).
`host/mac/build.sh` (colima) builds one monolithic image; once both branches are on main its step 3 should call
`image/build-system.sh` + the boot recipes instead. Not folded in here because that branch is not on main yet.

## Per device
| Device | Boot loader | Piece | State |
|---|---|---|---|
| `qemu-arm64` | UEFI + GRUB (stand-in for OpenABL/U-Boot) | Debian 7.3.4 kernel, no DTB | **built, boots to HOME** |
| `rgds` | U-Boot 2026.01 built from source, loader at LBA 64 / 16384 on the card, `boot.scr` + extlinux | kernel.org 7.3.5 + ROCKNIX patch set built from source, modules, mali_kbase, libmali, DTB (`devices/rgds/card/`, `docs/rgds-card-boot.md`) | card image built, not flashed (`devices/rgds/card/README.md`) |
| `duo` | OpenABL, BLS entries / UKI / `\EFI\BOOT\BOOTAA64.EFI` | Retroid's Linux tree + Armada patches | recipe only, all unverified (`devices/duo/boot/README.md`) |
| `thor`, `rgdds` | OpenABL (Qualcomm; DDS can share the Duo-family piece) | not started | after the Duo |
