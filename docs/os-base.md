# OS base: our own OS, or build on another handheld OS? (research 2026-12-15)

Read-only research: web and source reading, no device, no build. Primary target the Retroid Pocket Duo; then the
Anbernic RG DDS, AYN Thor and RG DS (Kyle 12-15: several dual-screen devices later, so porting cost weighs heavily).
Earlier Duo research (SoC, Lineage 24 support, why mainline is far off) is `/tmp/duo-linux-report.md`; its findings are
reused, not repeated. Anything unsourced is marked **(guess)** or **(inference)**. "Unverified" = I could not read the
page or it does not say.

## Recommendation

**For the Duo: our own Debian userland (option 1), but not on our own kernel work. Take the kernel, device tree, firmware
and boot loader from the ROCKNIX/Armada/OpenABL ecosystem (option 4 used as a device-enablement layer, not as the
userland), booted through OpenABL.** Keep the sysbridge/sway/Azahar userland we already proved in the VM.
Why, in one breath: a Linux kernel for the Duo that drives both panels, touch, gamepad, audio, Wi-Fi and GPU, and a
boot loader that boots it from the SD card or UFS and still boots Android, **already exist and ship today** (Armada
20261109, 2026-11-09: "The Retroid Pocket Duo is fully supported, dual screens and all"). That removes the biggest cost
(the kernel port) that `/tmp/duo-linux-report.md` section 7g feared, and the same enablement layer covers the Thor, the RG
DS and (in review) the RG DDS.

**Runner-up: stripped LineageOS 24 (option 3)**, Duo-only. Pick it if the Linux checks below fail (suspend, battery,
camera, GPU speed) or Retroid starts blocking the ABL replacement.

**Not recommended as the base: ROCKNIX/Knulli/muOS/Batocera as the whole OS.** They are frontend-first (EmulationStation),
none lists the Duo, and the "boots straight to the 3DS HOME Menu, nothing foreign visible" goal needs our own session.
Armada is the one that already runs on the Duo, but it is a SteamOS-like KDE/Gamescope system, so it is a kernel and
bootloader donor for us, not a base.

**What would change the answer:** (1) Duo suspend/battery/3DS camera not working on Linux; (2) Azahar+Turnip on Adreno
722 too slow for the target titles under Linux (Android numbers do not transfer); (3) OpenABL needs an unlock Retroid
withholds; (4) Armada's/ROCKNIX's Duo kernel is not redistributable the way we need (see licensing); (5) the Thor, DDS and
Duo drift to different kernels so the "one Qualcomm image" saving evaporates.

## What exists for the Duo today (sourced)

