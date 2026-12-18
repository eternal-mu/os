# System apps: what each one is, where its code is, what tests it

A system app is anything EternalOS adds to a home. Audit of 2026-12-17: every app and every row of the Settings applets against the tests that run
without a device. "Tested in" lists the test files that name the row's key or command; it is a floor, not proof the row's every branch runs.
Commands: `python3 -m unittest discover -s tests/unit`, `bash tests/settings-app/run.sh`, `bash tests/settings-app/nds/run.sh`,
`bash tests/gamescart/run.sh`, `bash tests/firstboot/run.sh`, `bash tests/azahar/run.sh`, `bash tests/melonds/run.sh`. CI runs all of them (`ci/github/ci.yml`).

## Apps

| App | Code | Headless tests | Only a device proves |
|---|---|---|---|
| Settings, 3DS CIA | `settings-app/3ds/source/main.c`, shared `settings-app/shared/` (applet, model, draw, pages), rows from `sysbridge/schema.py` via `tools/gen-pages.py` | `tests/settings-app/{model,slider,noservice,palette,layout,sbproto}_test.c`, a render of every page in both themes (`render3ds.c`), `tests/unit/test_applets.py`, `test_applet_text.py` | touch and key input, the service call from the 3DS side (`transport_eternalos.c`), audio cues |
| Settings, DS and DSi | `settings-app/nds/source/` (ui, widgets, gfx, transport), same schema (`DS_PAGES`) | `tests/settings-app/nds/run.sh` (about 1,000 checks per mode against a real sysbridge, a PNG of every page), `tests/unit/test_ds_applet.py` | the cart booting in melonDS, touch, the transport into melonDS |
| Settings for the PSP and Other homes | none of their own: both homes use the same Settings through Switch System; name, language, time and Wi-Fi are carried by `sysbridge/homesync.py` (`_read_psp`, `_read_other`) | `tests/unit/test_homesync.py` (`PspHome`), `test_homesync_other.py`, `test_othercfg.py`, `modes/tests/test_psphome.py`, `test_other_home.py` | that a change made inside each home reaches the others (steps 8 to 10) |
| Games cart (DS, DSi) | `gamescart/source/` (`gmodel.c`, `cart.c`), list from `sysbridge/gameslist.py` | `tests/gamescart/run.sh` (model test, then a real sysbridge on a card of synthetic games: full, empty, many), `tests/unit/test_games_cart.py`, `test_games_library.py` | launching a game, the cart's own screens on a panel |
| Forwarders (3DS HOME tiles, DS, DSi, 3DS apps) | `forwarder/source/main.c`, building and installing in `games/forwarder.py`, `games/install.py` | `tests/unit/test_games_forwarder.py`, `test_forwarder_switch.py`, `test_games_install.py`, `tests/forwarders-vm.sh` (VM) | the HOME tile starting its game and Close returning to HOME |
| Overlay (HOME button menu) | rows in `sysbridge/overlay.py`, Azahar side `azahar/overlay/`, melonDS side `melonds/eternalos/overlay_qt.h` | `tests/unit/test_overlay.py`, `tests/azahar/overlay_test.cpp`, `tests/melonds/hooks_test.cpp` | the hotkey, the drawing, the lid (steps 4 and 5) |
| First start and onboarding | wizard `firstboot/src/` (`model.h`, `app.cpp`), service `sysbridge/firstboot.py`, onboarding in `modes/` | `tests/firstboot/run.sh` (48 model checks and the pad map, new in CI), `tests/unit/test_firstboot.py`, `test_onboarding.py`, `test_firstboot_in_image.py`, `tests/firstboot.sh` (VM) | the wizard on the panel, the first-run screens of each home |
| Wi-Fi join and Connect page | `sysbridge/backends.py` (NetworkManager), `connectwifi.py` (Connect over Wi-Fi), `usbbridge/wifi.py` | `tests/unit/test_sysbridge.py` (`NMTest`), `test_connect_wifi.py`, `test_wifi_auth.py`, `test_wifi_hardening.py`, `test_wifi_server.py` | a real access point, a wrong password, a hidden network |
| Name, language, time across homes | `sysbridge/homesync.py`, `modes/common/guestcfg.py`, `docs/home-settings.md` | `tests/unit/test_homesync.py` (now with `ZeroRtc`), `test_homes.py`, `test_home_cfg_live.py`, `modes/tests/test_psphome.py` | each home reading the value back (steps 8 to 10) |
| OTA, check for updates | `ota/`, `sysbridge/update_bridge.py`, Updates page | `tests/unit/test_ota*.py`, `test_update_bridge.py`, `tests/ota-*.sh` (VM) | an install and reboot on the handheld, power-loss |
| Crash and problem reports | `sysbridge/report.py`, `crashes.py`, `crashwatch.py` | `tests/unit/test_report.py` (now with `NameLists`), `test_crashes.py`, `test_crash_code_regex.py`, `tests/crash-reports-vm.sh` | an emulator crash producing a waiting report |
| RetroAchievements sign-in | `sysbridge/ra.py`, `ra_login.py`, rows in the Overlay page and Controls page | `tests/unit/test_ra.py` (a stub RetroAchievements server, password on stdin only) | typing with the on-screen keyboard, the account on the real site |
| Power-off screen | `tools/poweroffwatch.py`, the units under `image/`, `sysbridge/hw.py` | `tests/unit/test_poweroff_screen.py`, `test_poweroff_watch.py`, `tests/poweroff-screen.sh` (VM) | the fade on the real panels |
| Theme switch | `ui.appearance` in the schema, `themes/` (skins), palette in `settings-app/shared/palette.h` | `tests/settings-app/palette_test.c`, `model_test.c` (`theme_follows`), `tests/unit/test_themes_*.py` | both panels changing at once |

