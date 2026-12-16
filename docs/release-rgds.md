# RG DS launch checklist (beta)

Decided by Kyle 2026-12-15: EternalOS launches on the RG DS before the Retroid Pocket Duo, as a **beta**, shipped as a
**card-only SD image** (flash, insert, boot; nothing on the device's internal storage changes; pull the card to get the
stock system back). **3DS, DS and DSi modes are all in the launch**, and DS and DSi each get their own settings applet.

Status: `todo` / `doing (<agent or branch>)` / `done (<sha>)`.

## Must have


**Release home (Kyle 12-16):** at release `eternal-mu/os` goes public and holds everything: the sources (GPL bundles from `tools/source-release.py`), the card images and the signed update releases (stable + beta channels). `eternal-mu/docs` stays the test repo until then. Before it goes public: a history audit (no private files, keys, Nintendo material or game names in any commit).

| # | Item | Status |
|---|---|---|
| 1 | Standalone SD image: our own boot partition (U-Boot, kernel, DTB built from public source), no ROCKNIX files copied at build or run time; Mali driver redistribution terms confirmed | done (3d9f4b3, branch eternalos-rgds-card-build); 2026-12-16 card from main (`eternalos-rgds-boot-try-2`) boots on the device to systemd, sysbridge, usbnet/rescue listeners (3 tries, failsafe returns to ROCKNIX); **boot try 3 from Linux (`rgds-boot-try-linux`, 2026-12-16): HOME seen on both screens, ssh reachable over the bench path** (HOME fade done 29 s after kernel start; `devices/rgds.md` STATUS) |
| 2 | First boot = the start home's own first-run (card `system/setup.json` `start_home`, optional `time_zone`): 3DS initial setup, DS firmware settings screen or DSi initial setup, only in the start home; EternalOS reads the answers back and syncs language, nickname, birthday, time zone/clock and Wi-Fi (`docs/native-onboarding.md`); no EternalOS setup screen, only the install progress and a clear files-missing screen, never a crash or black screen | done (native onboarding b077f7d: each home starts in its own first-run; start home + time zone from the card setup file; device never asks for system files 7284543) |
| 3 | Device check on the RG DS: physical buttons, finger touch, power/volume keys, per-screen brightness, audio, **mic + motion** (is there a body mic, blow/speak in a DS game; tilt in a 3DS gyro game, axis signs: `docs/input.md` "Checks on the device"), Wi-Fi, battery level, charging, sleep incl. lid close (deep-sleep fallback if suspend fails) | doing (eternalos-rgds-image-overnight: own image beside ROCKNIX reached HOME once, Vulkan on libmali; black-window fade, shader-cache dialog, relaunch loop, in-guest watchdog built and preflight-green in the VM, 2026-12-16 boot try 3 (Linux, `rgds-boot-try-linux`): lease/ssh root cause fixed (listeners on every link-local address), HOME on both screens (3DS Home, Download Play preview after a stray touch), quick overlay opens and closes (`overlay.toggle`, rows shown), touch selects HOME icons (synthetic pointer), a deep suspend/resume with an RTC alarm (`rtcwake -m mem -s 30`) came back in 36 s with Azahar, sysbridge, sway and the USB link intact; **not done:** DS/DSi homes (`home_off`: no BIOS/firmware on the card, Kyle's files stay off), EternalOS settings app not reached (HOME page navigation by synthetic touch did not scroll), lid close, mic/motion, buttons, Wi-Fi, no watchdog hang test (`devices/rgds.md` STATUS); the intermittent Azahar crash is narrowed to a libmali/WSI experiment); **device check 2 (2026-12-16, real uinput input, `devices/rgds.md` STATUS):** touch, HOME hold, HOME+R, volume keys and the power short press (sleep) proven; missing RG DS `device.json`, disabled buttons.service, backlight pair, screenshot display and logind power-key poweroff fixed on `eternalos-rgds-device-check-2` (card rebuild needed); **`eternalos-rgds-input-ota-fixes` (host tests green, card rebuild + a real press needed):** pad mapping generated at mode start for Azahar, melonDS and RetroArch from the profile `pad` block (`modes/common/padmap.py`; SDL GUID/button/joystick order computed, face-button positions and indices **unconfirmed on hardware**), per-panel touch by I2C-path udev rules (top controller ignored for 3DS homes), sysbridge idle poll fixed; **open:** confirm pad and touch on the device, lid, Wi-Fi join, mic, watchdog hang test |
| 5 | 3DS: settings applet, overlay, HOME suspend/resume/close cycle, bug reports from the applet (landed 8917b12, docs/bug-reports.md; device run left), all landed and checked on the device | doing; device check 2: settings applet opens from HOME by real touch and every page was visited (Updates showed `ota_unavailable`: card now ships `ota.json` (beta channel, test-host manifest, no A/B slots so check only, `ota.bootctl` type `none`) and the devpack preflight checks it; needs the card rebuild), overlay opens by HOME hold with Save state dialog, HOME+R screenshot fires; overlay save-state list mojibake fixed in source (needs Azahar rebuild); bug-report screenshot (`report.grim_grab`) now runs grim as the kiosk user in its Wayland session (stdout JPEG; host-tested with fakes, device run left); stray `._*` files no longer copied into our nand/sdmc copy |
| 6 | DS and DSi modes: melonDS build, mode switch, system hooks, and a settings applet for each, checked on the device | doing (a91f51a0 modes; applets designed: `docs/ds-dsi-applets.md`; D3 spike: unsigned DSi title lists but launch is refused, so DSi applet = direct boot, no Menu icon; mockups `ds-settings`, `dsi-settings`; applets built: `settings-app/nds/`, host-tested against a real sysbridge and run in melonDS (FreeBIOS) round-tripping every key; device run left) |
| 7 | Updates end to end: stable + beta channels on GitHub releases (test repo `eternal-mu/docs`; production host decided later), a signed update installed on the RG DS, a failed update rolls back by itself, saves never touched; release key has an offline backup | doing (`eternalos-rgds-ab-slots`: the card has A/B slots, `boot.scr` counts tries and falls back, `UBootEnv` flips and confirms `eternalos/env.txt`, `ota.json` ships on the card; host tests incl. install + forced rollback against the real script, card preflight runs the built `boot.scr`; **left: the three device checks in `devices/rgds.md` "A/B update"**, the signed release + key backup) |
| 8 | GPL source release per version (kernel, U-Boot, Azahar + our patches, melonDS + patches, ewdb) published where users can get it | tooling done and `--strict` passes (12-16 rehearsal of 0.1.0-rc0: Debian sources pinned to snapshot `image/debian-snapshot`, 312 source packages, `kernel.config.card` included; `tools/source-release.py`, docs/source-release.md); publish into the public `eternal-mu/os` repo at release (Kyle 12-16) |
| 9 | Connect site and /eternalos page with the RG DS card install guide, reviewed by Kyle, then deployed | doing (32a7944d) |
| 10 | Rename finished: no ds-os / eternalos in anything users see | done (rename e34706e; tools/check_user_strings.py 0 hits on main) |

## Should have

| # | Item | Status |
|---|---|---|
| 11 | Recovery doc: pull the card to return to the stock system; nothing internal is written | done (docs/user/recovery.md; not yet on the Connect site) |
| 12 | Known issues + FAQ page | done (docs/user/faq.md, known-issues.md; not yet on the Connect site) |
| 13 | Save backup before every update; save export through Connect | done (save backup before updates + Saves page + Connect save export landed 12-16) |
| 14 | Repo history audit before `eternal-mu/os` goes public: no private files, keys, Nintendo material or game names in any commit; rewrite or squash if needed (Kyle 12-16: before release, not now) | todo |
| 15 | Older consoles (classic games), optional beta: RetroArch + cores run natively, forwarder tiles per console, Classic consoles settings, RetroAchievements and Hardcore | all ten systems build for aarch64 from our pinned cores (`tools/sync-core-pins.py`, drift test), host tests green; **not run in a VM or on a device** (VM check: see `docs/classic-consoles.md`); N64 is stock Mupen64Plus (rice video, no save states yet); our accuracy patches not applied |
| 16 | Security review, one of the last steps before release (Kyle 2026-12-16): Connect over USB and Wi-Fi (bridge auth, login lockout, what a page on the LAN can reach), device ssh/dropbear and rescue keys, sysbridge command surface, OTA signing and verification (rollback, downgrade, wrong channel), the release CI (workflow permissions, secrets, the approval gate, deploy key), crash and problem report upload, homebrew launcher updater, art and RA tokens. Findings fixed or accepted by Kyle | todo |

## Later

Retroid Pocket Duo support (OpenABL swap, boot piece), the WebUSB installer for the Duo, AYN Thor, Anbernic DDS.


Dropped: game speed survey (was row 4; Kyle 12-16: "we don't need a speed survey").

## Release candidates (`tools/rc-build.sh`)
An rc is two commands, the same for every rc (`0.1.0-rc0`, `-rc1`, ...); test: `tests/rc-build.sh` (fake `gh`, fake stage, no arm64 needed).
1. **`tools/rc-build.sh build <rc>`** on an arm64 host (the Mac; x86 Linux cannot build the arm64 Azahar, melonDS or system image). Wipes a private work dir (`~/eternalos/rc/<rc>`),
   builds Azahar and melonDS from clean pinned trees (`azahar/PIN`, `melonds/PIN`, own docker volumes), the 3DS/DS applets, forwarder, ewdbd, TWiLight pack, the system image in
   its own builder VM (own ssh port), then the card (`devices/rgds/card/build.sh`, preflight must pass), and stages `rgds-card-<rc>.img.xz` + `.sha256`, `system-arm64.img`,
   `boot-rgds.img` (the card's `boot_a`, the OTA boot piece) and the applet manifest in `/Users/Shared/eternalos-rc/<rc>`; then deletes all its scratch. `--steps "system card stage"` resumes part-way.
2. **`tools/rc-build.sh publish <rc> --from HOST:DIR`** (or `--stage DIR`) on Linux: checks (sha256, xz, no PEM key in the card, `tools/release check`, `tools/release build/verify` with the test key),
   signs the beta manifest with the **test key**, creates prerelease `eternalos-rgds-<rc>` on `eternal-mu/docs` holding the card, its sha256, the OTA blobs and the manifest (absolute asset URLs),
   downloads everything back and verifies it with the device's own manifest parser. `--dry-run` prints the `gh` plan. The `ch-beta` channel release is **not** touched.
The build number is 100 + the rc number (`RC_BUILD_BASE`). The production key and the move to `eternal-mu/os` are separate (checklist rows 7, 8).
