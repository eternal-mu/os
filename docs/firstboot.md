# First boot

What a user sees the first time the card boots, and every boot after: a setup wizard (language, Wi-Fi, time zone, system
files), then HOME. Never a black screen and never a crash: whatever is wrong, the client says what and what to do.
Mockups: `mockups/firstboot/` (`node mockups/firstboot/shots.mjs` regenerates `shots/`). Checklist row 2 of `docs/release-rgds.md`.

## Pieces

| Piece | Where | What it does |
|---|---|---|
| Logic | `sysbridge/firstboot.py` | the files check, the phase, the wizard's settings writes, the install of the user's files, boot health. No UI |
| Commands | `firstboot.*` in sysbridge (`docs/sysbridge-api.md`) | the one interface the client and the settings app use |
| Wizard model | `firstboot/src/model.h` | pure C++: screens, focus, keys, modals. Headless test `firstboot/test/model_test.cpp` |
| Client | `firstboot/src/app.cpp` | Qt Widgets, one window per panel (or one stacked window), touch, keys and a gamepad (`evdev_pad.h`). Built by `firstboot/build.sh` in the Azahar build environment |
| Session | `stage/overlay/usr/local/bin/eternalos-azahar` | runs the client before Azahar while the phase is not `home` |
| Language hand-off | `azahar/patches/0005-firstboot-language.patch` | Azahar takes the wizard's language once at game start |

## The card

The card has a seventh partition, `games` (exFAT, label `ETERNALOS`, last, grown to fill the card on first boot), mounted at
`/storage/eternalos`. A Windows or macOS computer reads it with a card reader. The folder names are a contract with the Connect site:

```
system/3ds   system/ds   system/dsi      the user's own system files (3DS: sysdata/aes_keys.txt, firmware/*.cia, optional nand/, sdmc/;
                                          DS: bios7.bin bios9.bin firmware.bin; DSi: those three plus nand.bin)
games/3ds    games/ds    games/dsi
saves/  updates/  screenshots/  reports/
```

First boot creates the tree when the volume is mounted (`FirstBoot.prepare`, also on every `firstboot.files`). It never creates
`/storage/eternalos` itself: an unmounted volume would be filled on the system partition. If the volume cannot be mounted (a new card
not grown yet, or unformatted) the files step and the missing screen show **Card storage not ready** (power off, check the card),
never a crash or an empty list.

## Phases

`firstboot.py phase` (also `firstboot.status`) decides what a boot shows. `eternalos-azahar` loops: ask, run the client, ask again.

| Phase | When | Client |
|---|---|---|
| `wizard` | the wizard has not been completed | `eternalos-firstboot wizard`: Welcome, Language, Wi-Fi, Time zone, System files, then Done (or Setting Up) |
| `install` | done, HOME not installed, the files are there | `eternalos-firstboot install`: Setting Up with progress |
| `missing` | done, HOME not installed, no files (removed, card swapped) | `eternalos-firstboot missing`: the missing-files screen; it starts the install by itself once the files are back |
| `home` | HOME Menu is installed | no client; Azahar starts |

A client that crashes three times, or a phase that never moves on (8 loops), falls through to Azahar: a fault in setup is never a
black screen. The HOME Menu is found by title (`00040030/<region id>`, HOME ids only), whatever its region.

DS and DSi files are only checked and shown (optional). The mode switch reads `system/ds` and `system/dsi` directly.

## What is written, and where

- Language: stored as `language_pending` in `/var/lib/eternalos/firstboot.json`. Azahar asks once (`firstboot.language_take`, patch 0005)
  when a game starts and writes it into the 3DS config savegame, so System Settings stays the only source afterwards. Region stays on auto
  (it must match the user's HOME titles).
- Time zone: `time.zone` in the settings store, applied through the usual hook. The wizard's auto-detect is **one HTTP request** to
  `ipapi.co` (fallback `worldtimeapi.org`) that shows the user's IP to that service; it only runs after the user has joined Wi-Fi.
- Wi-Fi: the same `wifi.*` commands as Settings, slot 1.
- System files: `3ds/sysdata`, `3ds/nand`, `3ds/sdmc` are copied into `/home/kiosk/.local/share/azahar-emu` (merging, regular files
  only, no symlinks), every package in `3ds/firmware` is decrypted (`tools/decrypt_cia.py`, needs `python3-cryptography`) and installed
  (`tools/install_cias.py`), then everything written is handed to the kiosk user. The user's source files are never changed or deleted.
  The install refuses and touches nothing unless the required 3DS files are all present.
- Nothing of the user's files, and no hash or name of one, is in the repo. The checks look at layout, size and package headers.

## First-run dialogs (HOME and Azahar)

DIALOGS_PLACEHOLDER

## Boot health (OTA `mark_good`)

sysbridge starts a boot-health thread when OTA is configured. It calls `ota.mark_good` once, after the first frame that proves the
boot worked: HOME's first frame (`firstframe` writes `/run/eternalos/home-frame` when the top panel shows HOME and the phase is `home`) or
the setup client's first paint (`/run/eternalos/firstboot-frame`). A boot that reaches neither within `--health-timeout` (240 s) leaves the
slot unmarked; the bootloader's retry counter then falls back to the previous slot (proved against the file-backed bootloader in
`tests/unit/test_firstboot.py`, class `Rollback`).

## Tests

| What | Command |
|---|---|
| files check, phase, state, install, zone, storage, boot health, rollback, socket commands | `python3 -m unittest discover -s tests/unit -p test_firstboot.py` |
| wizard model and the gamepad map | `firstboot/build.sh --test` |
| sway placement of the two windows | `python3 tools/test_screens_conf.py` |
| VM: wizard by injected keys to HOME, install on the device, missing and no-storage screens | `R=<private VM dir> tests/firstboot.sh [walk\|install\|bare\|missing\|nostorage\|all]` |

`tests/firstboot.sh` edits the image between boots, so give it a private copy (`cp --sparse=always`) prepared with
`tools/imgsync.sh --pkgs --firstboot BIN`. The VM has no splash overlay or card volume: a stub unit stands in for `splash-done`,
and `need_mount` is off in the VM's `/etc/eternalos/firstboot.json` except in the `nostorage` scenario.

## Open

- The gamepad mapping (BTN_EAST = A, BTN_SOUTH = B, BTN_NORTH/WEST = X) is a default, not checked on the RG DS.
- The system files folder follows the card layout above; Connect writes to the same folders.
- The image needs `python3-cryptography` and `/opt/eternalos/tools` (added to `image/packages.txt`, `image/build-system.sh`, `tools/imgsync.sh`).