## What the audit changed

- First-start wizard tests never ran in CI (`firstboot/build.sh --test` was by hand). `tests/firstboot/run.sh` now runs them, and a unit test fails if CI drops any host-test script.
- Reports removed Wi-Fi names with a colon or a backslash badly: `nmcli -t` escapes both, the code undid only the colon. Fixed with a test.
- Tests added for: the library and Wi-Fi name lists and the screen config of a report, `report.flush`, the bridge without a reporter or first-start state, the melonDS clock offset reset, the Roll back success status, the first-start zone helpers, the RetroAchievements sign-in's hung and missing helper and undeletable token, and a confirmed change that fails (`test_confirm.py`).
- Applet text: the Addresses row lost its address (`ssh root@ the USB or Wi-Fi address.`); the lid row said "Lid closes the game's lid"; the Internal Resolution row said "Render resolution."; the schema still described achievements and Hardcore without the PSP home; DSi home emulator choices read "Melonds" and "Dsperate"; one British "licence" in a screen. `tests/unit/test_applet_text.py` keeps them fixed.

## Known drift, not fixed

- ~~The 3DS applet's own label table~~ fixed: `tools/gen-pages.py` generates `settings-app/shared/applet_text_gen.h` (home tiles, page menus, descriptions) from the schema's page `tile`/`help`/`menu` keys and each row's help; `--check` and `tests/unit/test_applet_text_gen.py` fail on drift. Labels are the schema's, in Title Case; a few rows name themselves differently in a `menu` item.
- `sysbridge/sysbridge.py` `main()`: the command line, the `--fake` failure exit and `hardcore_now` are tested (`sysbridge/tests/test_main.py`); the device wiring stays image-only. `ra_login.py main` is tested (`tests/unit/test_ra_login_main.py`); it printed a path as its error when the token folder was unwritable, now `ra_failed`.

## Rows

Rows come from `sysbridge/schema.py`. The first table is the 3DS applet; the second is the DS and DSi applets.

#### 3DS applet (CIA)

