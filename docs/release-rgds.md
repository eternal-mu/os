# RG DS launch checklist (beta)

Decided by Kyle 2026-12-15: EternalOS launches on the RG DS before the Retroid Pocket Duo, as a **beta**, shipped as a
**card-only SD image** (flash, insert, boot; nothing on the device's internal storage changes; pull the card to get the
stock system back). **3DS, DS and DSi modes are all in the launch**, and DS and DSi each get their own settings applet.

Status: `todo` / `doing (<agent or branch>)` / `done (<sha>)`.

## Must have


**Release home (Kyle 12-16):** at release `eternal-mu/os` goes public and holds everything: the sources (GPL bundles from `tools/source-release.py`), the card images and the signed update releases (stable + beta channels). `eternal-mu/docs` stays the test repo until then. Before it goes public: a history audit (no private files, keys, Nintendo material or game names in any commit).

| # | Item | Status |
|---|---|---|
| 1 | Standalone SD image: our own boot partition (U-Boot, kernel, DTB built from public source), no ROCKNIX files copied at build or run time; Mali driver redistribution terms confirmed | done (3d9f4b3, branch eternalos-rgds-card-build; not yet run on the device) |
| 2 | First boot = the start home's own first-run (card `system/setup.json` `start_home`, optional `time_zone`): 3DS initial setup, DS firmware settings screen or DSi initial setup, only in the start home; EternalOS reads the answers back and syncs language, nickname, birthday, time zone/clock and Wi-Fi (`docs/native-onboarding.md`); no EternalOS setup screen, only the install progress and a clear files-missing screen, never a crash or black screen | doing (branch eternalos-native-onboarding: formats, routing, sync, firmware work copies unit-tested, parsers checked on the user's DS/DSi firmware; open: the 3DS and DSi first-runs proven in the VM, the DS settings screen completed end to end; HOME's Theme Shop dialogs not pre-answered) |
| 3 | Device check on the RG DS: physical buttons, finger touch, power/volume keys, per-screen brightness, audio, **mic + motion** (is there a body mic, blow/speak in a DS game; tilt in a 3DS gyro game, axis signs: `docs/input.md` "Checks on the device"), Wi-Fi, battery level, charging, sleep incl. lid close (deep-sleep fallback if suspend fails) | doing (eternalos-rgds-image-overnight: own image beside ROCKNIX reached HOME once, Vulkan on libmali; black-window fade, shader-cache dialog, relaunch loop, in-guest watchdog built and preflight-green in the VM, **no device boot of this build yet**: watchdog hang test, then HOME, are the ordered morning steps in `devices/rgds.md`; the intermittent Azahar crash is narrowed to a libmali/WSI experiment) |
| 4 | Game speed survey on the RG DS (3DS, DS, DSi); auto internal resolution tuned; published "runs well" notes without game names in the repo | todo |
| 5 | 3DS: settings applet, overlay, HOME suspend/resume/close cycle, bug reports from the applet (landed 8917b12, docs/bug-reports.md; device run left), all landed and checked on the device | doing |
| 6 | DS and DSi modes: melonDS build, mode switch, system hooks, and a settings applet for each, checked on the device | doing (a91f51a0 modes; applets designed: `docs/ds-dsi-applets.md`; D3 spike: unsigned DSi title lists but launch is refused, so DSi applet = direct boot, no Menu icon; mockups `ds-settings`, `dsi-settings`; applets built: `settings-app/nds/`, host-tested against a real sysbridge and run in melonDS (FreeBIOS) round-tripping every key; device run left) |
| 7 | Updates end to end: stable + beta channels on GitHub releases (test repo `eternal-mu/docs`; production host decided later), a signed update installed on the RG DS, a failed update rolls back by itself, saves never touched; release key has an offline backup | todo |
| 8 | GPL source release per version (kernel, U-Boot, Azahar + our patches, melonDS + patches, ewdb) published where users can get it | tooling done (`tools/source-release.py`, docs/source-release.md), publish pending (where it goes is Kyle's call) |
| 9 | Connect site and /eternalos page with the RG DS card install guide, reviewed by Kyle, then deployed | doing (32a7944d) |
| 10 | Rename finished: no ds-os / eternalos in anything users see | done (rename e34706e; tools/check_user_strings.py 0 hits on main) |

## Should have

| # | Item | Status |
|---|---|---|
| 11 | Recovery doc: pull the card to return to the stock system; nothing internal is written | done (docs/user/recovery.md; not yet on the Connect site) |
| 12 | Known issues + FAQ page | done (docs/user/faq.md, known-issues.md; not yet on the Connect site) |
| 13 | Save backup before every update; save export through Connect | done (save backup before updates + Saves page + Connect save export landed 12-16) |
| 14 | Repo history audit before `eternal-mu/os` goes public: no private files, keys, Nintendo material or game names in any commit; rewrite or squash if needed (Kyle 12-16: before release, not now) | todo |
| 15 | Older consoles (classic games), optional beta: RetroArch + cores run natively, forwarder tiles per console, Classic consoles settings, RetroAchievements and Hardcore | builds for aarch64 (light cores), host tests green; **not run in a VM or on a device**; heavy cores (PS1, N64, PSP, Saturn, Dreamcast) not built; licence questions open (`docs/classic-consoles.md`) |

## Later

Retroid Pocket Duo support (OpenABL swap, boot piece), the WebUSB installer for the Duo, AYN Thor, Anbernic DDS.
