# Testing the whole setup without a device: the virtual handheld

One command runs what a person does before the first start: the real Connect install pages in a browser, a fake microSD, and the card booted in the arm64 VM.
Run it before the first device check.
On a Linux host the whole install flow (Connect with a games folder, a real exFAT card, the x86 VM) is `tests/install-flow-e2e.sh`; see `docs/install-flow-e2e.md`.

```
tests/e2e/virtual-handheld.sh [--card <release tag | rgds-card-*.img.xz>] [--real-files <private dir>] [--site <Connect site source>] [--viewport 390x844] [--skip-vm] [--keep]
```

The whole run is on the Mac (HVF, Playwright, and the card's exFAT volume mounted natively with `hdiutil`/`diskutil`; no FUSE, no Docker for the mount).
On Linux (the Deck, CI) pass `--skip-vm`: the browser half (steps 1 to 3 and the Manage walk below) runs against a plain folder standing in for the mounted ETERNALOS volume (no root, no exFAT driver); the VM, the exFAT volume itself and steps 4 and 5 stay on the Mac.
`--viewport WxH` sets the browser size (the screenshots are taken at 390x844 and 1280x900 before a release).
Defaults: `--card v0.0.0-fulltest.14` (downloaded read-only from `eternal-mu/docs` and checked against the release's `.sha256`), `--site $VH_SITE`.
`VH_SITE` is the CL repo's `<Connect site source>`. The harness runs `npm ci` and `npm run build:public` there if `dist-public` is missing (`--rebuild-site` forces it).
Nothing is deployed and the site's own build is never changed: the install page's card pin moves only in a scratch copy of the build.
Results go to `results/private/virtual-handheld/<time>/` (git-ignored): `results.md` (the table), `results.json`, browser screenshots (`install-*.png`, `connect-*.png`)
and VM screen captures (`vm-*.png`, both panels side by side). Exit 1 on any FAIL. SKIP and INFO rows are not red.
A run takes about 4 minutes on an M-series Mac (card write 20 s, browser 10 s, VM boot 1 min, VM checks and Connect 2 min); the first run also downloads the card (356 MiB)
and rebuilds the QEMU boot pieces in a Debian container (`tests/e2e/vh/boot-pieces.sh`, cached under `~/.cache/eternalos-vh/boot`).

## What happens

1. **Fake microSD.** A sparse 8 GB raw image. The release's `.img.xz` is decompressed into it the way a card writer does (Etcher and Raspberry Pi Imager decompress and `dd`; Connect hands that
   step to them). The report says so. The ETERNALOS volume (partition 7, exFAT) is mounted on the host.
2. **Browser.** Playwright Chromium walks the install pages of a local build: requirements, system files for the DS, DSi and 3DS homes, start home, language, Wi-Fi, games, the
   manual steps, *Check your download* (SHA-256 of the card), then *Choose the ETERNALOS drive*. Headless Chromium has no folder dialog, so the test injects a
   `showDirectoryPicker` stand-in (`browser/picker-standin.mjs`). It hands the page a directory handle named ETERNALOS whose files land in the mounted volume, refuses paths
   that leave it and symlinks, and exists only in the Playwright page. Every file Connect wrote is read back and compared by SHA-256, and nothing else may have been written.
3. **Fake system.** `vh_fakefiles.py` generates invented system files with the right names and sizes and obviously fake bytes (the DS BIOS and firmware, the DSi BIOS and NAND, the 3DS
   package files and key list, each with a "FAKE ... GENERATED FOR TESTS" marker, built from a keyed hash stream, never derived from a real file) and small test games
   (a valid DS header, a `.3dsx`, a `.nes`), and a stand-in PSP system update (`psp/EBOOT.PBP`, a PBP header with `PSAR` at DATA.PSAR; an optional extra, never counted as a home), plus one sparse game above the 900 MiB pre-start limit so the "left for later" path runs.
   **No test key or allowlist exists**, because none is needed: Connect (`src/lib/os/*`) and the OS (`sysbridge/firstboot.py`, `modes/common/homes.py`, `usbbridge/gamecheck.py`)
   check names, sizes, header words and key-line shape only. `tests/unit/test_vh_guard.py` keeps it that way (no test hook in anything that ships, no mention of the fakes in
   those checks), and the run scans the public build and the card's own image for the hook names (`steps.FORBIDDEN_IN_PUBLIC`).
   `--real-files <dir>` uses your own files from a private folder laid out `ds/ dsi/ 3ds/ games/` instead. They are read in place, never copied into a repo, and the
   manifest and results stay under the private results dir.
4. **Virtual handheld.** The card is cloned (APFS copy-on-write), partitions 1 and 2 are replaced by the QEMU boot pieces (same sizes), and `tools/run-arm64.sh` boots it (qemu virt, HVF,
   edk2, two 640x480 panels). Checks: the first frame; the games partition grows to the card's end and stays exFAT with its label; every file is still there byte for byte;
   `homes.status` enables the DS, DSi and 3DS homes; `setup.json`'s language applied; the Wi-Fi profile was created and the password is gone from the card (checked inside the VM, then
   again by mounting the card on the Mac after shutdown and scanning every file); the first-run installer client and its marker; crash reports; the home picker's content;
   DS mode with the invented firmware; the settings store; and no test hook in the image.