| Page | Row | Backing | Tested in |
|---|---|---|---|
| Updates | EternalOS version | `ota.status` | test_ota_api.py, test_rgds_release_fixes.py, test_update_bridge.py +1 |
| Updates | State | `ota.status` | test_ota_api.py, test_rgds_release_fixes.py, test_update_bridge.py +1 |
| Updates | Changelog | `ota.check` | test_ota_api.py, test_update_bridge.py, settings-app/model_test.c |
| Updates | Update channel | `ota.channel` | test_confirm.py, test_ota_api.py, settings-app/model_test.c |
| Updates | Automatic updates | `ota.auto` | test_ota_api.py, settings-app/model_test.c, settings-app/sbproto_test.c |
| Updates | Check for updates | `ota.check` | test_ota_api.py, test_update_bridge.py, settings-app/model_test.c |
| Updates | Install update | `update.start` | test_update_bridge.py, settings-app/model_test.c, system-update.sh +1 |
| Updates | Roll back | `ota.rollback` | test_ota_api.py, settings-app/model_test.c |
| Updates | Homebrew Launcher | `hbmenu.status` | test_hbmenu.py, settings-app/model_test.c |
| Updates | Update Homebrew Launcher | `hbmenu.update` | test_hbmenu.py, settings-app/model_test.c |
| Overlay | Quick overlay | `overlay.enabled` | test_ds_applet.py, test_settings_keys.py, test_sysbridge.py +4 |
| Overlay | Hotkey | `overlay.hotkey` | test_ds_applet.py, test_settings_keys.py, guest/ds-dsi-applets-guest.py +3 |
| Overlay | Sleep on lid close | `overlay.lid.close` | test_applet_text.py, melonds/hooks_test.cpp |
| Overlay | Account | `ra.status` | test_guest_policy.py, test_ra.py, settings-app/model_test.c |
| Overlay | Sign in | `ra.login` | test_ra.py, settings-app/model_test.c, settings-app/nds/host.c |
| Overlay | Sign out | `ra.logout` | test_ra.py, settings-app/model_test.c |
| Overlay | Achievements | `ra.enabled` | test_applet_text.py, test_ds_applet.py, test_overlay.py +5 |
| Overlay | Hardcore | `ra.hardcore` | test_applet_text.py, test_ds_applet.py, test_ra.py +5 |
| Overlay | Hardcore (classic) | `ra.classic.hardcore` | test_classic_sysbridge.py, test_ra.py, modes/test_dshardcore.py +2 |
| Overlay | Microphone | `audio.mic.input` | test_audio.py, test_ds_applet.py, test_settings_keys.py +3 |
| Overlay | Motion controls | `input.motion` | test_settings_keys.py, modes/test_modes.py |
| Overlay | Classic consoles | opens page `classic` | navigation (walk in model_test.c) |
| Screen | Top screen | `screen.top.mode` | test_ds_applet.py, test_overlay.py, test_screen_modes.py +10 |
| Screen | Bottom screen | `screen.bottom.mode` | test_ds_applet.py, test_overlay.py, test_screen_modes.py +6 |
| Screen | Integer scale | `screen.integer` | test_screen_modes.py, modes/test_dshardcore.py, modes/test_modes.py +1 |
| Screen | Appearance | `ui.appearance` | test_ds_applet.py, test_settings_keys.py, test_sysbridge.py +3 |
| Internal resolution | Internal resolution | `gfx.resolution` | test_ds_applet.py, test_overlay.py, test_settings_keys.py +7 |
| Report a problem | Send report | `report.send` | test_report.py, settings-app/model_test.c |
| Report a problem | Category | `report.category` | test_report.py, settings-app/model_test.c |
| Report a problem | Include screenshots | `report.screenshots` | test_report.py, settings-app/model_test.c |
| Report a problem | Waiting to send | `report.status` | test_report.py, settings-app/model_test.c |
| Developer | SSH over USB | `dev.ssh.usb` | test_confirm.py, test_dev.py, test_ds_applet.py +3 |
| Developer | SSH over Wi-Fi | `dev.ssh.wifi` | test_confirm.py, test_dev.py, test_ds_applet.py +5 |
| Developer | USB debugging (adb) | `dev.adb.usb` | test_adb.py, test_confirm.py, test_dev.py +5 |
| Developer | adb | `dev.adb` | test_adb.py, test_confirm.py, settings-app/model_test.c |
| Developer | Addresses | `dev.status` | test_confirm.py, test_dev.py, test_guest_policy.py +2 |
| Developer | Show password | `dev.password` | test_confirm.py, test_dev.py, test_guest_policy.py +3 |
| Developer | New password | `dev.password.new` | test_confirm.py, test_dev.py, test_guest_policy.py +2 |
| Developer | Host key | `dev.status` | test_confirm.py, test_dev.py, test_guest_policy.py +2 |
| Developer | Local wireless | `localplay.enabled` | test_dev.py, test_localplay.py, test_localplay_emu.py +1 |
| Developer | Connect over Wi-Fi | opens page `connect` | navigation (walk in model_test.c) |
| About | EternalOS version | `about.get` | test_ds_applet.py, test_settings_keys.py, test_other_switch.py +1 |
| About | Device | `about.get` | test_ds_applet.py, test_settings_keys.py, test_other_switch.py +1 |
| About | Open-source licenses | `about.licences` | test_applet_text.py, test_settings_keys.py, settings-app/model_test.c |
| About | Backups | `saves.list` | test_ds_applet.py, test_guest_policy.py, test_saves_api.py +2 |
| About | Back up now | `saves.backup` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Restore backup | `saves.restore` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Export to card | `saves.export` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Import from card | `saves.import` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Crash reports | opens page `crashes` | navigation (walk in model_test.c) |
| About | Switch System | opens page `switch` | navigation (walk in model_test.c) |
| Crash reports | Send crash reports | `reports.auto` | test_crashes.py, test_report.py, crash-reports-vm.sh +1 |
| Crash reports | Waiting for you | `crashes.status` | test_crashes.py, crash-reports-vm.sh, settings-app/model_test.c |
| Crash reports | Next report | `crashes.status` | test_crashes.py, crash-reports-vm.sh, settings-app/model_test.c |
| Crash reports | View details | `crashes.show` | test_crashes.py |
| Crash reports | Send it | `crashes.send` | test_crashes.py, crash-reports-vm.sh |
| Crash reports | Delete it | `crashes.delete` | test_crashes.py |
| Crash reports | Send all | `crashes.send_all` | test_crashes.py |
| Crash reports | Delete all | `crashes.delete_all` | test_crashes.py, crash-reports-vm.sh |
| Switch System | 3DS | `mode.switch` 3ds | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Switch System | DS | `mode.switch` ds | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Switch System | DSi | `mode.switch` dsi | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Switch System | 3DS apps | `mode.switch` hb | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Switch System | TWiLight Menu++ | `mode.switch` twilight | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Switch System | PSP | `mode.switch` psp | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Switch System | Other | `mode.switch` other | test_other_overlay.py, test_classic_sysbridge.py, test_ds_applet.py +16 |
| Connect over Wi-Fi | Connect over Wi-Fi | `connect.wifi` | test_connect_wifi.py, e2e/vh/vh_vmphase.py |
| Connect over Wi-Fi | Address | `connect.status` | test_confirm.py, test_connect_wifi.py, settings-app/model_test.c |
| Connect over Wi-Fi | Address by IP | `connect.status` | test_confirm.py, test_connect_wifi.py, settings-app/model_test.c |
| Connect over Wi-Fi | Show password | `connect.password` | test_connect_wifi.py, e2e/vh/vh_vmphase.py, settings-app/model_test.c |
| Connect over Wi-Fi | New password | `connect.password.new` | test_connect_wifi.py, settings-app/model_test.c |
| Classic consoles | Screen | `classic.screen.mode` | test_classic_sysbridge.py, classic-vm.sh, modes/test_retro.py |
| Classic consoles | Integer scale | `classic.screen.integer` | test_classic_sysbridge.py, classic-vm.sh, modes/test_retro.py |
| Classic consoles | Smoothing | `classic.smooth` | test_classic_sysbridge.py, modes/test_retro.py |
| Classic consoles | Handheld LCD look | `classic.lcd` | test_classic_sysbridge.py, modes/test_retro.py |
| Classic consoles | Save on exit | `classic.resume` | test_classic_sysbridge.py, modes/test_retro.py |
| Classic consoles | Games found | `classic.status` | test_classic_sysbridge.py, classic-vm.sh, settings-app/model_test.c |
| Classic consoles | Needs BIOS | `classic.status` | test_classic_sysbridge.py, classic-vm.sh, settings-app/model_test.c |

