# RG DS launch checklist (beta)

Decided by Kyle 2026-12-15: EternalOS launches on the RG DS before the Retroid Pocket Duo, as a **beta**, shipped as a
**card-only SD image** (flash, insert, boot; nothing on the device's internal storage changes; pull the card to get the
stock system back). **3DS, DS and DSi modes are all in the launch**, and DS and DSi each get their own settings applet.

Status: `todo` / `doing (<agent or branch>)` / `done (<sha>)`.

## Must have

| # | Item | Status |
|---|---|---|
| 1 | Standalone SD image: our own boot partition (U-Boot, kernel, DTB built from public source), no ROCKNIX files copied at build or run time; Mali driver redistribution terms confirmed | planned (docs/rgds-card-boot.md) |
| 2 | First-boot setup: language, Wi-Fi, time zone, then "add your system files" (Connect over USB or the card); a clear screen, never a crash or black screen, when files are missing | todo |
| 3 | Device check on the RG DS: physical buttons, finger touch, power/volume keys, per-screen brightness, audio, Wi-Fi, battery level, charging, sleep incl. lid close (deep-sleep fallback if suspend fails) | todo |
| 4 | Game speed survey on the RG DS (3DS, DS, DSi); auto internal resolution tuned; published "runs well" notes without game names in the repo | todo |
<<<<<<< HEAD
| 5 | 3DS: settings applet, overlay, HOME suspend/resume/close cycle, bug reports from the applet (code + tests on `eternalos-bug-reports`, docs/bug-reports.md; device run and the image's `report.json` left), all landed and checked on the device | doing |
| 6 | DS and DSi modes: melonDS build, mode switch, system hooks, and a settings applet for each, checked on the device | doing (a91f51a0 modes) |
=======
| 5 | 3DS: settings applet, overlay, HOME suspend/resume/close cycle, bug reports from the applet, all landed and checked on the device | doing |
| 6 | DS and DSi modes: melonDS build, mode switch, system hooks, and a settings applet for each, checked on the device | doing (a91f51a0 modes; applets designed: `docs/ds-dsi-applets.md`, mockups `ds-settings`, `dsi-settings`) |
>>>>>>> origin/eternalos-ds-dsi-applets
| 7 | Updates end to end: stable + beta channels on R2, a signed update installed on the RG DS, a failed update rolls back by itself, saves never touched; release key has an offline backup | todo |
| 8 | GPL source release per version (kernel, U-Boot, Azahar + our patches, melonDS + patches, ewdb) published where users can get it | planned (docs/rgds-card-boot.md) |
| 9 | Connect site and /eternalos page with the RG DS card install guide, reviewed by Kyle, then deployed | doing (32a7944d) |
| 10 | Rename finished: no ds-os / eternalos in anything users see | todo |

## Should have

| # | Item | Status |
|---|---|---|
| 11 | Recovery doc: pull the card to return to the stock system; nothing internal is written | todo |
| 12 | Known issues + FAQ page | todo |
| 13 | Save backup before every update; save export through Connect | todo |

## Later

Retroid Pocket Duo support (OpenABL swap, boot piece), the WebUSB installer for the Duo, AYN Thor, Anbernic DDS.
