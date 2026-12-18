# One card image for the RG DS and the RP5 (2026-12-17)

Decision (Kyle, 2026-12-17, later the same day): **one card image per chip family**, not one card for every device. Devices on the same SoC share a card and the initramfs board pick (below) chooses each one's devpack; different SoC families (RK3568 RG DS, SM8250 RP5) get separate card downloads, and Connect picks the right one for the device. Every card carries the same shared system image and updates. Reason: bootloaders of different vendors want fixed raw locations that clash, every device's kernel and firmware would grow everyone's download, and one boot bug would stop every device (ROCKNIX ships per SoC for the same reasons). The combined RG DS + RP5 build (`ONE_CARD=1`) below stays off and is not pursued; the board pick is the part that carries forward.
Status: **the RG DS half is the shipped card, unchanged. The RP5 half is designed and its build is wired, but nothing here has run on an RP5**: no kernel for it exists in this repo yet, and every RP5 boot fact below is marked **unverified** until the first device run (section 7).

Verdict: **it can work.** The two boot chains do not collide: the RG DS needs only raw sectors LBA 64..32767 (before the first partition) plus a FAT partition its U-Boot script reads by number; the RP5's boot loader needs a FAT partition holding a kernel file and a boot entry, found by *scanning*, and nothing at fixed sectors. The one real conflict is the RP5 loader scanning every FAT partition the RG DS card also has (handled in 3.2). What stops it from being a plain "build it": the RP5 kernel, its firmware and the RP5 slot logic are not built yet (section 6).

## 1. Research: what the RP5 reads from a card

