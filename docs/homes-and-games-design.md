# Homes and games: every home fully usable on its own (design, approved by Kyle 2026-12-16)

## Intent
EternalOS should feel native. Kyle: "I want each home fully usable on its own." A game copied onto the card shows up as a tile on
every home that can run it, launches from there, and returning home goes back to **the home it was launched from**.

## Decisions (Kyle, 2026-12-16)
| # | Decision |
|---|---|
| D1 | Each home is fully usable on its own: 3DS HOME, the DSi Menu and DS mode each list and launch the games they can run. |
| D2 | 3DS games are **installed**: a cart image copied onto the card is converted and installed as a HOME title (own tile); the extra copy is deleted once the install is verified. Encrypted files stay refused (`usbbridge/gamecheck.py`). |
| D3 | DS and DSi games appear on 3DS HOME as **forwarder tiles** in a **"DS" folder** that EternalOS creates and keeps up to date (the user may drag tiles out; EternalOS never moves them back). |
| D4 | The DSi Menu shows DS/DSi game tiles and the Settings applet through the **scoped launch hook** in our melonDS patch (only titles EternalOS created; any other unsigned title stays refused; never a Nintendo file change). Branch `eternalos-dsi-launch-hook`. |
| D5 | **Return goes to the origin home.** A DS game launched from 3DS HOME returns to 3DS HOME, not a DS/DSi home. Launched from the DSi Menu: back to the DSi Menu. From the DS Games cart: back to it. |
| D6 | Saves are per game, shared whichever home launched it. |
| D7 | Adding or removing a game on the card updates every home at the next start (and right away after a Connect copy). |

## Per home
| Home | Shows | Limit | Overflow |
|---|---|---|---|
| 3DS HOME (Azahar) | 3DS games (installed), "DS" folder of forwarders, Settings applet | 360 icons, 60 folders | Past 360: forwarders beyond the limit are not created; the DS Games list (below) still has every game. Report it in Settings > Storage. |
| DSi Menu (melonDS, DSi) | DS + DSi games as NAND titles, Settings applet | ~40 titles (to be measured) | 39 most recently played/added get tiles; the last tile "All games" opens the Games cart in DSi mode. |
| DS mode (melonDS, DS firmware) | the cart tile only (firmware limit) | 1 | The cart is the **EternalOS Games cart**: a native-looking list of the DS games. |

## Approaches considered
- A. 3DS HOME as the only home (forwarders for DS; no hook). Rejected: the DSi Menu and DS mode would not stand on their own (D1).
- **B+C (chosen). Each home lists what it can run, 3DS HOME also lists DS games** (a real 3DS plays DS games), DSi Menu via the hook.
- TWiLight Menu++ inside melonDS as the DS/DSi home. Rejected: slower and less compatible than direct boot, and not the system's own home.

## Parts (disjoint files)
1. **3DS install pipeline** (`usbbridge/`, a new `games/` package): on copy (Connect) and at the boot scan, a decrypted cart
   image is converted to an installable title and installed into Azahar's emulated storage; `.cia` installs directly; the
   source is deleted only after the installed title verifies (hash/size). Destructive: tests first, fail safe on empty or
   unexpected input. Export back out through Connect is a later item.
2. **Forwarders + "DS" folder** (`forwarder/` 3DS homebrew, `tools/home_layout.py`): one forwarder title per DS/DSi game, the
   game's own icon and name from its `.nds` banner, title ID derived from the game's hash (stable across rebuilds); tapping
   it asks sysbridge `mode.switch {mode, game, origin: "3ds"}`. HOME layout: create/refresh the "DS" folder (folder format in
   SaveData.dat to be read first); never move a tile the user moved.
3. **DSi Menu games** (after the hook lands): the importer adds DS/DSi games to the NAND working copy (`/storage/eternalos/state/dsi/nand.bin`,
   never the user's original), the 39 + "All games" rule, removal of gone games.
4. **EternalOS Games cart** (`settings-app/nds` or a sibling `.nds`): lists `games/ds` (DS mode) or `games/ds` + `games/dsi`
   (DSi "All games"); picking one asks `mode.switch` with origin = the cart.
5. **Origin-aware return** (`modes/`, `sysbridge/`, melonDS overlay rows): the session records the origin home; HOME / Close
   in a melonDS game goes back to it through the mode transition (`eternalos-mode-transition`).
6. **Sync** (`games/` scan): one index of the card's games (id = content hash), diffed at boot and after each Connect copy,
   drives parts 1-3; a removed game removes its tile, forwarder and NAND title. Destructive: tests first.

Order: 6 and 1 first (the index everything reads), then 2, 4 and 5 in parallel, then 3 once the hook is in.

## Non-goals and anti-goals
- No change to any Nintendo file; the hook never lets a non-EternalOS unsigned title through.
- No game names in code, docs, logs or tests; test with homebrew only. User files and screenshots stay private.
- A game must never be deleted before its installed copy verifies.

## Left to the builders
Forwarder title ID range, the HOME folder record format, Azahar's install entry point, how "recently played" is stored for
the DSi 39 rule, the exact boot-scan timing.