#### DS and DSi applets

| Page | Row | Backing | Tested in |
|---|---|---|---|
| Display | Upper Screen | `screen.top.mode` | test_ds_applet.py, test_overlay.py, test_screen_modes.py +10 |
| Display | Lower Screen | `screen.bottom.mode` | test_ds_applet.py, test_overlay.py, test_screen_modes.py +6 |
| Display | Integer scale | `screen.integer` | test_screen_modes.py, modes/test_dshardcore.py, modes/test_modes.py +1 |
| Display | 3D Resolution | `gfx.resolution` | test_ds_applet.py, test_overlay.py, test_settings_keys.py +7 |
| Display | Filter | `gfx.filter` | test_ds_applet.py, guest/ds-dsi-applets-guest.py, melonds/hooks_test.cpp +1 |
| Display | Appearance | `ui.appearance` | test_ds_applet.py, test_settings_keys.py, test_sysbridge.py +3 |
| Audio | Sound quality | `audio.interp` | test_ds_applet.py, guest/ds-dsi-applets-guest.py, modes/test_dshardcore.py +1 |
| Audio | Microphone | `audio.mic.input` | test_audio.py, test_ds_applet.py, test_settings_keys.py +3 |
| Controls | Overlay | `overlay.enabled` | test_ds_applet.py, test_settings_keys.py, test_sysbridge.py +4 |
| Controls | Overlay Hotkey | `overlay.hotkey` | test_ds_applet.py, test_settings_keys.py, guest/ds-dsi-applets-guest.py +3 |
| Controls | Fast forward key | `ff.key` | test_ds_applet.py, guest/ds-dsi-applets-guest.py, modes/test_modes.py +1 |
| Controls | Fast forward speed | `ff.speed` | test_ds_applet.py, guest/ds-dsi-applets-guest.py, modes/test_dshardcore.py +2 |
| Controls | Account | `ra.status` | test_guest_policy.py, test_ra.py, settings-app/model_test.c |
| Controls | Sign in | `ra.login` | test_ra.py, settings-app/model_test.c, settings-app/nds/host.c |
| Controls | Sign out | `ra.logout` | test_ra.py, settings-app/model_test.c |
| Controls | Achievements | `ra.enabled` | test_applet_text.py, test_ds_applet.py, test_overlay.py +5 |
| Controls | Hardcore | `ra.hardcore` | test_applet_text.py, test_ds_applet.py, test_ra.py +5 |
| Controls | Hardcore (classic) | `ra.classic.hardcore` | test_classic_sysbridge.py, test_ra.py, modes/test_dshardcore.py +2 |
| Controls | Classic consoles | opens page `classic` | navigation (walk in model_test.c) |
| Updates | Check for updates | `ota.check` | test_ota_api.py, test_update_bridge.py, settings-app/model_test.c |
| Updates | Install update | `update.start` | test_update_bridge.py, settings-app/model_test.c, system-update.sh +1 |
| Updates | Update channel | `ota.channel` | test_confirm.py, test_ota_api.py, settings-app/model_test.c |
| Updates | Automatic updates | `ota.auto` | test_ota_api.py, settings-app/model_test.c, settings-app/sbproto_test.c |
| Updates | What's new | `ota.check` | test_ota_api.py, test_update_bridge.py, settings-app/model_test.c |
| Updates | Roll back | `ota.rollback` | test_ota_api.py, settings-app/model_test.c |
| Report a problem | Collect logs | `report.collect` | test_dev.py, test_settings_keys.py, settings-app/model_test.c |
| Report a problem | Where is my report? | `report.last` | test_ds_applet.py |
| Developer | SSH over USB | `dev.ssh.usb` | test_confirm.py, test_dev.py, test_ds_applet.py +3 |
| Developer | SSH over Wi-Fi | `dev.ssh.wifi` | test_confirm.py, test_dev.py, test_ds_applet.py +5 |
| Developer | USB debugging (adb) | `dev.adb.usb` | test_adb.py, test_confirm.py, test_dev.py +5 |
| Developer | Online service | `online.ds` | test_localplay.py, test_overlay.py, test_wfc.py |
| Developer | DSi home emulator | `dsi.home_backend` | test_dsperate_package.py, modes/test_dsperate.py |
| Developer | Local wireless | `localplay.enabled` | test_dev.py, test_localplay.py, test_localplay_emu.py +1 |
| Developer | Nearby | `localplay.status` | test_localplay.py, settings-app/model_test.c |
| Developer | Addresses | `dev.status` | test_confirm.py, test_dev.py, test_guest_policy.py +2 |
| Developer | Show password | `dev.password` | test_confirm.py, test_dev.py, test_guest_policy.py +3 |
| Developer | New password | `dev.password.new` | test_confirm.py, test_dev.py, test_guest_policy.py +2 |
| Developer | Connect over Wi-Fi | opens page `connect` | navigation (walk in model_test.c) |
| About | EternalOS version | `about.get` | test_ds_applet.py, test_settings_keys.py, test_other_switch.py +1 |
| About | System | `about.get` | test_ds_applet.py, test_settings_keys.py, test_other_switch.py +1 |
| About | System files | `about.get` | test_ds_applet.py, test_settings_keys.py, test_other_switch.py +1 |
| About | Open-source licenses | `about.licences` | test_applet_text.py, test_settings_keys.py, settings-app/model_test.c |
| About | Backups | `saves.list` | test_ds_applet.py, test_guest_policy.py, test_saves_api.py +2 |
| About | Back up now | `saves.backup` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Restore backup | `saves.restore` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Export to card | `saves.export` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Import from card | `saves.import` | test_ds_applet.py, test_saves_api.py, settings-app/model_test.c |
| About | Crash reports | opens page `crashes` | navigation (walk in model_test.c) |
| Crash reports | Send crash reports | `reports.auto` | test_crashes.py, test_report.py, crash-reports-vm.sh +1 |
| Crash reports | Waiting for you | `crashes.status` | test_crashes.py, crash-reports-vm.sh, settings-app/model_test.c |
| Crash reports | Next report | `crashes.status` | test_crashes.py, crash-reports-vm.sh, settings-app/model_test.c |
| Crash reports | View details | `crashes.show` | test_crashes.py |
| Crash reports | Send it | `crashes.send` | test_crashes.py, crash-reports-vm.sh |
| Crash reports | Delete it | `crashes.delete` | test_crashes.py |
| Crash reports | Send all | `crashes.send_all` | test_crashes.py |
| Crash reports | Delete all | `crashes.delete_all` | test_crashes.py, crash-reports-vm.sh |
| Connect over Wi-Fi | Connect over Wi-Fi | `connect.wifi` | test_connect_wifi.py, e2e/vh/vh_vmphase.py |
| Connect over Wi-Fi | Address | `connect.status` | test_confirm.py, test_connect_wifi.py, settings-app/model_test.c |
| Connect over Wi-Fi | Address by IP | `connect.status` | test_confirm.py, test_connect_wifi.py, settings-app/model_test.c |
| Connect over Wi-Fi | Show password | `connect.password` | test_connect_wifi.py, e2e/vh/vh_vmphase.py, settings-app/model_test.c |
| Connect over Wi-Fi | New password | `connect.password.new` | test_connect_wifi.py, settings-app/model_test.c |
| Classic consoles | Screen | `classic.screen.mode` | test_classic_sysbridge.py, classic-vm.sh, modes/test_retro.py |
| Classic consoles | Integer scale | `classic.screen.integer` | test_classic_sysbridge.py, classic-vm.sh, modes/test_retro.py |
| Classic consoles | Smoothing | `classic.smooth` | test_classic_sysbridge.py, modes/test_retro.py |
| Classic consoles | Handheld LCD look | `classic.lcd` | test_classic_sysbridge.py, modes/test_retro.py |
| Classic consoles | Save on exit | `classic.resume` | test_classic_sysbridge.py, modes/test_retro.py |
| Classic consoles | Games found | `classic.status` | test_classic_sysbridge.py, classic-vm.sh, settings-app/model_test.c |
| Classic consoles | Needs BIOS | `classic.status` | test_classic_sysbridge.py, classic-vm.sh, settings-app/model_test.c |


