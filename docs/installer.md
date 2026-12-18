# Web installer research (2026-12-15)

Goal (Kyle): easiest possible install, no zip + Etcher, no custom installer program. The site asks for the user's own
3DS files and installs them with the OS. A browser without WebUSB is asked to switch.
Status labels: **[src]** = read in a linked source this session, **[mem]** = from memory, check before building,
**[dev]** = measured on our device (`devices/rgds.md`).

## Recommendation

1. **Pattern: "stage over fastboot, stream over a vendor USB pipe".** The site (Chrome/Edge, WebUSB) puts the device
   in its bootloader, sends a tiny stage image (a kernel + initramfs we build, <= 4 MB on the RG DS) with
   fastboot `boot` (RAM only, nothing written), and the stage exposes a WebUSB-friendly vendor interface. The site
   then streams the OS image and the user's checked system files through it, and the stage writes them to the
   target storage. The site is static pages plus our stage image; no installer program, no driver on Linux/macOS/
   ChromeOS. Windows: the stage ships a WinUSB MS OS 2.0 descriptor so Windows binds the inbox WinUSB driver by
   itself **[src: Microsoft]**; fastboot-mode itself may still need a driver on Windows **[src: Android Flash Tool and
   LineageOS web tool say so; one forum report says clean Win10/11 worked]**.
2. **RG DS: OS on microSD, Android untouched, no bootloader unlock.** Stock U-Boot already boots a Rockchip-style
   SD (idblock at LBA 64) before eMMC **[dev]**, and Anbernic's own Linux, ROCKNIX, Knulli and GammaOS all install this
   way, card in = Linux, card out = Android **[src: retrohandhelds.gg, notebookcheck]**. The stage writes the SD, so
   the user never touches Etcher. Open risk: whether locked U-Boot (`unlocked:no`, `secure:yes`) accepts
   `fastboot boot`; untested, and the >~9 MB download stall limits the stage size **[dev]**.
3. **Retroid Pocket Duo: fastboot over WebUSB, the same shape as the LineageOS web installer.** Needs a bootloader
   unlock (wipes data) and a flash to internal storage; no SD route on Qualcomm ABL **[mem]**.

Ranked fallback if `fastboot boot` is refused on the RG DS: the site drives **WebADB** (Android debugging over WebUSB,
e.g. Tango/ya-webadb **[mem]**) to run a one-time root-free helper; but a non-root Android app cannot write raw SD
sectors, so this only works for a card the user pre-formatted, see option C below.

## Prototype (2026-12-15): what is built and proven

Code in `installer/` (README there). Proven without a device by `installer/test/run-vm.sh`: the loader on a virtual USB
device controller (`dummy_hcd`) in a QEMU guest, driven by the page's own modules over the `usb` package's WebUSB API.
**[dev-less]** means proven only against the virtual controller, not on hardware.
- Loader: configfs gadget + FunctionFS, one vendor interface (`FF/44/53`), bulk in/out. **[dev-less]**
- RG DS loader image: mainline 7.0 tinyconfig kernel + DWC3 gadget + FunctionFS + dw_mmc + RK817 + the loader as built-in
  initramfs, Android boot header v2: **2,570,240 bytes**, built once, **never booted**. Open: whether the locked U-Boot takes
  the dtb from the header-v2 `dtb` field or wants an RSCE resource in `second` (Rockchip BSP style); the SD is assumed to be
  `mmcblk1` via the DT alias.
- Chunk protocol (`installer/PROTOCOL.md`): CRC32 per message, 256 KiB chunks, bad chunk retried, per-entry readback
  CRC, resume from the loader's committed counts. **[dev-less]**
- Windows: MS OS **1.0** descriptors (string `0xEE` = `MSFT100`, vendor code `0xCD`, compat ID `WINUSB`) are served and
  read back correctly in the VM. **[dev-less]** An MS OS **2.0** BOS descriptor is *not* served: the kernel's
  configfs/FunctionFS exposes OS 1.0 and a WebUSB landing-page capability only, and no hook for the OS 2.0 platform
  capability (verified in kernel source 2026-12-15, `docs/usb-bridge.md`). Windows 8.1+ still honours OS 1.0 for devices it has not seen, but this
  must be confirmed on a Windows machine (it caches per VID/PID: use a fresh PID for tests).
