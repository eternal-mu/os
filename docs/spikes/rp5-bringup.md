# EternalOS on the Retroid Pocket 5: boot-path research, groundwork for the Retroid Pocket Duo (2026-12-17)

Research only. Nothing was written to the RP5. Web reading only; nothing downloaded, built or booted. Claims are tagged with their source; **unverified** means a single community source or a gap.

## 0. Device state (task 2)
`adb devices` listed nothing (the RP5 was not connected to adb from this Mac), so the read-only `getprop` was **skipped**. Still to read (under `flock -w 600 /tmp/device.lock`, from a host that reaches it): `ro.boot.verifiedbootstate`, `ro.boot.flash.locked`, `ro.boot.slot_suffix`, `ro.product.board`, `ro.build.fingerprint`. The OTA build matters: see §1.

## 1. Boot path (task 1)
ROCKNIX supports the RP5 as an SD865/SM8250 device: mainline kernel, freedreno GL, Turnip Vulkan, Sway + EmulationStation ([ROCKNIX RP5 page](https://rocknix.org/devices/retroid/retroid-pocket-5/)). Two community paths exist; they differ in what touches internal storage.

| Option | What is written where | Android + data | Undo | Risk to Kyle's data |
|---|---|---|---|---|
| **A. SD card only, stock Retroid boot menu** ([amphyvi/rp5-dualboot](https://github.com/amphyvi/rp5-dualboot)) | Only the SD card (ROCKNIX image; card is wiped; first boot splits it into a ~2.1 GB FAT `ROCKNIX` + ext4 `STORAGE`). Internal storage, ABL and slots untouched. Boot: reboot from Android, hold Vol+ until the small-text menu, pick the "Retroid Pocket 5" entry. Android is always the default. Needs the latest Retroid OTA (guide says the 2025-06-24 build ends `152`). | untouched | remove the card / reboot | **Lowest** (use a spare card) |
| **B. OpenABL / ROCKNIX ABL** ([ROCKNIX RP5 page](https://rocknix.org/devices/retroid/retroid-pocket-5/), [Retro Game Corps guide](https://retrogamecorps.com/2025/03/03/linux-on-the-odin-2-rocknix-guide/)) | From Android, "Run Script as Root" runs `backup_abl.sh` then `flash_abl.sh`: **replaces the device's ABL (Android bootloader) partition**. Vol- at power-on opens the OpenABL menu (pick "Retroid Pocket 5" or "...Visionox" panel variant, Boot Mode Linux/Android, Start). Page does not say which partition/slots are written or where the backup goes. | "not destructive", Android and files untouched (RGC guide) | `restore_backup.sh` via the same root-script menu (RGC); if that fails, stock `abl.elf` via fastboot or QFIL ([ROCKNIX ABL FAQ](https://github.com/ROCKNIX/abl/wiki)). An OTA tends to overwrite the custom ABL with stock (same FAQ). | **Medium**: boot-chain write. RGC comments report bricked Thor/Pocket EVO units after a March 2026 nightly (recovery by fastboot/QDL; RP5 impact unknown); changelog warns LinuxLoader disables charging while powered off. |
| C. Internal install ([installtointernal](https://rocknix.org/play/installtointernal/)) | not read; writes internal storage | at risk | n/a | **Highest**; out of scope |

Bootloader unlock: none of the RP5 pages mention one (root-script access comes from Retroid's own settings entry), but that is "not mentioned", not a confirmed "no". Conflict: the RGC guide says with the SD inserted the device always boots ROCKNIX; the rp5-dualboot guide says Android is default and Linux needs the Vol+ menu. Different boot-menu versions, **unverified** which applies to Kyle's unit; the `getprop` fingerprint plus the OTA suffix would tell.

## 2. Hardware (task 3)
- SoC: Snapdragon 865 / SM8250, Adreno 650 ([ROCKNIX page](https://rocknix.org/devices/retroid/retroid-pocket-5/), [Adreno 650 spec](https://www.notebookcheck.net/Adreno-650-vs-Adreno-512_9971_8778.247598.0.html)). Turnip has run on Adreno 650 in a [FOSDEM 2024 comparison](https://fosdem.org/schedule/event/fosdem-2024-2033-turnip-update-on-open-source-vulkan-driver-for-adreno-gpus); Vulkan 1.1-class hardware.
- ROCKNIX lists as working: Wi-Fi, Bluetooth audio/controllers, fan control, joystick LEDs, rumble ([ROCKNIX page](https://rocknix.org/devices/retroid/retroid-pocket-5/)). Native Linux builds of some heavy emulators exist ([RGC guide](https://retrogamecorps.com/2025/03/03/linux-on-the-odin-2-rocknix-guide/)).
- Display: one 5.5" 1080p AMOLED ([Notebookcheck](https://www.notebookcheck.net/Retroid-Pocket-5-to-shake-up-retro-gaming-handheld-market-by-combining-1080p-AMOLED-display-with-Qualcomm-Snapdragon-865-chipset-5-000-mAh-battery-and-Linux-support.884348.0.html)); two panel variants exist (the OpenABL model list has "Visionox").
- **Gaps (no source found):** suspend/resume, audio-jack detection, battery gauge/charging under Linux on the RP5 specifically. The nearest evidence is the [Batocera SM8250 tracker](https://github.com/batocera-linux/batocera.linux/issues/12562) (wake display issues, audio stutter after suspend; same SoC, not ROCKNIX). The ROCKNIX page has no known-issues section. Azahar/melonDS speed on Turnip under Linux: **unmeasured** (also open in `docs/os-base.md`). The postmarketOS RP5 page redirected to an unfamiliar host and was not read.

## 3. Mapping to EternalOS (task 4)
`devices/rgds/` has: `device.json`, `buttons.toml`, `boot/` (U-Boot `boot.cmd`, `extlinux.conf`, `build.sh`, bench helpers), `card/` (Rockchip-specific: U-Boot 2026.01 + TF-A + rkbin DDR blob, idbloader at LBA 64, kernel.org + ROCKNIX patches, ESP/boot_a/b/system_a/b/data layout), `layer/`, `devices/rgds.screens.toml`, OTA files. `docs/rgds-card-boot.md` sections: 1 Boot chain, 2 Licences, 3 GPL source release, 4 Build plan, 5 Open questions.

An `devices/rp5/` would **not** reuse the RG DS card work; it follows the `devices/duo/boot/README.md` recipe (OpenABL + BLS entry), which is exactly why it helps the Duo:

| Piece | RG DS | RP5 |
|---|---|---|
| Loader | U-Boot built from source, on the card | ABL (stock via boot menu, or OpenABL); **no U-Boot, no rkbin blob**. The ROCKNIX SD image supplies the Linux side; our own partitions need an OpenABL-readable boot entry (BLS/UKI per the Duo README, unverified). |
| Kernel/DTB | kernel.org + ROCKNIX patches, RK3568 DTB | same ROCKNIX tree, **SM8250 (Pocket 5) DTB**; firmware is Qualcomm blobs, some not redistributable (extract from the user's own Android partitions, per Duo README) |
| Slots/ESP | our GPT on a card | A/B in Android's own GPT is untouched; our `boot_a/b`, `system_a/b` live on the SD card (Option A needs a ROCKNIX-style FAT partition the menu can find, **open**) |
| Input | `gpio-keys-control` + adc joystick | RP5 pad is a USB/HID-style gamepad plus sticks; new `buttons.toml` from `evtest` (the repo's `thor/buttons.toml` is an unverified stub, the same shape) |
| GPU | Mali (libmali) | Mesa freedreno/Turnip, shared with the Duo |
| Screens | two 640x480 panels | one panel; `rp5.screens.toml` with a single output |

**One screen for dual-screen homes.** The DS-family homes need top and bottom on one 16:9 panel. Options: stacked (top over bottom, each letterboxed to 4:3: at 1080p each is ~810x608 at best if halved... practical: ~1440x1080 split gives two ~540-high 4:3 areas), or one screen at a time with a swap button. Azahar already supports custom/swappable layouts (a [discussion](https://github.com/azahar-emu/azahar/discussions/860) shows hand-edited layouts and screen swap, with config keys that changed between versions); preset single/large/hybrid/swap modes in Azahar and melonDS' vertical/hybrid/single modes are from general knowledge and **unverified here**. The home is our own UI, so it can render both screens in a stacked layout itself and hand the emulator a layout setting. ROCKNIX also supports an RP5 dual-screen add-on by manual `swaymsg` setup ([ROCKNIX page](https://rocknix.org/devices/retroid/retroid-pocket-5/)): the same multi-output model `rgds.screens.toml` already uses.

## 4. Retroid Pocket Duo (task 5)
Public (announced Sept 2026; [Retro Handhelds](https://retrohandhelds.gg/retroid-pocket-duo-everything-you-need-to-know/), [Notebookcheck](https://www.notebookcheck.net/Retroid-reveals-Pocket-Duo-s-processor-shows-off-the-handheld-in-transparent-purple.1393246.0.html)): Qualcomm **Dragonwing Q-7790** (IoT cousin of Snapdragon 7 Gen 4, Adreno 722), 5.5" 1080p 16:9 120 Hz top + 4.5" 1280x960 4:3 120 Hz bottom, 8 GB / 128 GB UFS, 6000 mAh, Android 16, $269, shipping from mid-October. Touch on each screen is not stated. Duo Lite uses QCS6125/Adreno 610. Placement vs SD865 and "30% faster than 7 Gen 3" are speculation. **No source says anything about Linux, ROCKNIX or the bootloader on the Duo.**

**Discrepancy in the repo:** `devices/duo/boot/README.md` says the SoC is "Snapdragon 8 Elite class" (`sm8750`); public sources say Q-7790 (a 7-series class part). That README's DT name, firmware names and "OpenABL needs bootloader unlock" are therefore stale; treat them as unverified.

Carries over from the RP5: the OpenABL-vs-SD boot approach, the BLS/UKI entry work, Qualcomm firmware extraction, the Turnip/freedreno GPU stack and Azahar speed measurement method, the Sway/DRM multi-output screen map, the Android-side install flow. Does not carry: kernel/DTB (different SoC generation; Adreno 722 vs 650 needs newer Mesa/kernel support, unknown), panel DSI names, input, audio/touch, and whether OpenABL/ROCKNIX will ever support the Duo (nothing public). The RP5 is a **single** screen, so it proves nothing about the two-panel DRM output; the RG DS already proves that part.

## 5. PSP / Vita homes (task 6)
`docs/spikes/psp-home.md` and `vita-home.md` are not on `origin/main`, and branch `eternalos-psp-vita-home-spike` is not on the remote yet, so they were not read. `devices/vita.md` covers a different handheld. What the RP5 adds, from the hardware alone: a single 16:9 1080p screen, which matches those consoles' one-screen shape (no stacking needed), and SD865-class performance headroom compared with the RG DS's RK3568. It does not change the home UI design, emulator licensing, game-library handling or the boot-chain work. Revisit once the Deck spike lands.

## 6. Recommendation (task 7)
**Smallest first step (no boot-chain write):** Option A. Flash the ROCKNIX SM8250 image to a **spare** SD card, boot it through Retroid's stock menu, and read from ROCKNIX's shell: `uname -r`, DT model, `swaymsg -t get_outputs`, `evtest` for the pad, `vulkaninfo --summary` (confirms Turnip), `/sys/class/power_supply`, one suspend attempt. That answers most of §2's gaps and seeds `devices/rp5/{device.json,buttons.toml,rp5.screens.toml}` without changing the device. Android data stays untouched. Next, swap in the EternalOS userland (`system-arm64` plus our `devpack`) on that card's data partition booted by ROCKNIX's own kernel.

**Questions for Kyle (anything touching the boot chain is his call):**
1. Is a spare microSD OK to wipe for Option A? (Required; the card is wiped.)
2. Is flashing OpenABL (Option B, replaces the device's ABL) ever acceptable on this unit, given it holds his ROMs, apps and data? Recommended answer: not for the first step; only after a full backup of internal storage, and only if Option A's boot menu cannot load our own boot entries. Note an OTA can revert the ABL.
3. Should the home use a stacked layout, a swap button, or both on one screen?

**Sized steps (work step; device runs need Kyle to insert the card and confirm the menu):**
1. Read-only `getprop` + record OTA/slot (1 short run).
2. Flash spare SD with ROCKNIX SM8250 and capture the probes above (1 run, with Kyle present for the Vol+ menu).
3. Write `devices/rp5/` metadata and the single-screen `rp5.screens.toml` (1 run, no device).
4. Stacked-layout in the home plus Azahar/melonDS layout setting; test in the VM (1-2 runs).
5. Boot EternalOS userland under the ROCKNIX kernel from the card (1-2 runs, device).
6. Measure Azahar/melonDS speed under Turnip (1 run); decide go/no-go on Option B.
7. Fold findings into `devices/duo/boot/README.md`, correcting the SoC (1 run).