## Device steps (RG DS, in order)

Only what no headless test can show. Debug build, volume 0, asleep after. Each step says what to look at.

1. Boot a card with no system files: the first-start wizard shows "System files missing" with Retry and Power Off. A and B work, Power Off asks first.
2. Copy the files with EternalOS Connect, choose Retry: "Files found. Starting…", then the install progress, then the first home.
3. First run of each home (3DS HOME Menu, DSi Menu, DS menu): onboarding asks for name, birthday and language once, never again.
4. Open Settings from each home. Every page opens with touch and with keys; B goes back; Close returns to that home.
5. Overlay page: switch Quick overlay off, the hotkey does nothing in a game; on, it opens. Change the hotkey, the new one opens it. Sleep on lid close on: closing the lid in a game sleeps it and opening wakes it. Off: the system's own lid behavior. Check the row reads right on the 3DS applet, the DS applets and the in-game overlay.
6. RetroAchievements: Sign in with the on-screen keyboard (user, then password), the Account row shows the name. Wrong password shows "Wrong user name or password." Sign out asks first.
7. Hardcore on, start a DS game from the Games list: states, cheats, rewind and slow motion are refused; from the DS menu they still work. The same for a PSP game.
8. Change the name in the DSi settings, then open 3DS Settings and the PSP home: the same name. Repeat with birthday and language from the 3DS side.
9. Set the time zone in Settings. The clock agrees in 3DS HOME Menu, DSi Menu, DS menu and the PSP home; after a game with a clock change in melonDS the offset is not applied twice.
10. Save a Wi-Fi network in the DS menu, in the DSi settings and in 3DS System Settings: each is joined and appears on the others. With the host link down, the DS menu's connection test fails at the first stage and passes again when the link returns.
11. Updates: Check for updates with Wi-Fi off says it could not check; with Wi-Fi on lists the version and notes. Install with power plugged in restarts into the new version; Roll back asks first and says to restart.
12. Report a problem: send with screenshots on and off. With Wi-Fi off the report is saved and "Waiting to send" shows 1; turn Wi-Fi on and it is sent with a code.
13. Crash reports: stop an emulator with a signal over SSH. The report appears under Waiting for you; View details shows no names or addresses; Delete it and Delete all ask first.
14. Developer: SSH over Wi-Fi, Show password and New password each ask for L + R held for 2 seconds; B cancels. Addresses lists the USB and Wi-Fi addresses and reads as one sentence.
15. Connect over Wi-Fi: turn it on, open the address from a computer, sign in with the password shown once.
16. Backups: Back up now, Restore backup with a number, Export to card and Import from card with a computer in between.
17. Games cart in DS mode and DSi mode: the list scrolls, a game starts, the empty card says "No games yet", a file removed from the card after the list loaded says "It may have been removed from the card."
18. Forwarders: a DS, a DSi and a 3DS game each start from its HOME Menu tile; Close returns to HOME. A tile whose file is gone says so.
19. Switch System: every row starts its home; the running home is not listed; a home without its files shows the Connect message. PSP works end to end and returns.
20. Power off and reboot from the overlay and with the power key: the logo fades to black on both panels and no console text appears.
21. Appearance dark and light: both applets, and the overlay follow; both panels change together.
22. Classic consoles page: Games found counts match the card; a console missing its BIOS is listed under Needs BIOS until the file is added.