- Site: WebUSB check with a "please switch browsers" panel; `android-fastboot` 1.1.3 (kdrag0n/fastboot.js, MIT, last
  release 2023-01, repo pushed 2024-11, used by the LineageOS web installer) vendored unmodified in `site/vendor/` for
  `getVariable` + `boot`; `showDirectoryPicker` with `<input webkitdirectory>` fallback; local file checks
  (`site/lib/rules.mjs`: key file, firmware package set with container header word, sizes; no hashes or names of
  Nintendo files); RemoteBlob over HTTP Range for the OS image; progress and resume. The page was **not** run in a
  real browser against hardware; fastboot.js's `boot` against locked U-Boot is untested.
- User files land under `private/` on the OS data partition (first boot decrypts and installs them with the existing
  `tools/` pipeline; that step is not part of the installer).
- Layout the checks expect (our definition, from `tools/`): `sysdata/aes_keys.txt`, `firmware/*.cia`, optional `nand/`,
  `sdmc/`.
- Data-partition writes: the loader writes the image raw, asks the kernel to re-read the partition table, mounts
  partition 2 (ext4) and writes the files there (`--mount`). Only the plain-directory path (`--files-root`) is tested.
  The OS image must carry the Rockchip idblock at LBA 64 and the GPT, since the installer writes it verbatim.
- Open: no resumability across a loader restart (the counts are RAM only; writes are idempotent so it just resends);
  stop-and-wait per chunk (SD write speed, not USB, is the expected limit); the pid.codes test PID `1209:0001`.

### RG DS: entering the bootloader without USB debugging (searched 2026-12-15)
**No documented button combination found.** Searched Anbernic's system-update page, ROCKNIX/Knulli/GammaOS install guides,
retrohandhelds.gg, Notebookcheck, the Handhelds Wiki (403 to automated fetch, not read), and GitHub issues. Every
install guide for the RG DS is "card in, power on" and none enters a bootloader mode.
- The only confirmed route is software: `adb reboot bootloader` / `adb reboot recovery` from running Android, which
  needs USB debugging **[dev, devices/rgds.md; gist: "adb reboot recovery"]**.
  Source: https://gist.github.com/ggtylerr/75750b7b26627d6b9cd95edf12b6b92d
- Rockchip convention, unconfirmed for this model: Vol+ held at power-on = loader (rockusb) mode, Vol- = maskrom; one
  RG DS Plus bug report cites it but the author's unit never enumerated.
  Source: https://github.com/JorreFog/BananaLinux/issues/183 . Loader/maskrom is rockusb, not fastboot, so it does not
  feed this installer anyway (option E above).
- Maskrom appears on its own when the eMMC is blank and no SD is inserted (a side effect of wiping Android, not an entry
  method). Source: https://github.com/Bananalinux/BananaLinux/issues/383
- Related RGxx3 work: U-Boot patches add a maskrom/download entry by holding the function button at power-up, read via
  ADC. Not shown for the RG DS. https://lists.denx.de/pipermail/u-boot/2023-October/534908.html
- Consequence: the page's step 3 must say "turn on USB debugging" (Settings > About > tap Build number, then Developer
  options). To avoid that, the site could drive WebADB (Tango/ya-webadb) to run `reboot bootloader` itself, which still
  needs debugging on, or the first run of ds-os-on-SD could be reached by the user just inserting a card (see below).
  To find a hardware combo, the cheap test is on the device: power off, hold each of Vol+/Vol-/L/R/Start + Power
  while connected to a PC and watch `lsusb` for `2207:0006`/`18d1:4d00`. Not run (no device access this session).
- Alternative that needs no bootloader mode at all: card-in boot. Stock U-Boot already boots a valid SD
  (`devices/rgds.md` Q3). The loader's job (write the SD) then has to be done by something else running on the card,
  i.e. the Etcher path this design exists to avoid. Keep fastboot `boot` as the design.

## Why not the obvious routes

- **Raw SD card from the browser: impossible.** WebUSB's protected interface classes (Mass Storage among them) cannot
  be claimed, card readers included; only Isolated Web Apps with `usb-unrestricted` bypass it **[src: Chrome
  intent-to-ship, WICG explainer]**. An IWA is an installed, signed bundle: it edges toward "our own installer".
- **File System Access API (`showDirectoryPicker`)** can write ordinary files to a mounted, already-formatted FAT
  card, but cannot lay down the idblock or partition table, and Chrome refuses some root/system folders (not
  confirmed for removable roots; test it). It is useful only for the "copy the user's files onto the OS partition"
  half, and only if the user mounts the card, which is an extra step.
