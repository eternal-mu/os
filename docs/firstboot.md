# First boot

What a user sees the first time the card boots, and every boot after: the start home's **own** first-run (3DS initial setup, the DS
firmware's settings screen, the DSi's initial setup; `docs/native-onboarding.md`), then that home. There is no EternalOS setup screen. EternalOS' own
client shows only the 3DS install progress and the files-missing screen. **The device never asks for system files**: the EternalOS Connect install collects them (any one home's files are required, the others are added later from Connect Manage). Never a black screen and never a crash: whatever is wrong, the client says what and what to do.
Mockups: `mockups/firstboot/` (`node mockups/firstboot/shots.mjs` regenerates `shots/`). Checklist row 2 of `docs/release-rgds.md`.

## Pieces

| Piece | Where | What it does |
|---|---|---|
| Logic | `sysbridge/firstboot.py` | the files check, the phase, the install of the user's files, boot health. No UI |
| Commands | `firstboot.*` in sysbridge (`docs/sysbridge-api.md`) | the one interface the client and the settings app use |
| Onboarding | `modes/common/guestcfg.py`, `FirstBoot.onboard_*` | the homes' own first-runs: mark the start home's work copy, read back and sync the answers (`docs/native-onboarding.md`) |
| Client model | `firstboot/src/model.h` | pure C++: screens, focus, keys, modals. Headless test `firstboot/test/model_test.cpp`. |
| Client | `firstboot/src/app.cpp` | Qt Widgets, one window per panel (or one stacked window), touch, keys and a gamepad (`evdev_pad.h`). Built by `firstboot/build.sh` in the Azahar build environment |
| Session | `stage/overlay/usr/local/bin/eternalos-azahar` | runs the client before Azahar while the phase is not `home` |
| Language hand-off | `azahar/patches/0005-firstboot-language.patch` | Azahar takes a pending language once at start (now: the DS or DSi first-run's, when the card started there) |

## The card

The card has a seventh partition, `games` (exFAT, label `ETERNALOS`, last, shipped at 1 GiB and grown to fill the card on first boot; files copied to it before that start are kept: `docs/image.md`), mounted at
`/storage/eternalos`. A Windows or macOS computer reads it with a card reader. The folder names are a contract with the Connect site. **A plan path is a path on this volume**
(`installer/site/lib/cardpath.mjs`: `system/3ds/sysdata/aes_keys.txt`, `system/ds/bios9.bin`, `system/setup.json`); Connect's `system` root
is the volume's `system/` folder, so it PUTs the same entry as `3ds/sysdata/aes_keys.txt`. On a card reader the volume is the drive named
`ETERNALOS`, and the user's folders go in its `system` folder (there is no `eternalos` folder on it). `tests/unit/test_install_card.py` writes the
installer's real plan through the bridge's file service and reads it back with this module's `scan` and `read_setup`:

```
system/3ds   system/ds   system/dsi      the user's own system files (3DS: sysdata/aes_keys.txt, firmware/*.cia, optional nand/, sdmc/;
                                          DS: bios7.bin bios9.bin firmware.bin; DSi: those three plus nand.bin)
games/3ds    games/ds    games/dsi
saves/  updates/  screenshots/  reports/
```

First boot creates the tree when the volume is mounted (`FirstBoot.prepare`, also on every `firstboot.files`). It never creates
`/storage/eternalos` itself: an unmounted volume would be filled on the system partition. If the volume cannot be mounted (a new card
not grown yet, or unformatted) the missing screen shows **Card storage not ready** (power off, check the card, set the card up again with Connect),
never a crash or an empty list.

## Card setup file (which home starts first)

`system/setup.json` on the ETERNALOS volume (the Connect `system` root, path `setup.json`; on a card reader `ETERNALOS/system/setup.json`):

```json
{"start_home": "ds"}
```

`"time_zone"` (optional, a tz name such as `"Europe/Paris"`) is the zone the native first-runs cannot ask for; read once, when the start home's
answers are synced (`docs/native-onboarding.md`). `start_home` is a home id: `3ds`, `ds`, `dsi`, `hb` (3DS apps), `twilight`, or on a device that offers them `psp` or `other` (a home still without its files waits, like the others). Connect's install flow writes it when the user picks a home; the manual
install steps tell the user to create or edit it. Absent, unreadable, not a JSON object, over 64 KB, a symlink, or naming a home that is off: ignored, and the
default stands, **the first enabled home** (3DS, DS, DSi order). Other keys are ignored.

Read once, at the first boot decision: `eternalos-mode --boot` asks sysbridge (`firstboot.seed_start`) before it reads `session.mode`; sysbridge saves the
value to `session.mode` (the settings apps' System row, one source of truth) and records `start_home_applied` in `firstboot.json`. After that the file is never read
again (the user's own changes in Settings, files arriving later and a re-edit all leave the choice alone); a key naming a home whose files are not there yet waits
until that home is on. `firstboot.reset` lets it apply once more. So the first boot goes straight to that home, with no step asked in setup.

### Language and Wi-Fi from Connect

Connect's install flow may also write the language and the Wi-Fi network, so the handheld does not ask for them:

```json
{"start_home": "ds", "time_zone": "Europe/Paris", "language": 2, "wifi": {"ssid": "HomeNet", "psk": "the password", "hidden": false}}
```

- `language`: a system-language id (`LANGUAGES` in `sysbridge/firstboot.py`; 0 is Japanese), an integer. It must be one the installed HOME's region can show
  (`region_language_ids`); with no HOME installed yet, any id the table knows. Connect offers the region's list once it can see the region from the files
  (the 3DS HOME title in `system/3ds`), else the set every DS-family home shares (`DS_LANGUAGE`: ja en fr de it es).
- `wifi`: `ssid` (1 to 32 bytes), `psk` (8 to 63 characters, or 64 hex digits; absent or empty means an open network) and optional `hidden` (`true` only). The first boot
  makes Wi-Fi slot 1 (the NetworkManager connection `eternalos-slot1`, the same one Settings edits) and connects in the background.
- Applying: `firstboot.seed_start` (and the sysbridge poll, every 10 s, for the Wi-Fi) calls `FirstBoot.apply_card_setup`. The language goes where the wizard's did:
  `user.language` when the DS and DSi can show it, and `language_pending` for the 3DS home (taken once at Azahar's start, patch 0005). Each is applied once
  (`card_language`, `card_wifi` in `firstboot.json`); a later change in Settings is never overwritten. `firstboot.reset` applies them again.
- **The password leaves the drive.** After slot 1 exists the first boot rewrites `setup.json` without `psk` (a temp file beside it, fsync, rename, fsync of the folder) and sets
  `"wifi": {"ssid": ..., "applied": true}`. If that rewrite fails the slot is deleted again and nothing is recorded: the file is exactly as it was, and the home's own
  Internet settings ask. NetworkManager not being up yet is retried (30 tries, 10 s apart), the file untouched until then. Only the error's type is logged, never its text.
- Old cards, a missing field, a wrong type, a language outside the region, a bad network, a symlinked or unreadable file: that field is ignored and the home's own first-run
  asks, as before. Never a crash.
- `FirstBoot.card_status()` says which of the two are in place. The homes' own first-run screens (3DS initial setup, DS settings, DSi initial setup) are the homes' code, so
  the device cannot hide one of them. What changes is the answer: the language is already set in every home, and the Wi-Fi is saved and connecting. The rest of each first-run
  (name, birthday, country) is still the home's own.

### What the first boot shows in each home

The start home's own first-run, in every home: the 3DS initial setup, the DS firmware's settings screen or the DSi's initial setup (`docs/native-onboarding.md`). EternalOS has no setup screen of its own, so nothing else is asked on a first start.

## Phases

`firstboot.py phase` (also `firstboot.status`) decides what a boot shows. `eternalos-azahar` loops: ask, run the client, ask again.

| Phase | When | Client |
|---|---|---|
| `install` | HOME not installed, the 3DS files are there | `eternalos-firstboot install`: Setting Up with progress |
| `missing` | HOME not installed, no home has its files (removed, card swapped, a new card) | `eternalos-firstboot missing`: "System files missing": the card is missing its files, set it up again with EternalOS Connect (eternal.mu/os). Power Off, and one Retry that re-checks once; nothing polls, and there is no add-files flow on the device |
| `home` | HOME Menu is present and the installation has a completion marker | no client; Azahar starts |

The 3DS onboarding is HOME's own initial setup, which starts with Azahar
(`eternalos-azahar` arms it first). Crash-report consent is not asked at first boot (`reports.auto` stays "ask"). A client that crashes three times, or a phase that never moves on (8 loops), falls through to Azahar: a fault in setup is never a
black screen. The launcher opens Azahar without a HOME title if installation is incomplete and no explicit title was requested.
The HOME Menu is found by title (`00040030/<region id>`, HOME ids only), whatever its region.

No home's files are required on their own: setup needs at least one complete home (3DS, DS or DSi, any one; `homes.status`, docs/sysbridge-api.md). Homes without files are off until the files arrive (EternalOS Connect Manage; the settings apps say "Add its files in Connect"). A DS or DSi only card skips the 3DS install (phase `home`); the 3DS install runs once its files arrive. With no complete home the boot shows the missing-files screen.

## What is written, and where

- Language: stored as `language_pending` in `/var/lib/eternalos/firstboot.json`. Azahar asks once (`firstboot.language_take`, patch 0005)
  when Azahar starts and writes it into the 3DS config savegame, so System Settings stays the only source afterwards. The region is pinned to the installed HOME's
  at each Azahar start (see Open: language vs region).
- Time zone: `time.zone` in the settings store, applied through the usual hook.
- Wi-Fi: the same `wifi.*` commands as Settings, slot 1.
- System files: `3ds/sysdata`, `3ds/nand`, `3ds/sdmc` are copied into `/home/kiosk/.local/share/azahar-emu` (merging, regular files
  only, no symlinks), every package in `3ds/firmware` is decrypted (`tools/decrypt_cia.py`, needs `python3-cryptography`) and installed
  (`tools/install_cias.py`), then everything written is handed to the kiosk user. The user's source files are never changed or deleted.
  After the writes have reached storage, first boot creates `.firstboot-installed` in the Azahar directory. Without the
  marker, an existing HOME Menu file is treated as an incomplete install. If the source files are available, the next
  boot reruns the install and clears leftover `.firstboot-tmp-*` directories directly inside the Azahar directory.
  The installer leaves similarly named files, symlinks and directories elsewhere in place. If the required files are
  missing, it leaves the destination untouched.
- Nothing of the user's files, and no hash or name of one, is in the repo. The checks look at layout, size and package headers.

## First-run dialogs (HOME and Azahar)

Checked in the VM (`tests/firstboot.sh dialogs`: the user's `sysdata` and packages only, then A on whatever is showing). What HOME and Azahar
show the first time, and how each is answered:

| Dialog | Seen | Answered by |
|---|---|---|
| Azahar fatal error from the LLE system modules (`act` and four more) | only if those packages are installed | **avoided**: `tools/install_cias.py` skips the five LLE sysmodules (HLE services work), so it never appears |
| System Setup wizard (name, birthday, Internet, parental controls) | not shown: Azahar writes a default config savegame | nothing to answer; the language comes from the home's own first-run |
| HOME: "The Theme Shop has opened!" notice (button Next) | yes, first HOME start | **not pre-answered yet**: needs one tap on Next |
| HOME: Theme Shop explainer (close button X, top right of the lower screen) | yes, right after the notice; A does not close it | **not pre-answered yet**: one tap on X |
| HOME: "new software" notice and the gift-wrapped new-title icon | known from `NOTES.md` (shown once per newly installed title) | not seen in this pass (no new title was added) |

The user's own `nand/` and `sdmc/` folders (extra system archives, DSP firmware) do **not** carry these answers: HOME writes them into its own
savedata (`sysdata/<launcher>`, the HOME extdata on the NAND and the SD) as it is used. The shipped image for the maintainer's own card has them baked
in (`NOTES.md`). For everyone else the two Theme Shop dialogs appear once and are dismissed by touch; they are then stored in the user's data.
Pre-answering them needs a scripted pass after the install (start HOME, detect the dialog by its colours, tap Next and X, wait for HOME to
write, quit); not built. It must not press A blindly: on the HOME screen A opens the focused title.

## Boot health (OTA `mark_good`)

sysbridge starts a boot-health thread when OTA is configured. It calls `ota.mark_good` once, after the first frame that proves the
boot worked: HOME's first frame (`firstframe` writes `/run/eternalos/home-frame` when the top panel shows HOME and the phase is `home`; a frame in the HOME band is the setup screen's and does not end the probe, because HOME comes later in the same boot) or
the setup client's first paint (`/run/eternalos/firstboot-frame`). A boot that reaches neither within `--health-timeout` (240 s) leaves the
slot unmarked; the bootloader's retry counter then falls back to the previous slot (proved against the file-backed bootloader in
`tests/unit/test_firstboot.py`, class `Rollback`).

## Tests

| What | Command |
|---|---|
| files check, phase, state, install, zone, storage, boot health, rollback, socket commands, the card `start_home` key | `python3 -m unittest discover -s tests/unit -p test_firstboot.py` |
| screen model and the gamepad map | `firstboot/build.sh --test` |
| sway placement of the two windows | `python3 tools/test_screens_conf.py` |
| VM: install on the device, missing and no-storage screens | `R=<private VM dir> tests/firstboot.sh [walk\|install\|bare\|missing\|nostorage\|all]` (the image needs `tools/imgsync.sh --firstboot BIN`, else the wizard never shows and no marker appears; `LOADX=4` stretches every wait on a loaded host) |
| `sysbridge/hw.py` host guard (time, zone, power, mixer refused off a EternalOS image) | `python3 -m unittest discover -s tests/unit -p test_hostguard.py` |
| `firstframe` (the HOME-frame marker) with a stub `grim` | `python3 tests/unit/test_firstframe.py` |

`tests/firstboot.sh` edits the image between boots, so give it a private copy (`cp --sparse=always`) prepared with
`tools/imgsync.sh --pkgs --firstboot BIN`. The VM has no splash overlay or card volume: a stub unit stands in for `splash-done`,
and `need_mount` is off in the VM's `/etc/eternalos/firstboot.json` except in the `nostorage` scenario.

## Open

- The VM check of a failed boot rolling back is not scripted: the rollback rule is proved against the file-backed bootloader in the unit tests only.

- The system files folder follows the card layout above; Connect writes to the same folders.
- The image needs `python3-cryptography` and `/opt/eternalos/tools` (added to `image/packages.txt`, `image/build-system.sh`, `tools/imgsync.sh`).

## The client is always in the image

`image/build-system.sh` stops with one line when `eternalos-firstboot` is not given (`FIRSTBOOT_BIN`, default `/work/firstboot/eternalos-firstboot`); `ALLOW_NO_FIRSTBOOT=1` is the dev flag.
`tools/rc-build.sh` has a `firstboot` step (CI: the azahar part) and passes the file on, and `devices/rgds/card/preflight.sh` fails a card whose system image lacks it. Without the client
`eternalos-azahar` skips the phase gate and starts Azahar straight away, on a card with no HOME Menu, which crashes (fulltest.14).