### Results on the RG DS, fulltest.25 (2026-12-18, `eternalos-rgds-ft25-check`)

One-shot file mode, no network, no hands. "needs ft26" = needs code main has and fulltest.25 does not. Evidence: `devices/rgds.md` STATUS 12-18.

| Step | Result |
|---|---|
| 1 First start, no system files | not run (the card already had files; image-only) |
| 2 Connect copy and Retry | not run (needs a computer on Connect) |
| 3 First run of each home | not run (state already set up) |
| 4 Settings from each home | **pass** (3DS, DSi and DS applets open; pages open with the pad; Close returns). Touch in the DSi/DS applets seen; one possible reboot after closing the 3DS applet, unreproduced |
| 5 Overlay page | not run (needs the hotkey and the lid) |
| 6 RetroAchievements | not run (needs the network and a keyboard session) |
| 7 Hardcore | not run |
| 8 Name across homes | not run |
| 9 Time zone | not run |
| 10 Wi-Fi networks | not run (no network) |
| 11 Updates | **pass for Wi-Fi off** on 3DS, DSi and DS ("Couldn't check for updates…"); Wi-Fi on and Install/Roll back not run |
| 12 Report a problem | not run |
| 13 Crash reports | not run |
| 14 Developer | **partial**: SSH-over-Wi-Fi shows the L + R hold prompt, expires, value unchanged; the physical hold and B need a person |
| 15 Connect over Wi-Fi | not run (no network) |
| 16 Backups | not run |
| 17 Games cart | **partial**: DS cart shows "No games yet"; B -> Settings twice restarted the session into 3DS HOME (open item) |
| 18 Forwarders | not run |
| 19 Switch System | **pass**: rows start their home (3DS, DSi, DS, PSP), PSP works end to end and returns; the PSP row only appears once the PSP file is staged |
| 20 Power off and reboot | not run (needs the power key; no reboot from the overlay tried) |
| 21 Appearance dark/light | not run |
| 22 Classic consoles page | not run; the launches themselves are in the STATUS table (Dreamcast now hidden, so it is not listed) |
