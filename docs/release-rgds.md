# RG DS launch checklist (beta)

Decided 2026-12-15: EternalOS launches on the RG DS before the Retroid Pocket Duo, as a **beta**, shipped as a
**card-only SD image** (flash, insert, boot; nothing on the device's internal storage changes; pull the card to get the
stock system back). **3DS, DS and DSi modes are all in the launch**, and DS and DSi each get their own settings applet.

Status: `todo` / `doing (<branch>)` / `done (<sha>)`.

## Must have


**Release home:** at release `eternal-mu/os` goes public and holds everything: the sources (GPL bundles from `tools/source-release.py`), the card images and the signed update releases (stable + beta channels). `eternal-mu/docs` stays the test repo until then. Before it goes public: a history audit (no private files, keys, Nintendo material or game names in any commit).

| # | Item | Status |
|---|---|---|
| 1 | Standalone SD image: our own boot partition (U-Boot, kernel, DTB built from public source), no ROCKNIX files copied at build or run time; Mali driver redistribution terms confirmed | done (3d9f4b3, branch eternalos-rgds-card-build); 2026-12-16 card from main (`eternalos-rgds-boot-try-2`) boots on the device to systemd, sysbridge, usbnet/rescue listeners (3 tries, failsafe returns to ROCKNIX); **boot try 3 from Linux (`rgds-boot-try-linux`, 2026-12-16): HOME seen on both screens, ssh reachable over the bench path** (HOME fade done 29 s after kernel start; `devices/rgds.md` STATUS) |
| 2 | First boot = the start home's own first-run (card `system/setup.json` `start_home`, optional `time_zone`): 3DS initial setup, DS firmware settings screen or DSi initial setup, only in the start home; EternalOS reads the answers back and syncs language, nickname, birthday, time zone/clock and Wi-Fi (`docs/native-onboarding.md`); no EternalOS setup screen, only the install progress and a clear files-missing screen, never a crash or black screen | done (native onboarding b077f7d: each home starts in its own first-run; start home + time zone from the card setup file; device never asks for system files 7284543) |
| 3 | Device check on the RG DS (e2e 2026-12-17, evidence per row in `devices/rgds.md` STATUS 12-17): physical buttons, finger touch, power/volume keys, per-screen brightness, audio, **mic + motion** (is there a body mic, blow/speak in a DS game; tilt in a 3DS gyro game, axis signs: `docs/input.md` "Checks on the device"), Wi-Fi, battery level, charging, sleep incl. lid close (deep-sleep fallback if suspend fails) | doing (eternalos-rgds-image-overnight: own image beside ROCKNIX reached HOME once, Vulkan on libmali; black-window fade, shader-cache dialog, relaunch loop, in-guest watchdog built and preflight-green in the VM, 2026-12-16 boot try 3 (Linux, `rgds-boot-try-linux`): lease/ssh root cause fixed (listeners on every link-local address), HOME on both screens (3DS Home, Download Play preview after a stray touch), quick overlay opens and closes (`overlay.toggle`, rows shown), touch selects HOME icons (synthetic pointer), a deep suspend/resume with an RTC alarm (`rtcwake -m mem -s 30`) came back in 36 s with Azahar, sysbridge, sway and the USB link intact; **not done:** DS/DSi homes (`home_off`: no BIOS/firmware on the card, Kyle's files stay off), EternalOS settings app not reached (HOME page navigation by synthetic touch did not scroll), lid close, mic/motion, buttons, Wi-Fi, no watchdog hang test (`devices/rgds.md` STATUS); the intermittent Azahar crash is narrowed to a libmali/WSI experiment); **device check 2 (2026-12-16, real uinput input, `devices/rgds.md` STATUS):** touch, HOME hold, HOME+R, volume keys and the power short press (sleep) proven; missing RG DS `device.json`, disabled buttons.service, backlight pair, screenshot display and logind power-key poweroff fixed on `eternalos-rgds-device-check-2` (card rebuild needed); **`eternalos-rgds-input-ota-fixes` (host tests green, card rebuild + a real press needed):** pad mapping generated at mode start for Azahar, melonDS and RetroArch from the profile `pad` block (`modes/common/padmap.py`; SDL GUID/button/joystick order computed, face-button positions and indices **unconfirmed on hardware**), per-panel touch by I2C-path udev rules (top controller ignored for 3DS homes), sysbridge idle poll fixed; **open:** confirm pad and touch on the device, lid, Wi-Fi join, mic, watchdog hang test; **e2e 12-17:** pad, HOME hold, volume, power short, 3DS/DS/DSi/TWiLight homes and mode switches, homebrew 3DS and DS titles, classic on two cores with save state, time zone, Connect over USB all PASS on the rebuilt card; **still open:** touch per panel, Wi-Fi join, lid/hall sleep, jack detect, Settings pages by touch, theme install, Connect over Wi-Fi |
| 5 | 3DS: settings applet, overlay, HOME suspend/resume/close cycle, bug reports from the applet (landed 8917b12, docs/bug-reports.md; device run left), all landed and checked on the device | doing; device check 2: settings applet opens from HOME by real touch and every page was visited (Updates showed `ota_unavailable`: card now ships `ota.json` (beta channel, test-host manifest, no A/B slots so check only, `ota.bootctl` type `none`) and the devpack preflight checks it; needs the card rebuild), overlay opens by HOME hold with Save state dialog, HOME+R screenshot fires; overlay save-state list mojibake fixed in source (needs Azahar rebuild); bug-report screenshot (`report.grim_grab`) now runs grim as the kiosk user in its Wayland session (stdout JPEG; host-tested with fakes, device run left); stray `._*` files no longer copied into our nand/sdmc copy |
| 6 | DS and DSi modes: melonDS build, mode switch, system hooks, and a settings applet for each, checked on the device | doing (a91f51a0 modes; applets designed: `docs/ds-dsi-applets.md`; D3 spike: unsigned DSi title lists but launch is refused, so DSi applet = direct boot, no Menu icon; mockups `ds-settings`, `dsi-settings`; applets built: `settings-app/nds/`, host-tested against a real sysbridge and run in melonDS (FreeBIOS) round-tripping every key; device run left) |
| 7 | Updates end to end: stable + beta channels on GitHub releases (test repo `eternal-mu/docs`; production host decided later), a signed update installed on the RG DS, a failed update rolls back by itself, saves never touched; release key has an offline backup | doing (`eternalos-rgds-ab-slots`: the card has A/B slots, `boot.scr` counts tries and falls back, `UBootEnv` flips and confirms `eternalos/env.txt`, `ota.json` ships on the card; host tests incl. install + forced rollback against the real script, card preflight runs the built `boot.scr`; **left: the three device checks in `devices/rgds.md` "A/B update"**, the signed release + key backup); **VM, 12-16:** `tests/ota-github-vm.sh` (new) published a TEST pre-release to `eternal-mu/docs` (`ota-make-release github --tag eternalos-ota-test-<n> --prerelease`, deleted afterwards) and in the VM the engine refused a damaged blob and a beta manifest on the stable channel, reached GitHub over HTTPS; the HTTP 404 in the guest did not come back: **VM, 12-17:** `tests/ota-rc-vm.sh` (read-only, nothing published) took rc3 to rc4 against the real published release on the beta channel: check, download, verify, stage into slot b, switch, simulated reboot, mark-good, saves and settings untouched, so the full loop on GitHub works in a VM; rollback is not in that run; `update-saves-vm.sh`/`ota-release.sh` not re-run this session; **Linux host, 12-17 (`eternalos-ota-device-e2e`):** the same GitHub loop run with the engine directly on the Linux host (python3 3.12, fake boot control, own `eternalos-ota-test-<n>` pre-release on `eternal-mu/docs`, deleted after): beta `check` saw the release with its notes, `apply` downloaded 9.4 MB over HTTPS and redirects, verified and staged slot b (`reboot_required`, slot b), so the engine and the host-side GitHub path are fine and the guest 404 is specific to the VM guest (not reproduced, Mac VM skipped: 29 GB free, under the 50 GB bar); host unit tests 1818 OK, sysbridge tests OK; **the three A/B device cases did NOT run: they need the standalone card (7 partitions, `boot_a/b`, U-Boot 2026.01 `boot.scr`) which has never been built onto a card or booted, and the only card in the RG DS is the ROCKNIX one with the user's ROMs (never reflashed); needs a spare microSD** |
| 8 | GPL source release per version (kernel, U-Boot, Azahar + our patches, melonDS + patches, ewdb) published where users can get it | tooling done and `--strict` passes (12-16 rehearsal of 0.1.0-rc0: Debian sources pinned to snapshot `image/debian-snapshot`, 312 source packages, `kernel.config.card` included; `tools/source-release.py`, docs/source-release.md); publish into the public `eternal-mu/os` repo at release |
| 9 | Connect site and /os page with the RG DS card install guide, reviewed by Kyle, then deployed | doing (32a7944d) |
| 10 | Rename finished: no ds-os / eternalos in anything users see | done (rename e34706e; tools/check_user_strings.py 0 hits on main) |
| 16 | Release by tag: GitHub Actions builds the card image, signs the update manifest after one approval, publishes release + source bundle + channel (`docs/ci.md`, `ci/github/`); staged in `eternal-mu/docs`, moved to `eternal-mu/os` at release | doing (eternalos-release-ci: pipeline proven with test tags on docs; the full arm64 build on a runner is done: `v0.0.0-fulltest.8` and `.9` ran green on 12-17 (card, OTA pieces, strict split source bundle, signed manifest); the move to eternalos, a real approval run and the first tag still to do) |

## Should have

| # | Item | Status |
|---|---|---|
| 11 | Recovery doc: pull the card to return to the stock system; nothing internal is written | done (docs/user/recovery.md; not yet on the Connect site) |
| 12 | Known issues + FAQ page | done (docs/user/faq.md, known-issues.md; not yet on the Connect site) |
| 13 | Save backup before every update; save export through Connect | done (save backup before updates + Saves page + Connect save export landed 12-16) |
| 14 | Public-release check of the repository: no private files, keys, Nintendo material or game names in any commit | done (no Nintendo files, keys or large blobs; LICENSE GPL-3.0-or-later) |
| 15 | Older consoles (classic games), optional beta: RetroArch + cores run natively, forwarder tiles per console, Classic consoles settings, RetroAchievements and Hardcore | **run on the RG DS 12-16** (`docs/classic-consoles.md`, "Beta status"): NES, SNES, Game Boy, Game Boy Color, GBA, Genesis, PC Engine and PSP launch a test game through the forwarder path, the picture shows on the top screen, Fit 480x432 (integer) / 533x480 / Fill whole panel verified, HOME returns; **N64 crashes (mupen64plus Rice is desktop GL, the Mali stack is GLES) and is hidden in the beta** (`consoles.HIDDEN`); PlayStation and Saturn (need the user's BIOS) and Dreamcast (no free disc) not run. Fixed: the VM black top screen was a dummy GB mGBA rejects (fixture), a retro launch held the Fold logo 21-37 s or fell back to the 3DS (ready is now "window mapped", about 6 s). Open: physical button mapping, a save round trip, speed, one Azahar crash after HOME, PSP bottom text clipped, licence questions |
| 17 | Security review, one of the last steps before release: Connect over USB and Wi-Fi (bridge auth, login lockout, what a page on the LAN can reach), device ssh/dropbear and rescue keys, sysbridge command surface, OTA signing and verification (rollback, downgrade, wrong channel), the release CI (workflow permissions, secrets, the approval gate, deploy key), crash and problem report upload, homebrew launcher updater, art and RA tokens. Findings fixed or accepted | done (12-16 `docs/security-review.md`, a027cf3: SR-05 melonDS mailbox gate, SR-08 CSP, site SR-11/SR-16; SR-06 open: needs a native confirm screen) |

## Later

Retroid Pocket Duo support (OpenABL swap, boot piece), the WebUSB installer for the Duo, AYN Thor, Anbernic DDS.


Dropped: game speed survey (was row 4; "we don't need a speed survey").

## Release candidates (`tools/rc-build.sh`)
An rc is two commands, the same for every rc (`0.1.0-rc0`, `-rc1`, ...); test: `tests/rc-build.sh` (fake `gh`, fake stage, no arm64 needed).
1. **`tools/rc-build.sh build <rc>`** on an arm64 host (the Mac; x86 Linux cannot build the arm64 Azahar, melonDS or system image). Wipes a private work dir (`~/eternalos/work/rc/<rc>`),
   builds Azahar and melonDS from clean pinned trees (`azahar/PIN`, `melonds/PIN`, own docker volumes), the 3DS/DS applets, forwarder, ewdbd, TWiLight pack, the system image in
   its own builder VM (own ssh port), then the card (`devices/rgds/card/build.sh`, preflight must pass), and stages `rgds-card-<rc>.img.xz` + `.sha256`, `system-arm64.img`,
   `boot-rgds.img` (the card's `boot_a`, the OTA boot piece) and the applet manifest in `/Users/Shared/eternalos-rc/<rc>`; then deletes all its scratch. `--steps "system card stage"` resumes part-way.
2. **`tools/rc-build.sh publish <rc> --from HOST:DIR`** (or `--stage DIR`) on Linux: checks (sha256, xz, no PEM key in the card, `tools/release check`, `tools/release build/verify` with the test key),
   - Fast path from Linux: `--from <user>@<mac-lan-address>:/Users/Shared/eternalos-rc/<rc>` (the Mac on the LAN). Over a slow link (`mac:...`) 1.3 GB crawled at about 1.4 MB/s.
   signs the beta manifest with the **test key**, creates prerelease `eternalos-rgds-<rc>` on `eternal-mu/docs` holding the card, its sha256, the OTA blobs and the manifest (absolute asset URLs),
   downloads everything back and verifies it with the device's own manifest parser. `--dry-run` prints the `gh` plan. The `ch-beta` channel release is **not** touched.
The build number is 100 + the rc number (`RC_BUILD_BASE`). The production key and the move to `eternal-mu/os` are separate (checklist rows 7, 8).

### The RG DS device layer in the card (rc4 on)
The card's `devpack.sqfs` carries the full RG DS layer, from the same source as the bench build: `devices/rgds/layer/install.sh` + `devices/rgds/layer/etc/` (`devices/rgds/card/layer.sh` adds the card's own modules, firmware, libmali, WSI layer, licences, storage service and A/B `ota.json`; `assemble.sh` calls it). Never edit one build's copy: add a file to the layer, and `tests/unit/test_rgds_card_layer.py` fails if the card lacks a release piece, if a bench-only piece (USB gadget + ssh, rescue, ROCKNIX state, bench flags/failsafe, watchdog drop-in, core hook) is in the card, or if the bench build stops installing the same files. `devices/rgds/card/preflight.sh` checks the same pieces on the finished image.
The Vulkan WSI layer is built by `devices/rgds/card/wsi.sh` from upstream ARM `vulkan-wsi-layer` (MIT, pinned in `pins.txt` with Khronos Vulkan-Headers); the ROCKNIX-derived copy exists only in the bench build (`devices/rgds/boot/build.sh`) and never ships. Its licence text goes into `/etc/eternalos/licences`, SOURCES.txt and the source release list it (`wsi-layer`). Not yet run on the device: see `devices/rgds.md` STATUS.

## Launch day: repo settings

Public repo `eternal-mu/os`.

- **Description:** EternalOS: a Linux-based OS for handhelds that runs the DS family's homes, with classic consoles. Source and card images for the RG DS.
- **Topics:** `eternalos`, `rg-ds`, `handheld`, `embedded-linux`, `retro-gaming`, `gpl`, `ota-updates`, `3ds`, `ds`, `dsi`
- **Settings:** turn on private vulnerability reporting (Security, Advisories); issues on; the issue forms are in `.github/ISSUE_TEMPLATE/` and `SECURITY.md` and `CONTRIBUTING.md` are at the root.
- **If a release goes wrong:** `docs/hotfix-runbook.md`.

## Device check, fulltest.25 on the RG DS (2026-12-18, `eternalos-rgds-ft25-check`)

Evidence and the ranked open list: `devices/rgds.md` STATUS 12-18. One-shot file mode, no network, no hands.

| Row | Result |
|---|---|
| Name (EternalOS everywhere, `eternalos.local`, `ETERNALOS` label) | pass (static and the screens read) |
| SR-06 on real buttons | partial: prompt, expiry and no-confirm from a virtual pad pass; the physical L + R hold and B need a person |
| Update check through the new address | pass (calm failure with no network on 3DS, DSi, DS; `os-staging` beta check answers `available: false`); install not tried |
| Partitions | not checkable in file mode (image table verified) |
| Classic launch | GBA, SNES, NES, Genesis pass; PSP `.pbp` via RetroArch ends after ~36 s; **Dreamcast hidden** (the only free disc never starts) |
| Switch System 3DS -> DSi -> DS -> 3DS, PSP <-> DSi | pass; HOME/overlay hold, volume keys and sleep/wake need a person |
| PSP certification | **pass with caveats**, `psp-home` stays (XMB 60 fps, a title 30 fps for 5 min, max 69.4 C, no 70 C trip; touch zones, overlay rows and `.iso` not run) |
| 3DS HOME at full speed | pass (GPU 700-800 MHz, not black, saves owned by uid 1000) |
| Boot to HOME / mode switch | about 46 s from the reboot command (HOME frame at kernel uptime 34 s) / 8-13 s |
| 3DS trip 70 vs 75 C | `docs/performance.md` 9b: recommend 75 C |
| Unreproduced reboot after closing the 3DS Settings applet | open, blocker candidate until one watched Close from the real tile is clean |