- **Web Serial** is great for ESP-style flashing (esptool-js, ESP Web Tools; Chrome/Edge 89+) **[src]**, and a CDC-ACM
  gadget works with Windows' inbox driver **[mem]**. Its throughput is fine for a few hundred MB, but it can't enumerate
  vendor/fastboot devices. Option for the stage's data pipe if WinUSB descriptors prove troublesome.
- **WebHID**: no use here (HID class is protected too).
- **Rockchip maskrom/loader over WebUSB:** no web implementation exists **[src: search, none found]**. It would mean
  porting rockusb (rkdeveloptool) to JS; Windows needs Rockchip's driver; U-Boot's rockusb is eMMC-LBA read/write
  only, which means overwriting Android, and our device has no maskrom reboot mode **[dev]**. Rejected.
- **WebAssembly**: not a channel; it's where the site runs image decompression, FAT/ext header building and
  checksums locally. Fine in every target browser.

## Browser channels

| Channel | Chrome/Edge Win | macOS | Linux | ChromeOS | Android Chrome | Notes |
|---|---|---|---|---|---|---|
| WebUSB | yes | yes | yes (udev rule or root) | yes | yes **[mem]** | Firefox/Safari: none **[src: Mozilla]**. Windows needs WinUSB bound to the interface. |
| Web Serial | yes | yes | yes | yes | recent only **[mem]** | Firefox 151 has Web Serial, still no WebUSB **[src]**. |
| WebHID | yes | yes | yes | yes | partial | protected class, irrelevant |
| File System Access | yes | yes | yes | yes | no (SAF-style picker only) **[mem]** | no raw block access |
| WebAssembly | yes | yes | yes | yes | yes | compute only |

Windows driver friction per channel: WebUSB needs the interface on WinUSB. Android's fastboot interface is the
reason Google's flash tool and LineageOS's tool tell Windows users to install USB drivers **[src]**; our own stage
avoids it with MS OS 1.0 descriptors (the Linux gadget stack cannot serve OS 2.0; BOS needs `bcdUSB >= 0x0201`, settled with sources in `docs/usb-bridge.md`). Web Serial on Windows uses the inbox CDC driver.

## Proven browser flashers to copy

| Tool | Channel | What the user does |
|---|---|---|
| Android Flash Tool, LineageOS web installer, GrapheneOS web install (fastboot.js / WebUSB) | WebUSB | OEM unlock + bootloader mode + cable; Windows may need drivers **[src]** |
| ESP Web Tools, esptool-js | Web Serial | plug in, pick port, sometimes BOOT button **[src]** |
| fastboot.js (kdrag0n, android-fastboot on npm) | WebUSB | library to reuse: `download`, `flash`, `boot`, getvar **[src]** |
| Rockchip | none exists | use native rkdeveloptool/RKDevTool **[src]** |

## Per device

| | RG DS (RK3568) | Retroid Pocket Duo (Qualcomm) |
|---|---|---|
| Bootloader | U-Boot 2017.09, fastboot present, locked (`unlocked:no`) **[dev]** | Qualcomm ABL fastboot; Lineage supports the Duo (`rpduo`) per a third-party list, unlock policy unconfirmed **[src: thecustomrom]** |
| Enter bootloader | `adb reboot bootloader` (needs USB debugging); no button combo documented (searched, see Prototype section) | Vol-Down + Power on the sibling RP6 **[src: LineageOS wiki]**; Duo unconfirmed |
| Path | WebUSB fastboot `boot` of a <= 4 MB stage, then stream to SD; cap is the ~9 MB stall **[dev]** | fastboot flash the ds-os boot/vendor_boot/system images, as the Lineage web tool does |
| Where the OS lives | **microSD** (Android kept, card-out = Android). eMMC dual boot would mean eMMC writes: avoid | UFS only; A/B slots could hold Android in one and ds-os in the other (unproven); else replaces Android |
| User steps | enable USB debugging (hard-ish: tap build number), plug in, click, wait | unlock bootloader (wipes data, waiting period on some OEMs), button combo, plug in, click |
| Hard parts for us | stage kernel under 4 MB with DWC3 gadget + SD driver; confirm locked `fastboot boot`; WinUSB descriptors | ds-os boot image for the Duo, a signed-vs-unlocked check |
| Open before building | test 8 MB stage per `devices/rgds.md`; read the BCB/`misc` state after a wedge | confirm unlock and slot layout on hardware |

**Other dual-screen handhelds (e.g. AYN Thor):** the pattern carries over by SoC family. Qualcomm devices with
unlockable bootloaders reuse the Duo path (fastboot over WebUSB, same site code, different image set). Rockchip/
Allwinner-style devices that boot a microSD reuse the RG DS path. Only the stage image and a per-device manifest
(USB ids, enter-bootloader hint, image list) change. Thor unlock status: unconfirmed.