| Fact | Source |
|---|---|
| Retroid published a Linux 7.3 kernel (`retroidpocket/v7.3`), audioreach-topology v1.0.5 and alsa-ucm-conf v1.2.16 for RP6, Nova and Duo (SoC listed "Eliza"). Works per the announcement: both Duo panels, touch, RSInput gamepad, speakers/headphones/mics, WCN7750 Wi-Fi/BT, GPU, video decode/encode, USB-C DP alt, UFS, microSD, PWM fan. **Not stated: suspend, battery/charging, cameras, sensors, unlock, licence.** A reader calls it a downstream, unreviewed patched kernel. Aimed at developers; no installer. 2026-10-21. | [retrohandhelds](https://retrohandhelds.gg/retroid-announces-mainline-linux-support-for-a-few-of-its-latest-handhelds/) |
| **OpenABL** (Open Handheld Collective): Qualcomm's ABL with one patch and a menu; standard Linux boot (BLS entries, UKI, or `\EFI\BOOT\BOOTAA64.EFI`) from internal storage, SD or USB; Volume Down opens the menu, `fastboot reboot bootloader` also opens it and **fastboot still works while the menu is up**; Android boots from its own partitions "including verified boot and recovery"; boot choice kept in the last 4 KiB of `misc`; chipsets listed include **Q7790**, SM8250, SM8550, SM8650, SM8750; GPL-3.0-or-later (+ linking permission for Qualcomm ABL; GPL-2.0 kernel patch for `qcom_scm` allowlist). Self-updates without fastboot after the first install. A bad ABL on the active slot is not auto-recovered; recovery is EDL (9008) with the device's flat build. | [OpenABL README](https://github.com/OpenHandheldCollective/OpenABL) |
| **Armada OS** supports the Duo (listed as SM7750) since 2026-11-09. Same image for every supported handheld, "Device model" chosen in the OpenABL menu. Fedora bootc, KDE Plasma/Plasma Mobile, Gamescope, kernel 7.2.x = mainline base plus a patch series that cherry-picks from `RetroidPocket/linux` (e.g. the uncompressed 1280x960 Nova/Duo panel, a serial-geni change for the Duo gamepad MCU). Dual screen: Steam on top, Plasma Mobile below; Azahar and melonDS "use both screens"; "bottom screen sleeps and wakes with the top screen". Release note: "Adreno 722 gets a tuned Mesa driver that lets 3DS games run at 4x resolution" (a project claim; no patch found). Known-issues page has no Duo entry; Duo suspend, battery, Wi-Fi, audio, touch are not itemised. Armada's own code GPL-2.0-or-later. | [armadaos.dev](https://armadaos.dev/downloads/), [repo](https://github.com/armada-os/armada) |
| Install on Duo today: write the image to a 64 GB+ SD card, boot stock Android, copy the `openabl` folder to internal storage, run `backup_abl.sh` then `flash_abl.sh` through Retroid's own **Settings > Handheld Settings > Advanced > "Run script as Root"**, hold Vol- at power-on, set Device model and Boot mode = Linux. **No bootloader unlock is mentioned.** Android stays installed. | [Duo setup guide](https://retrohandhelds.gg/retroid-pocket-duo-setup-guide/), [Armada flashing](https://armadaos.dev/getting-started/flashing-to-an-sd-card/) |
| ROCKNIX does **not** list the Duo (Retroid: RP5, RP6, Flip2, Mini, Nova; AYN: Odin 2/Mini/Portal, Thor, Odin 3). No Q7790/SM7750 PR found. Its Duo **Lite** is a different SoC (SM6115). | [rocknix.org](https://rocknix.org/), [ROCKNIX repo](https://github.com/ROCKNIX/distribution) |
| Armada's setup page calls it "the only custom firmware currently available for the Duo". | [setup guide](https://retrohandhelds.gg/retroid-pocket-duo-setup-guide/) |
| Knulli: official devices include RP5, Miyoo Flip, GKD Pixel 2; Batocera 43 added RP6, AYN Thor, Odin 2 Mini; muOS: nothing found for the Duo. None lists the Duo. | web search results 2026-12-15 (not individually fetched) |
| Halium: docs list `halium-12.0` as the newest base branch; device overview newest entries are Galaxy Tab S7 and Mi A3; no Retroid/AYN/Snapdragon 8 device. Droidian's device page did not render. The Duo ships Android 16 on a 6.6 vendor kernel. postmarketOS: only RP5 (unpackaged) per the earlier report. | [Halium docs](https://docs.halium.org/en/latest/porting/get-sources.html), report 7g |
| LineageOS has an official `rpduo` build (A/B, fastboot, maintainers AnierinBliss, balika011, LuK1337, niclimcy), wiki unreadable (403). Unlock policy unconfirmed, generic unlock wipes data. Third-party page; no Treble/GSI record. | [thecustomrom](https://thecustomrom.com/devices/retroid-pocket/rpduo), report section 7 |

## Dual-screen devices after the Duo (identified)

| Device | SoC | Linux status today | Source |
|---|---|---|---|
| **Anbernic RG DDS** ("Dream Dual-Screen", announced 2026-10-09) | Snapdragon G2 Gen 2 (8 cores 1+4+3, Adreno A22; ROCKNIX's PR names the target `SM7675` and tests Turnip on "Adreno 735"). Panels 4.7" 1200x720 and 4" 960x720 IPS, 6000 mAh, active cooling. Price/date: one outlet says $299, another says TBD (**unverified**). Ships Android; OS/RAM/storage not stated. | ROCKNIX PR #3755 "SM7675: initial support for RG DDS", opened 2026-12-15, no reviews yet: both panels, touch, orientation, backlight, melonDS and DraStic spanning both screens, InputPlumber gamepad, audio, 2.4 GHz Wi-Fi, BT, **suspend from button and lid**, 1080p60 decode. Not working: gyro, install-to-internal, 5 GHz Wi-Fi auth, DP untested. Not in Armada. | [Gadgeteer](https://the-gadgeteer.com/2026/10/09/anbernic-rg-dds-dual-screen-handheld/), [PR 3755](https://github.com/ROCKNIX/distribution/pull/3755) |
| **AYN Thor** | SM8550 (Snapdragon 8 Gen 2), Adreno 740 | ROCKNIX: mainline kernel, Freedreno/Turnip, Sway + EmulationStation, Azahar hotkeys (HOME+L2 layout, HOME+R2 swap), **fake suspend**. Boot via OpenABL. Armada and Batocera 43 also. | [rocknix.org Thor](https://rocknix.org/devices/ayn/thor-sm8550) |
| **Anbernic RG DS** | RK3568 (Mali-G52), not Qualcomm | Mainline DT `rk3568-anbernic-rg-ds.dts` (`devices/rgds.md`), ROCKNIX supports it (RK3566/68 family, merged fixes e.g. #3727 deep wake with lid open). Boots by U-Boot from SD (`docs/installer.md`), **not OpenABL**. | repo docs, [ROCKNIX](https://github.com/ROCKNIX/distribution) |

ROCKNIX is switching from Sway to **KWin** (PR #3682 merged 2026-12-05, plus "kde: fix dual screen devices" #3730).
Our `docs/screens.md` uses sway; the compositor is ours to choose, but follow what the donor kernels' DRM output naming
and DRM leasing do.

## Comparison table

Columns: Duo support today (D); native feel (N); Azahar speed (A); sysbridge and OTA (S); WebUSB installer fit (I);
**porting to Thor / RG DDS / RG DS and image count (P, weighted most)**; licensing (L); size in work step (R).
One run = one spec, about 1-2 h at median (`/tmp/eternalos-specs/SKILL.md`); numbers are **guesses** from that velocity.

| Base | D | N | A | S + OTA | I | P | L | R |
|---|---|---|---|---|---|---|---|---|
| **1. Our Debian + a mainline-ish kernel we port ourselves** (nothing donated) | Nothing of ours. Needs the MCU gamepad driver, vendor display, GPU kernel side: no mainline `kera`/Q-7790 files in what the earlier report checked. | Best: we own boot. Splash held by DT `splash_region`, no logos beyond OEM boot logo. | Turnip on 722 not measured. | Full control: NetworkManager, systemd, A/B rootfs. | Fastboot to our image. | Every SoC is its own kernel port: Thor easiest (mainline SM8550), DDS (SM7675/G2 Gen 2) new, RG DS has mainline DT. Per-SoC images. | GPL kernel; our code ours; blobs per device. | Duo 12-20 runs, +4-8 per extra SoC **(guess)** |
| **1b. Our Debian userland + donor kernel/DT/OpenABL from ROCKNIX/Armada (recommended)** | Panels, touch, gamepad, audio, Wi-Fi/BT, GPU, fan reported working in Retroid's kernel and Armada. Suspend, battery, camera unverified. | Same as 1; OpenABL menu appears only on Vol-. Splash needs `splash_region` in the DT (OpenABL README). Nothing foreign if our session is the only one. | Android: Notebookcheck reports some light 3DS games at 4x on Duo, others 2-3x (2026-11-09, Azahar 2127.0 RC, secondary). Linux: only Armada's unbacked "4x" claim. | Same as 1. | Install through OpenABL's fastboot (still usable in its menu), or SD write. | **Qualcomm devices share one kernel tree, one boot loader, and a DT chosen by OpenABL's "Device model": one Qualcomm image (Duo, Thor, DDS later) with per-device DTB, firmware and `screens.toml`.** RG DS is a second image (U-Boot SD path, `docs/installer.md`). Rootfs and userland shared. | Kernel GPL-2.0; OpenABL GPL-3.0; firmware blobs: ship only what linux-firmware and the donors allow (check). | Duo 5-8 runs, Thor +2-3, DDS +2-4 (PR still new), RG DS already planned **(guess)** |
| **2. Halium/Droidian/libhybris on the Android 16, 6.6 vendor kernel** | None found (Halium docs top at Android 12; no 8-series devices). | Android vendor stack still booted underneath; GPU via libhybris EGL, Vulkan not stated. | Unknown; Vulkan via libhybris unproven. | Droidian has its own stack; sysbridge possible. | Fastboot, needs unlock. | Per-device Halium port (vendor image + kernel) each time: worst. | Vendor blobs + LXC Android container. | 25+ runs for the Duo alone **(guess)**; not recommended. |
| **3. Stripped LineageOS 24 (runner-up)** | Official `rpduo` build; two displays, IDC touch, gamepad MCU driver, fan already modelled (report 7c). Suspend unconfirmed, Lineage dual-screen overlays churned in Nov. Camera HAL exists. | Android boot animation and SystemUI must be removed (we own the HOME app and bootanimation). Boot time unmeasured. | Android Azahar: light games 4x, others 2-3x (secondary report). Custom Turnip builds exist for Adreno 722 (setup guide). | System settings via Android APIs; A/B OTA exists in common.mk; we serve `payload.bin`. | Fastboot flash, **needs bootloader unlock, wipes data, policy unconfirmed.** | Thor and RG DS have no Lineage tree for us (Thor: unverified, RG DS no); each device = new Android port. DDS ships Android 14-16 era **(unverified)**. Per-device images. | Apache/GPL + proprietary blobs from TheMuppets; we cannot host Retroid firmware. | Duo 8-12 runs (report 7f), each new device 8+ **(guess)** |
| **4a. ROCKNIX as the whole OS** | Not supported on Duo; no PR. Duo Lite only. | EmulationStation first; replace with our session = fork. | Turnip on Thor; no Azahar numbers published. | Own settings model; OTA by ROCKNIX tarballs. | Install by OpenABL on SM8550 etc. | Best coverage today: RK3566/68 (RG DS), Thor, DDS (PR open), more. **Per-SoC builds** (one image per SoC family). | GPL-2.0, README also mentions NonCommercial/ShareAlike terms (**check before redistributing**). | Fork + replace UI 6-10 runs, Duo port 6-10 **(guess)** |
| **4b. Armada OS as the base** | Duo fully supported per project (11-09), one image for all devices. | KDE/Gamescope Steam-style; hiding it all is a rework. | Project claims 4x on Duo. | Own settings (Armada Control); Fedora bootc updates. | Same OpenABL path. | One image across Qualcomm devices already; no RG DS (Rockchip), DDS not listed. | GPL-2.0-or-later own code; components keep licences. | Fork and strip 8-12 runs **(guess)** |
| **4c. Knulli, muOS, Batocera, ArkOS** | No Duo support found. | Frontend-first. | n/a | n/a | n/a | Mostly Rockchip/Allwinner handhelds; Batocera 43 added Thor and RP6 | Mixed GPL | Not evaluated further. |

## How sysbridge and OTA fit the recommended base (1b)
- Wi-Fi: NetworkManager (as in the VM). Brightness: DRM backlight sysfs per panel; Armada notes the bottom screen sleeps
  and wakes with the top, which our sysbridge must do itself. Sleep: Armada says native s2idle is "currently a
  work-in-progress"; ROCKNIX Thor uses "fake suspend"; the DDS PR reports real suspend from lid and button. **Suspend is
  the main per-device risk.**
- OTA: A/B on our own rootfs partition, kernel+DTB on the ESP replaced by sysbridge. OpenABL updates itself without
  fastboot, so the boot loader can be updated by the same OTA after the first install. Never carries Nintendo files.

## WebUSB installer fit
- Today's installer (`docs/installer.md`) streams an image through a loader booted by fastboot. For the Duo that means the
  OpenABL fastboot, not Retroid's stock one: first install needs the root-script step on Android (Retroid's own "Run
  script as Root" menu per Armada's guide), then fastboot works from OpenABL's menu and from `fastboot reboot
  bootloader`. A fully locked Duo bootloader would not block OpenABL as documented, because no unlock is mentioned
  (**unverified**; the images are test-signed by qtestsign, which suggests ABL signature is not enforced, **inference**).
- Written where: `abl_a`/`abl_b` (once), then rootfs and ESP on UFS or the SD card; `userdata` can also hold a disk image
  (OpenABL finds its ESP automatically).
- The RG DS path stays the SD-card route; Thor and DDS ride the same OpenABL path as the Duo.

## Licensing and redistribution
- Linux kernel GPL-2.0; OpenABL GPL-3.0-or-later with a linking exception for Qualcomm ABL (built from Qualcomm edk2
  CodeLinaro source); Armada GPL-2.0-or-later own code. ROCKNIX is GPL-2.0 with "NonCommercial/ShareAlike" wording in its
  README, which needs reading before we redistribute its packages.
- Firmware blobs (Adreno/Qualcomm DSP, Wi-Fi WCN7750, gamepad MCU `mcuapp_firmware`): ship only what `linux-firmware`
  carries; extract the rest from the user's own device at install time. Not settled; check 9 below.
- No Nintendo files anywhere; unchanged.

## Open checks (device tests only)
1. Does the Duo's stock Retroid firmware let us run `flash_abl.sh` through "Run script as Root" on a locked bootloader, and what does OpenABL do if `abl` is not accepted?
2. Boot a Debian rootfs on the Duo kernel (Armada's or Retroid's 7.3): both panels, both touch controllers, gamepad MCU firmware, audio.
3. Suspend/resume on the Duo (both panels, Wi-Fi, gamepad MCU) and standby drain; same on Thor and DDS.
4. Battery gauge, charging state, fan, brightness per panel through sysfs.
5. 3DS camera: does the Duo have a camera and is there any Linux driver (CAMSS) for it. Not stated anywhere I read.
6. `vulkaninfo` under Turnip on Adreno 722 (Vulkan version, needed 1.1), Azahar at 1x/2x/4x on named titles against Android numbers; same on Thor 740.
7. Boot time from power button to HOME, and what shows before it (OEM logo, OpenABL menu only on Vol-, kernel splash via `splash_region`).
8. Azahar separate-windows layout on two DRM outputs of the Duo under sway (or KWin) with two swapchains; touch mapped per output.
9. Which firmware files the image can legally carry; the licence terms of the ROCKNIX/Armada packages we would reuse.
10. Who maintains the Duo patch set (tjstyle? Retroid?) and how it tracks upstream; whether it boots Retroid's v7.3 or Armada's 7.2.x.
11. RG DDS: when it ships, price, unlock/root path (Anbernic), and whether PR #3755 lands.
12. Whether OpenABL "Device model" lets one ESP carry DTBs for Duo, Thor and DDS (Armada does this today, so likely yes).

## Sources
Listed inline. Not readable from this host (403): Notebookcheck, HotHardware, wiki.lineageos.org. Facts from them are marked secondary or unverified.