| Fact | Finding | Source |
|---|---|---|
| Table type | ROCKNIX's SM8250 image is **GPT** (`PARTITION_TABLE="gpt"`). Two partitions, `system` (FAT32) then `storage` (ext4); the FAT one gets the `legacy_boot` flag. | [SM8250 `options`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/devices/SM8250/options), [`scripts/mkimage`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/scripts/mkimage) |
| Where the first partition starts | `SYSTEM_PART_START=32768` (16 MiB), `SYSTEM_SIZE=2048` MiB, FAT label `ROCKNIX`, ext4 label `STORAGE`. Nothing sits in front of it for SM8250 (no raw loader write: the loader is in the phone's own flash). | [`distributions/ROCKNIX/options`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/distributions/ROCKNIX/options), [`bootloader/mkimage`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/bootloader/mkimage) |
| What the FAT partition holds | `/KERNEL` (the kernel is built as an EFI-stub arm64 image, `CONFIG_EFI_STUB=y`), `/dtbs/` (all SM8250 device trees), `/loader/` (Boot Loader Specification entries), `/openabl/`, and the squashfs `SYSTEM`. | [`bootloader/mkimage`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/bootloader/mkimage) (`mkimage_dtb`: `SM8250` copies `dtbs`), [`bootloader/update.sh`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/devices/SM8250/bootloader/update.sh), [kernel config](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/devices/SM8250/linux/linux.aarch64.conf) |
| The boot entry | `/loader/entries/rocknix.conf`: `title`, `version`, `linux /KERNEL`, `options boot=LABEL=ROCKNIX disk=LABEL=STORAGE quiet rootwait console=tty0 video=efifb:off gpt`. ROCKNIX's own initramfs is inside the kernel; it mounts the `ROCKNIX` FAT for `SYSTEM` and the `STORAGE` ext4. | [`arm-efi/package.mk`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/packages/virtual/arm-efi/package.mk), `EXTRA_CMDLINE` in SM8250 `options` |
| How the loader finds it | ROCKNIX's ABL: "searches all FAT-formatted partitions for supported boot targets". First `/EFI/BOOT/BOOTAA64.EFI` or `BOOTARM.EFI`; else an Android boot image at `/KERNEL`, `/kernel.img`, `/boot.img` or `/boot/Image` (gzip kernel with the device trees appended). The device model picked in the loader's menu chooses the device tree. No partition label or number is named. | [ROCKNIX ABL wiki, Boot Methods](https://github.com/ROCKNIX/abl/wiki/Boot-Methods), [ABL wiki home](https://github.com/ROCKNIX/abl/wiki) |
| Device tree names (for the runtime pick) | RP5: model `Retroid Pocket 5`, compatible `retroidpocket,rp5`, `qcom,sm8250`. Visionox panel variant: model `Retroid Pocket 5 Visionox`. Other Retroid models have other compatibles (`rpmini`, `rpflip2`). RG DS: model `Anbernic RG DS`, compatible `anbernic,rg-ds`, `rockchip,rk3568`. | [`sm8250-retroidpocket-rp5.dts`](https://raw.githubusercontent.com/ROCKNIX/distribution/next/projects/ROCKNIX/devices/SM8250/linux/dts/qcom/sm8250-retroidpocket-rp5.dts) and its `-visionox`, `-flip2`, `-rpmini` siblings; `docs/rgds-card-boot.md` for the RG DS tree |
| The RG DS raw area | Rockchip boot ROM reads the first-stage loader at LBA 64 and U-Boot's FIT at LBA 16384 on SD/eMMC. So a partition may not start before LBA 32768 (the shipped card starts at 32768, the same start ROCKNIX uses). | [U-Boot Rockchip docs](https://docs.u-boot.org/en/latest/board/rockchip/rockchip.html), [Radxa build guide (seek 64 / 16384)](https://wiki.radxa.com/Rock5/guide/build-u-boot-on-5b) |
| The stock Retroid menu | The Vol+ menu and the single "Retroid Pocket 5" entry are described by user guides only (a FAT `ROCKNIX` ~2.1 GB and ext4 `STORAGE` after flashing). **No source says that Retroid's stock menu scans the same way ROCKNIX's ABL does.** | [rp5-dualboot](https://github.com/amphyvi/rp5-dualboot) |

What the research could not establish: the stock menu's exact search rules, whether it reads Boot Loader Specification entries and honours an `initrd` line, whether it needs the partition type or the `legacy_boot` flag, and which of two guides (always-boot-the-card vs Vol+ menu) applies to Kyle's unit. All of these are on the device-run list.

## 2. Can the two chains share one GPT?

Yes, with these properties:
- **GPT in both worlds.** The RG DS card is already GPT (`label: gpt`, `first-lba: 34`); idbloader at LBA 64 and u-boot.itb at LBA 16384 sit inside the gap before the first partition (LBA 32768) and after the GPT's own 34 sectors. ROCKNIX's SM8250 image has the same first-partition start.
- **No fixed offsets on the RP5 side.** It scans; nothing has to be at a given sector, so the RG DS loader area costs the RP5 nothing.
- **The RG DS never scans.** Its `boot.scr` loads from partitions 1, 2 and 3 by number, so extra partitions cannot confuse it.

## 3. Design

### 3.1 Partition table

| # | GPT name | FAT/ext4/exFAT | Used by | A/B | Notes |
|---|---|---|---|---|---|
| (raw) | LBA 64..32767 | idbloader, u-boot.itb | RG DS only | one | unchanged; the RP5 ignores it |
| 1 | `esp` | FAT `ETERNALESP` | RG DS (`boot.scr`, `eternalos/env.txt`); **RP5 initramfs reads the slot flag** | one | unchanged |
| 2, 3 | `boot_a`, `boot_b` | FAT `ETERNALBOOT` | RG DS: `Image`, `initrd.img`, `dtb/rk3568-anbernic-rg-ds.dtb`, `devpack.sqfs` | yes | unchanged |
| 4, 5 | `system_a`, `system_b` | raw squashfs | **both** (one shared system image) | yes | unchanged |
| 6 | `data` | ext4 `eternalos-data`, 4 GiB | **both** | no | unchanged: one `/home`, saves, installed titles for either handheld |
| **8** | **`rp5boot`** | FAT `RP5BOOT`, 512 MiB | RP5 only: `/KERNEL`, `/dtbs/`, `/loader/entries/eternalos.conf`, `/initrd.img`, `/devpack-rp5.sqfs` | **no, one copy** | new; placed on disk **before** `games` |
| 7 | `games` | exFAT `ETERNALOS` | **both** | no | stays partition 7 and the **last** partition on the disk (first boot grows it; `storage.sh` checks both) |

Why `rp5boot` is number 8 but sits before `games`: `games` has to stay last so the first boot can grow it to fill the card, and it has to stay number 7 because `devices/rgds/card/overlay/etc/eternalos/storage.sh` checks for 7. Partition names are the contract elsewhere, so the number is only a label. The table is written with `sfdisk` input lines `img7 :` and `img8 :`; the numeric suffix is meant to set the partition number (**unverified** on this Mac, where there is no `sfdisk`; the card preflight checks the numbers on a Linux build).

### 3.2 The scan problem (the one real conflict)
The RP5 loader looks at **every FAT partition** for `/KERNEL`, `/kernel.img`, `/boot.img`, `/boot/Image`, `/EFI/BOOT/BOOTAA64.EFI`, `BOOTARM.EFI`. The card has four FAT partitions (`esp`, `boot_a`, `boot_b`, `rp5boot`). Only `rp5boot` may hold any of those names; the RG DS pieces use `Image`, `boot.scr`, `dtb/`, `extlinux/` and do not. `tests/unit/test_one_card.py` checks the file names assemble.sh writes into the RG DS pieces against that list.
That is also why `rp5boot` is a single partition and not an A/B pair: with two partitions both holding `/KERNEL` the loader's choice is undefined.

### 3.3 What the RP5 does at boot
1. Vol+ menu, "Retroid Pocket 5" → the loader finds `rp5boot` and starts `/KERNEL` with `initrd /initrd.img` (EternalOS's initramfs, not ROCKNIX's embedded one).
2. The initramfs (`image/initramfs/init`) sees that partition `rp5boot` exists, which means "one-card build", and runs `board_pick` on `/proc/device-tree/{model,compatible}`. `retroidpocket,rp5` → `rp5`. An unknown or contradictory board stops with `FATAL: this card does not know this board (model: ...). It starts the Anbernic RG DS and the Retroid Pocket 5 only.` on the console, then reboots after 3 seconds. It never falls back to a guess.
3. Board `rp5`: the boot piece is `rp5boot` (not `boot_<slot>`), the devpack is `devpack-rp5.sqfs`, and the slot is read from `esp/eternalos/env.txt` (`boot_slot=`), because the loader cannot pass `eternalos.slot=`. Then the same steps as the RG DS: `system_<slot>` as root, `data`, devpack overlay, `switch_root`.
4. Board `rgds` (the RG DS runs the same initramfs, from its own `boot_<slot>`): unchanged, `boot_<slot>/devpack.sqfs`; the pick is just a guard that this card was not put in something else.
A card **without** an `rp5boot` partition (the shipped RG DS card, the qemu test disk) never enters that branch: its boot lines are the ones it had.

The pick is a shell function in the initramfs, not Python, because it runs before any root filesystem exists. It reads the `compatible` list (exact entries) and, when that file is missing, the model string; if both exist and name different boards, or two boards, or neither, it refuses. Tests: `tests/unit/test_board_pick.py` (each board string, the Visionox variant, other Retroid models, unknown, missing files, empty files, disagreement, substrings).

**Where the "layers" live (a deviation from the first plan):** the first plan had one system image carry both `devices/rgds` and `devices/rp5`. The system image already carries every device's `buttons.toml` (`image/build-system.sh`), so those are shared. The rest of the device layer (kernel modules, firmware, GPU libraries, `/etc/eternalos/device.json`, screens map) has to match the kernel that booted, so it stays in each board's devpack and the board pick chooses the devpack. Moving the pure config files (`device.json`, screens map) into the system image later is possible but buys nothing until the RP5 numbers are known.

### 3.4 OTA: how an update writes the right boot piece
Today (`docs/ota.md`): an update writes `system_<inactive>` and `boot_<inactive>`, then flips one flag; the manifest has one `boot` entry per device name, no entry for this device means refuse. For a combined card:
- **System image:** shared, so either handheld can install it into `system_<inactive>` and flip the flag the same way. No change to the engine.
- **RG DS running the update:** its manifest `boot` entry (`rgds`) goes to `boot_<inactive>` as today.
- **RP5 running the update:** it must **not** write its boot piece into `boot_<inactive>` (that is the RG DS's FAT with the RG DS kernel). It must take the existing "boot piece unchanged: copy the active slot's boot piece" path for `boot_<inactive>`, and write its **own** boot piece to `rp5boot` instead.
- **`rp5boot` is single and in use**, so it cannot be written the A/B way. Required (engine work, **not done**): write to a staging name, verify the sha256, then replace the files in an order that leaves a bootable `/KERNEL` + entry at every step, and do it only when the manifest's `rp5` boot piece sha256 changed. A power loss in that window can leave the RP5 unbootable; the RG DS side is untouched, and the card can be re-flashed.
- **Rollback is only half A/B on the RP5:** a bad system image on the RP5 is not retried by a boot script (there is no U-Boot there), so the RP5 initramfs would have to count tries itself (slot tries in `env.txt`, mark bad, flip). **Not built**, and it is a requirement before the RP5 half is offered to anyone but Kyle. A bad system image booted on the RG DS falls back as today, and the RP5 then follows the flag.
- **Version coupling:** the RP5 kernel and its devpack travel together (both in `rp5boot`), so a rollback of `system_<x>` never mixes an old devpack with a new kernel on the RP5. On the RG DS the boot piece rolls with the slot as today. A system image that needs a newer kernel than the *other* board's boot piece carries is a release-process rule (`min_build`/compat window in `docs/ota.md`), not enforced by the card.
- The manifest needs an `rp5` entry in `boot`. Without it an RP5 on the combined card refuses the update, which is the safe answer.

### 3.5 Card size cost
- Raw image: **+512 MiB** (`rp5boot`). The shipped card is 64 + 2 × 256 + 2 × system + 4096 + 1024 (games) MiB, about 8.6 GiB with 1.5 GiB system slots (sample sizes); the combined one is about 9.1 GiB. `games` still grows to fill the card at first boot, so a user's card size is unchanged.
- Download (xz): the empty parts compress to nothing; `rp5boot` carries a kernel (about 30 to 40 MiB), the device trees, an initrd and modules/firmware. **Estimate +150 to 300 MB**, decided by the RP5 firmware (below). Not measured: there is no RP5 build.
- The combined image is 512 MiB larger to write; a card that holds the RG DS image holds it with that much less room for games until first boot grows `games`.

## 4. Risks, plainly
1. **The stock menu may not behave like ROCKNIX's ABL** (scan rules, BLS, `initrd`, DTB source). If it only accepts an Android boot image with appended device trees, `rp5boot` needs `/KERNEL` in that format, built with `mkbootimg`, and the initramfs has to be inside it (the BLS `initrd` line is then moot). Both are small changes to `assemble.sh`, but they need the first run to know.
2. **No RP5 kernel in this repo.** `ONE_CARD=1` needs `RP5_OUT` (`KERNEL`, `dtbs/`, `kver`, `modroot/`, `fw/`) from a step that does not exist (the SM8250 sibling of `devices/rgds/card/kernel.sh`). It refuses with a clear message if they are missing.
3. **RP5 firmware.** Some Qualcomm firmware (DSP, GPU zap shader, modem) is signed per device and is not redistributable; the repo's RP5 spike says it has to be extracted from the user's own Android partitions. A public combined image therefore cannot carry all of it. Open: ship what linux-firmware permits and read the rest from the user's Android at first boot, or document an RP5 first-run step. Until decided the RP5 half may boot without sound/GPU.
4. **The RG DS side is protected by construction:** the default build never reads the new files; a switch (`ONE_CARD=1`) adds a partition and moves `games` back by 512 MiB. A reader must not flash a combined card on a card smaller than the image.
5. **`rp5boot` being in-place** (3.4) and **RP5 rollback not built** (3.4).
6. **Slot flag shared by two bootloaders:** both read `esp/eternalos/env.txt`, only U-Boot's script and the OTA engine write it. The RP5 initramfs opens it read-only, so the RP5 never corrupts the RG DS state.
7. **A stale scan hit:** anything that later puts `KERNEL`, `boot.img`, `kernel.img`, `boot/Image` or an `EFI/BOOT` loader on `esp`, `boot_a` or `boot_b` breaks the RP5 boot choice. The test in section 5 guards the build script, not a hand-edited card.
8. **ROCKNIX's first-boot grow script** expects its own two partitions. The combined card never runs ROCKNIX's initramfs, so it does not run; if anyone swaps ROCKNIX's `KERNEL` in, that script must not be allowed to resize this table.
9. **Unknown RP5 hardware names** (modules list in `devices/rp5/card/modules.txt`, panel variants, `device.json` paths) are placeholders (`docs/rp5.md`).

## 5. What was built (this branch)
| Piece | File | Tests |
|---|---|---|
| Board pick in the initramfs, one-card branch | `image/initramfs/init` (`board_pick`, `esp_slot`, `rp5boot` branch) | `tests/unit/test_board_pick.py` (12) |
| Partition table + RP5 boot entry | `devices/rgds/card/onecard.py` | `tests/unit/test_one_card.py` |
| Card switch | `devices/rgds/card/assemble.sh`: `ONE_CARD=1` (default 0). Output `rgds-rp5-card-<version>.img.xz`; the default name `rgds-card-<version>` is unchanged | same |
| RP5 devpack layer | `devices/rp5/card/layer.sh`, `modules.txt` | not run (needs an RP5 kernel tree) |
Static checks in `test_one_card.py`: the 8-partition table and names; `games` is 7 and last; nothing starts below LBA 32768; the RG DS partitions' starts and sizes equal the default card's; the default `assemble.sh` arithmetic evaluated in bash gives the shipped sector numbers; the raw loader write is still `put ... uboot-rgds.bin 64`; both boot entries exist; `onecard.py` is reached only on lines guarded by `ONE_CARD`; none of the RG DS piece file names is one the RP5 loader scans for.
**Not run:** a real `assemble.sh` (needs the Linux build container, `sfdisk`, `mkfs`), `card/preflight.sh` on a combined image (it still expects 7 partitions: extend it with `rp5boot` = 8 and `games` = last when the first combined image is built).
**Goldens:** none move (no UI change).

## 6. What is left before a combined card exists
1. An RP5 kernel build step (SM8250, ROCKNIX tree and patches) producing `RP5_OUT`.
2. The RP5 firmware decision (risk 3).
3. RP5 slot tries and mark-bad in the initramfs (3.4), and the engine's `rp5boot` update path plus the `rp5` manifest entry (3.4).
4. Extend `card/preflight.sh` for the combined image.

## 7. What the first RP5 run must confirm
Use a **spare** card; write the combined image to it; nothing touches the internal storage.
1. The Vol+ menu lists the card and its "Retroid Pocket 5" entry starts it (and which of the two guides, card-always-wins or Android-default, applies).
2. The stock menu finds `/KERNEL` on `rp5boot` although three other FAT partitions exist; no confusion with `esp`, `boot_a`, `boot_b`.
3. Which kernel format it accepts (EFI-stub image with a BLS entry, or an Android boot image with appended trees), and that the BLS `initrd` line works.
4. Where the device tree comes from (the menu's model choice vs the card's `dtbs/`) and that the Visionox and non-Visionox variants both resolve.
5. That `/proc/device-tree/model` and `compatible` on the RP5 read `Retroid Pocket 5` / `retroidpocket,rp5` (and the Visionox string), so `board_pick` returns `rp5`; capture them (`docs/rp5.md` section 3).
6. The initramfs reaches the console on the panel: the line `one-card build: board rp5` is readable (the refusal text for an unknown board cannot be tried without a third board; the tests cover its logic).
7. That `esp_slot` reads `boot_slot=` from the esp, `system_a` mounts, `data` and `games` mount, `switch_root` runs.
8. Which storage modules the SD slot needs (`devices/rp5/card/modules.txt` names are guesses), and whether the kernel has `RD_ZSTD`.
9. First-boot grow: `games` (partition 7, last) grows to the card; `rp5boot` is untouched; the RG DS still boots the same card afterwards.
10. On the RG DS: the combined card boots as the shipped one does (idbloader, U-Boot, `boot.scr`, `boot_a`), and `board_pick` returns `rgds`.
11. `sfdisk` honours the `imgN :` numbering (7 `games`, 8 `rp5boot`) on the Linux build host.