## System files: read locally, send over the same pipe

The loader stages each file beside its destination and publishes it by rename after checking its exact size and plan CRC32.
If the cable is pulled, the destination stays absent or keeps its previous contents until the transfer finishes. A
reconnect to the same running loader can continue the staged transfer.

The page reads the user's files with `<input type=file>` or drag and drop (no upload; verify the network tab is
quiet), validates them in WASM/JS, then sends them as extra chunks over the same USB channel to a directory on the
OS partition. Nothing touches our server, and the manifest the site fetches contains only our own files.
Checks before install (names generic, no Nintendo specifics here):
1. Required set present: console-unique data files, the firmware package set, the key/config file the pipeline needs
   (list lives in `tools/decrypt_cia.py` and `tools/install_cias.py`).
2. File sizes and container magic match; reject renamed or truncated files and archives.
3. Hash each file locally against a list of known-good revisions we publish (hashes only, never contents).
4. Region and version consistency across files (mixed regions fail at HOME).
5. Decrypt-readiness: a dry run of the key checks in WASM so a bad key fails before USB is touched.
6. Free-space check on the target partition before streaming; abort on any chunk CRC mismatch.
7. Strip nothing, rewrite nothing: files are stored exactly as supplied.

## Options by user effort

| Option | Steps | Hard steps | We build | Own installer? |
|---|---|---|---|---|
| **A. Stage + stream (recommended), RG DS** | 1 open site, 2 enable USB debugging, 3 plug in, pick device, 4 drop files, 5 wait, 6 reboot with card | USB debugging toggle | site, stage image (kernel+initramfs), WinUSB descriptors, SD writer | no: static site + a boot image |
| **B. Retroid Duo fastboot flash** | open site, unlock bootloader, combo, plug in, drop files, wait | bootloader unlock (wipes data), combo | site, boot/system images | no |
| **C. Site writes files to a pre-imaged SD** | user flashes a base image (Etcher) then the site copies files | the Etcher step the install flow avoids | site (File System Access) | no, but fails the goal |
| **D. IWA with `usb-unrestricted` raw SD write** | install the app, plug in a reader | enterprise-ish install, Chrome-only | signed Isolated Web App | effectively yes |
| **E. Rockusb via WebUSB** | maskrom/loader entry, drivers | drivers, overwrites Android | a JS rockusb port | effectively yes |

## Sources
- [Chrome: WebUSB interface class filtering](https://groups.google.com/a/chromium.org/g/blink-dev/c/LZXocaeCwDw)
- [WICG: unrestricted USB explainer](https://github.com/WICG/webusb/blob/main/unrestricted-usb-explainer.md)
- [Chromium USB blocklist](https://chromium.googlesource.com/chromium/src/+/HEAD/chrome/browser/usb/usb_blocklist.h)
- [fastboot.js](https://github.com/kdrag0n/fastboot.js), [Android Flash Tool](https://source.android.com/docs/setup/contribute/flash), [LineageOS web flash tools](https://wiki.lineageos.org/web_flash_tools)
- [GrapheneOS forum: Windows driver report](https://discuss.grapheneos.org/d/14267)
- [Microsoft: automatic WinUSB installation](https://learn.microsoft.com/en-us/windows-hardware/drivers/usbcon/automatic-installation-of-winusb), [Chrome: build for WebUSB](https://developer.chrome.com/docs/capabilities/build-for-webusb)
- [esptool-js](https://www.npmjs.com/package/esptool-js), [Mozilla Web Serial/WebUSB thread](https://connect.mozilla.org/t5/ideas/fully-support-web-usb-and-web-serial/idc-p/132782)
- [Radxa rkdeveloptool](https://docs.radxa.com/en/rock3/rock3a/low-level-dev/rkdeveloptool)
- [LineageOS RP6 install](https://wiki.lineageos.org/devices/RP6/install/), [thecustomrom: Retroid Pocket Duo](https://thecustomrom.com/roms/lineageos/rpduo)
- [retrohandhelds.gg: RG DS custom firmware install](https://retrohandhelds.gg/anbernic-rg-ds-how-to-install-gammaos-anbernic-linux-rocknix-and-knulli/), [notebookcheck: Anbernic Linux for RG DS](https://www.notebookcheck.net/Anbernic-RG-DS-gets-a-brand-new-Linux-OS-and-you-don-t-need-to-uninstall-Android.1297686.0.html)