4b. **Manage page, simulated handheld.** `browser/manage-flow.mjs` opens the hosted `/os/manage/?fake=1` (the site's own simulated handheld, since headless Chromium has no WebUSB) and does what the install page promised for later: the games that did not fit (the list the install page kept in the browser), the PSP system update (*Add files* turns the PSP home on), Games, and the update (current and latest version, *Update now*, "up to date"). It runs in `--skip-vm` runs too.
5. **Connect to the running VM.** The handheld's own Connect page (served by the VM on its Wi-Fi address) is opened in Chromium through a forwarded port, using the network transport the
   device already has (`ws://<host>/bridge`, docs/connect-wifi.md, `installer/PROTOCOL.md`). No new transport was added. The harness logs in with the password the handheld shows, then checks the
   home list, the free space, that Games lists what the install copied, and sends one more game from the browser and finds it on the card.
   The hosted `/os/manage/` page, whose "games that did not fit" card reads a list kept in the browser's storage on the site's origin, only speaks WebUSB; it is not driven.
   The device page's Add games uses the same `put` path that card uses, so the send is covered, the card's list and matching are covered by the site's unit tests.

## What differs from the RG DS

- **Boot chain.** esp and boot_a hold the QEMU pieces (UEFI, GRUB, a Debian kernel), not U-Boot and the Rockchip kernel. system_a, the data and games partitions and the GPT are the card's own.
  The first-boot grow, `setup.json` handling, sysbridge, the session and the emulators are the card's code.
- **No Wi-Fi radio.** The harness loads `mac80211_hwsim` for the first start so the Wi-Fi profile can be created, then swaps in a dummy `wlan0` with the address the forwarded port reaches.
- **Device profile.** The QEMU profile has other file roots than the RG DS. The harness bind-mounts a copy with the RG DS's games and screenshots roots (from `devices/rgds/device.json`) so the Connect page lists the right folders.
- **No device pack.** The RG DS ships `ota.json` and its release file in the device pack, which the VM does not have, so the handheld reports its version as unknown and the update check is a SKIP row.
- **Graphics.** llvmpipe, no GPU, so frame rates and anything the Mali driver does are not representative.
- **Fake files.** The DS and DSi emulator start with invented firmware and draw nothing (blank panels in `vm-03-*.png`). The 3DS emulator cannot start a HOME Menu from invented package files.
  `--real-files` is the way to see those menus.

## What it cannot catch that the RG DS can

U-Boot and the Rockchip boot path and A/B switching, the real kernel's drivers (display panels, touch, audio, buttons, battery, charging, sleep and wake), the GPU and its thermals,
real Wi-Fi and Bluetooth, the USB gadget and WebUSB (so the hosted Manage page and the Add files dialog on a USB cable), real exFAT behaviour of the card and its writer
(macOS writes `._*` files and `.fseventsd`, which the harness ignores and notes; they are under the 64 KiB package-file floor), real system files and their decryption, and speed.

## Reading a red row

Red rows on the shipped card are findings, not harness noise. As of v0.0.0-fulltest.14 with fake files:

- The release card has no `eternalos-firstboot` client in `/opt/azahar/usr/bin` (CI does not build it; only `tools/imgsync.sh` puts it on a dev image), so the install step (copying the 3DS files
  into the emulator's data) never runs and the "System files missing" and "Setting Up" screens never appear.
- With 3DS as the start home and files the emulator cannot start from, the emulator exits with a crash report and the panels stay on the splash. The docs promise a message, not a crash.
- With the first-run client on the image (since the firstboot-in-image change) and invented 3DS package files, the install step fails: "Setup: install failed" crash report (`firstboot:install:step_failed`), no `.firstboot-installed` marker, and the 3DS session's teardown adds reports (`hang`, `exit255`) that make the "no crash reports" and the DS-home crash-count rows red. Only `--real-files` can turn those green.
- (Fixed on the site: the complete page now says Connect already sent the language, Wi-Fi and time zone.)

## Files

`tests/e2e/virtual-handheld.sh` (entry) and `tests/e2e/vh/`: `run.py` (the steps), `vh_card.py` (write and mount), `vh_fakefiles.py`, `vh_vm.py` and `vh_vmphase.py` (the VM), `vh_report.py`,
`vh_steps.py` (the pure logic), `browser/` (`install-flow.mjs`, `manage-flow.mjs`, `connect-flow.mjs`, `picker-standin.mjs`), `boot-pieces.sh`.
Tests: `tests/unit/test_vh_*.py` (the node tests for the stand-in run from `test_vh_picker.py`).
`tools/run-arm64.sh` gained `DISK_FORMAT` (default qcow2) so the harness can boot the raw card image.
