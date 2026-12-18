# Install flow end to end (headless)

`tests/install-flow-e2e.sh` runs what a person does before and at the first start, on a Linux host with no device, and exits 1 on any failed step:

1. **Connect** (the real `/os/install` pages, a local build of the site) in Playwright: the RG DS, the release card's `.img.xz` checked by SHA-256, a fake microSD written the way a card
   writer does (decompress and `dd`, 8 GB sparse), one firmware folder per system (DS, DSi, 3DS, PSP) and **one games folder** sorted by system with gamemeta, the summary, then *Copy to the card*.
   Every file Connect wrote is read back and compared by SHA-256, and nothing else may have been written. The card's games partition is a real exFAT volume, loop-mounted with the kernel driver.
2. **The card in the x86 VM.** A scratch copy of the x86 dev image (this checkout's code, every system file the dev image carried deleted, see `tests/e2e/vh/x86-prep.sh`) boots with the card's
   exFAT volume attached as a second disk and mounted at `/storage/eternalos`. The VM checks what the OS can see: the volume, each file by SHA-256 inside the guest, the games in one
   folder per system, the homes the system files enable, Wi-Fi from `setup.json` becoming a saved network with the password gone from the card.
   The scratch disk is deleted at the end; `snapshot=on` keeps the card image itself unchanged.

```
tests/install-flow-e2e.sh [--card <release tag | rgds-card-*.img.xz>] [--site <Connect site source>] [--doc docs/install-flow-e2e.md] [--strict] [--skip-vm] [--viewport WxH]
```

Needs `node` and Playwright (from the site's `node_modules`), `gh` for the card download (cached in `~/.cache/eternalos-vh`), passwordless `sudo` (loop mount, scratch disk), `qemu-system-x86_64` and `/dev/kvm`.
The site is the CL repo's `site/upstream/web` (`VH_SITE`), built from `develop` with the folder-pick branch until it lands. `--doc` rewrites the table below. A run takes about 7 minutes.
Rows the x86 image cannot run are **blocked**, not red; `--strict` makes them red. No real firmware, BIOS or commercial game is used anywhere: the stand-ins are invented files with the
right names, sizes and headers (`tests/e2e/vh/vh_fakefiles.py`).

## What this run could not cover, and why

These are not test bugs; each needs something this host does not have. Repro for all of them: `tests/install-flow-e2e.sh --strict`.

- **The DS -> DSi -> 3DS -> PSP walk through the overlay (open a game, play 30 s, back to HOME).** The released card is arm64 and boots only on the Mac (HVF; this host has no `qemu-system-aarch64`).
  The only x86 system is the dev image `/mnt/build/eternalos/out/eternalos.img`, which has Azahar only: no melonDS (DS, DSi), no PPSSPP (PSP) and a one-panel `cage` session, so `eternalos-mode` has nothing to
  switch to (`swaymsg: Unable to retrieve socket path`). Even with the emulators, the stand-in DS, DSi and 3DS system files are noise by design (`docs/testing-virtual-handheld.md`): the emulators start and draw
  nothing, so "open a game" cannot be seen. Run `tests/e2e/virtual-handheld.sh` on the Mac for the arm64 VM, and the RG DS for the real homes. Needed to close this: an x86 build of the full image
  (`ARCH=amd64 image/build-system.sh` with melonDS and PPSSPP) and, for a visible home, the owner's own files.
- **Language and time zone applied at the end of first start.** Connect writes both into `setup.json` and the OS applies them when the first-start client finishes. The dev image has no `eternalos-firstboot`
  client (CI does not build it; `tools/imgsync.sh --firstboot BIN` adds it, built by `firstboot/build.sh` in Docker), so first start stays in phase `install` and the zone stays UTC. Wi-Fi is applied by sysbridge on its own and is checked.
- **The first-start screens (language, Wi-Fi skip, start home) are not drawn** for the same reason. Connect now sends all three, so a card from Connect should show none of them; that is not confirmed on screen here.
- **The dev image is stale and private.** It predates first start (no `/storage`, no `firstboot.json`) and is primed with its owner's own HOME data. The prep script copies it, deletes `nand`, `sdmc` and `sysdata`,
  and the copy is deleted after the run. A clean, shared x86 image would remove the need for it.
- Found while running: the old `choose games` step of the harness looked for the pre-folder-pick wording ("N classic games"); it now reads Connect's `#intake-summary`.

<!-- table:start -->

Last run 2026-12-18 09:34: 43 pass, 0 fail, 5 blocked, 5 notes

| Step | Phase | Expected | Seen | Result | Time (s) |
|---|---|---|---|---|---|
| 1 | setup | tools present (node; with the VM: qemu, hdiutil, diskutil) | - | pass | 0.0 |
| 2 | setup | card under test | rgds-card-0.0.0-fulltest.25.img.xz, sha256 24d5a7f77e9f…, 380 MiB compressed | note | 0.8 |
| 3 | setup | system files and games | invented stand-ins (13 system files, 4 games); no test key needed: Connect and the OS check names, sizes and headers only | note | 4.0 |
| 4 | site | public build holds no test hook (picker stand-in, test key, fake-file marker) | - | pass | 4.0 |
| 5 | site | install page pin | moved to v0.0.0-fulltest.25 in the scratch copy | note | 4.1 |
| 6 | connect install | install page loads | HTTP 200, "Requirements" | pass | 29.7 |
| 7 | connect install | page says EternalOS (no old product name) | - | pass | 36.6 |
| 8 | connect install | choose DS system files | Files ready | pass | 36.6 |
| 9 | connect install | choose DSI system files | Files ready | pass | 36.6 |
| 10 | connect install | choose 3DS system files | Files ready | pass | 36.6 |
| 11 | connect install | choose PSP system files | Files ready | pass | 36.6 |
| 12 | connect install | start home chosen | 3DS | pass | 36.6 |
| 13 | connect install | language and Wi-Fi entered | language 2, network "VH-TestNet" | pass | 36.6 |
| 14 | connect install | choose a games folder: Connect sorts the games by system and shows one summary | nes: 1 NES game; ds: 2 DS games; 3ds: 1 3DS game | pass | 36.6 |
| 15 | connect install | the summary leaves the non-game file out | What Connect found 1 NES game 2 DS games 1 3DS game Firmware and system files found for DS, DSi, 3DS, PSP Skipped: 1 file that is not a game | pass | 36.6 |
| 16 | connect install | manual steps are Download, Write, Copy to the card, Start | - | pass | 36.6 |
| 17 | connect install | Download points at the release card | https://github.com/eternal-mu/docs/releases/download/v0.0.0-fulltest.25/rgds-card-0.0.0-fulltest.25.img.xz | pass | 36.6 |
| 18 | connect install | Check your download accepts the card's .img.xz (SHA-256) | Checksum matches. Safe to write. | pass | 36.6 |
| 19 | connect install | microSD written by the stand-in writer (decompress, dd) and its ETERNALOS volume mounted | decompressed 7802454016 bytes into fake-sd.img (8000000000 bytes, sparse), as a card writer does; volume ETERNALOS (exfat (kernel driver, loop mount)) mounted | pass | 36.6 |
| 20 | connect install | Copy to the card offers the ETERNALOS drive and lists the files | Choose the ETERNALOS drive and Connect copies everything you picked: system files, BIOS, games and the setup file. It checks each file after | pass | 36.6 |
| 21 | connect install | Connect copied everything and checked each file after writing | Copied and checked. Eject the card safely, put it in the RG DS and start it. 1 game didn’t fit on the card. After the first start, connect the handheld here and add it. | pass | 36.6 |
| 22 | connect install | every system file is on the card byte for byte (read back, SHA-256) | 13 files | pass | 36.6 |
| 23 | connect install | system files are under system/ on the volume | - | pass | 36.6 |
| 24 | connect install | every game that fits is on the card byte for byte | 3 games | pass | 36.6 |
| 25 | connect install | system/setup.json holds start home, language, time zone and Wi-Fi | {"start_home":"3ds","time_zone":"America/Chicago","language":2,"wifi":{"ssid":"VH-TestNet","psk":"<set>"}} | pass | 36.6 |
| 26 | connect install | nothing else was written | - | pass | 36.6 |
| 27 | connect install | games over the pre-start limit are kept for later (Manage) | remembered: [{"path":"games/ds/fake-big-game.nds","size":996147200}] | pass | 36.6 |
| 28 | connect install | Start EternalOS: the last page says what happens on first power-on | First boot Connect already sent your language, Wi-Fi and time zone, so EternalOS skips its own setup screens. The menu you chose to start wi | pass | 36.6 |
| 29 | connect install | the page raised no script errors | - | pass | 36.6 |
| 30 | connect manage (simulated handheld) | Manage page loads | HTTP 200, "Manage your device" | pass | 49.7 |
| 31 | connect manage (simulated handheld) | connect the handheld (simulated) | Anbernic RG DS | pass | 49.7 |
| 32 | connect manage (simulated handheld) | the page offers the games that did not fit (kept by the install page) | Add the remaining 1 game Choose the same files again. They go over the connection, and only these are sent. Choose a folder Choose the game again Or drop a fold | pass | 49.7 |
| 33 | connect manage (simulated handheld) | the remaining game goes over the connection and the card goes away | Added. The rest are on your handheld. | pass | 49.7 |
| 34 | connect manage (simulated handheld) | PSP system update: Add files turns the PSP home on | PSP · On | pass | 49.7 |
| 35 | connect manage (simulated handheld) | Games lists the game that was added | Anbernic RG DS Connected Disconnect Device home Update Games Saves Screenshots Music Themes Storage Bug report Games Add games Drop your own game files here to add them to your device. 10 games Game 1 | pass | 49.7 |
| 36 | connect manage (simulated handheld) | Update shows the current and the latest version | Anbernic RG DS Connected Disconnect Device home Update Games Saves Screenshots Music Themes Storage Bug report Update Update channel Stable Beta Beta releases are still being tested and may contain bu | pass | 49.7 |
| 37 | connect manage (simulated handheld) | Update now installs and the page says it is up to date | EternalOS is up to date | pass | 49.7 |
| 38 | connect manage (simulated handheld) | no page says the old product name (EternalOS everywhere) | - | pass | 49.7 |
| 39 | connect manage (simulated handheld) | the page raised no script errors | - | pass | 49.7 |
| 40 | x86 vm | scratch system disk: this checkout's code, no system file left from the dev image's owner | prepared /mnt/build/eternalos-e2e-2437939/out/eternalos.img; scrubbed 0 named system files | pass | 323.7 |
| 41 | x86 vm | the card's system boots to a first frame | power-on to first HOME frame: 52.86s (guest uptime 49.65s; includes OVMF) | pass | 376.8 |
| 42 | x86 vm | the card's ETERNALOS exFAT volume mounts at /storage/eternalos | /dev/vdb7 exfat ETERNALOS | pass | 381.2 |
| 43 | x86 vm | every file Connect wrote is on the volume in the guest, byte for byte (SHA-256 inside the VM) | 14/14 files | pass | 384.7 |
| 44 | x86 vm | the games Connect sorted sit in one folder per system on the card | fake-test-game.nds -> games/ds/fake-test-game.nds; fake-test-app.3dsx -> games/3ds/fake-test-app.3dsx; fake-test-game.nes -> games/nes/fake-test-game.nes | pass | 384.7 |
| 45 | x86 vm | the OS finds the system files Connect put on the card (DS, DSi and 3DS homes enabled) | {"3ds": true, "ds": true, "dsi": true, "hb": false, "twilight": false} | pass | 387.1 |
| 46 | x86 vm | first-start phase on the card's files | install | note | 389.6 |
| 47 | x86 vm | Connect's Wi-Fi becomes a saved network and the password leaves the card | profile eternalos-slot1 exists, setup.json holds no password | pass | 402.1 |
| 48 | x86 vm | language and time zone from setup.json reach the system at the end of first start | blocked: the dev image has no first-start client (eternalos-firstboot is not built into it), so first start never finishes and its last step never runs; Time zone: Etc/UTC (UTC, +0000) / {'schema': 1, 'done': False, 'language_pending': 2, 'card_language | blocked | 404.4 |
| 49 | x86 vm | DS: switch to the DS home, open a game from the folder Connect sorted, play 30 s, back to HOME | blocked: no melonDS in the x86 image; the x86 session is one panel (cage), eternalos-mode needs the two-panel sway session | blocked | 409.3 |
| 50 | x86 vm | DSi: switch to the DSi home, open a game, play 30 s, back to HOME | blocked: no melonDS in the x86 image; the x86 session is one panel (cage), eternalos-mode needs the two-panel sway session | blocked | 409.3 |
| 51 | x86 vm | 3DS: switch to the 3DS HOME Menu, open a game, play 30 s, back to HOME | blocked: HOME Menu cannot start from invented system files (docs/testing-virtual-handheld.md), and the dev image has no first-start client to install them; the x86 session is one panel (cage), eternalos-mode needs the two-panel sway session | blocked | 409.3 |
| 52 | x86 vm | PSP: switch to the PSP home, open a game, play 30 s, back to HOME | blocked: no PPSSPP in the x86 image; the x86 session is one panel (cage), eternalos-mode needs the two-panel sway session | blocked | 409.3 |
| 53 | x86 vm | x86 phase time | 86 s boot to end, 360 s with the disk | note | 409.3 |

<!-- table:end -->
