# Forwarders: DS, DSi and .3dsx games as tiles on 3DS HOME

Design: `docs//specs/2026-12-16-homes-and-games-design.md` (part 2, D3, D5). Code: `games/forwarder.py`, `forwarder/` (the 3DS app), `tools/home_layout.py` (folders),
`sysbridge/sysbridge.py` (`mode.switch {game}`), `modes/` (a `.3dsx` in 3DS mode). Tests: `tests/unit/test_games_forwarder.py`, `test_home_layout.py`, `test_forwarder_switch.py`, `modes/tests/test_modes.py`.

## What the user sees
A DS or DSi game copied to the card (Connect, `games/ds` or `games/dsi`) and a `.3dsx` (`games/3ds`) get a **tile on 3DS HOME**: the game's own icon and title, publisher "EternalOS".
DS and DSi tiles sit in a folder **"DS"**; `.3dsx` forwarders and installed 3DS homebrew sit in a folder **"Homebrew"**. Opening a tile starts that game in DS or DSi mode (or the `.3dsx` in
Azahar) and its HOME/Close comes back to 3DS HOME (`origin: "3ds"`, the mode-transition work acts on it). Remove the file from the card and the tile goes at the next sync.
A `.nds` is accepted by Connect now (`usbbridge/gamecheck.py`: unit code 0/2/3 and ARM9/ARM7 offsets inside the file; no CRCs, patched dumps often have a stale one).

## The forwarder title
- **Template, not a compiler.** `forwarder/build.sh` builds ONE decrypted NCCH (`forwarder.tpl`: `.code` uncompressed, `icon`, `banner`) in the `eternalos-3ds-sdk` container, like the settings app.
  The image ships it at `/usr/share/eternalos/forwarder/forwarder.tpl` (`FWD_DIR` in `image/build-system.sh`; named `.tpl` because the release guard refuses `*.cxi`). No template: no tiles, nothing else changes.
- **Per game, `games.forwarder.build()` patches a copy**: the title id (NCCH header 0x108 and 0x118, ExHeader jump id and ACI program id), the 32-byte marker in `.code`
  (`DSFWD001` + the game's index id + the mode `ds|dsi|3ds`, the one thing `forwarder/source/main.c` carries), the ExeFS `icon` (SMDH: the game's title in all 16 languages, publisher "EternalOS", the
  48x48 icon from the index PNG centred on white, the 24x24 one box-filtered; a game without an icon keeps the template's), then every hash again: the ExeFS file hashes, the ExeFS header
  hash (NCCH 0x1C0) and the ExHeader hash (0x160). It refuses a template that is encrypted, has no ExHeader/`icon`/`.code`, or has not exactly one marker.
- **Install** is `games/install.py`'s own writer (decrypted NCCH as content 0, synthetic TMD and ticket, verified from disk, previous install restored on failure). A forwarder has no saves.
- **The app** (`forwarder/source/main.c`, ~90 lines): reads its marker, opens `eos:sb` (the settings app's transport), sends `mode.switch {mode, game, origin: "3ds"}`, waits to be stopped by the
  switch. Any failure shows one line and START returns to HOME. Unpatched, it says so.
- **sysbridge** resolves `game` (an index id, never a path) against `<storage>/state/games.json`: the entry's file must be on the card inside `games/`, and the mode must run it (ds files: DS or DSi;
  dsi files: DSi; `.3dsx`: 3DS). Anything else is `bad_value` and nothing starts. `eternalos-mode 3ds --game FILE.3dsx` boots Azahar on that file (`eternalos-azahar dual FILE`); the homebrew-home work may replace this.

## Title ids (`settings-app/titles.conf`)
`00040000 00D5C000..00D5FFFF` (unique ids `0D5C0..0D5FF`, right after the applets' `0D5B0..0D5BF`; 16384 ids, HOME shows 360). The id is a hash slot of the game id (`sha256("eternalos-forwarder-v1"+id)`), probed
past ids we already use and past any title directory on the card, so a game keeps its id across rebuilds and never lands on someone else's title.

## Sync (`Library.sync` -> `Forwarders.sync`, state `state/forwarders.json`)
Per sync: forwarders of games that are gone are **removed first**, then new ones are built and installed, then changed ones (title, icon, folder, mode or template) are rebuilt in place.
`forwarders.json` lists every forwarder we installed (`title_id`, `mode`, `folder`, `sig`, the install record); it is the only thing that lets a title be removed.
**Removal fails safe** (tests first): the record must be one of ours, its id inside the range above, its install record naming that same id, and the content still byte-identical to what we
installed (`install.uninstall`); a corrupt or foreign state file reads as empty and removes nothing; an index scan that saw no `games/{3ds,ds,dsi}` folders (card not mounted) removes nothing.
Saves (`data/`) are never touched. **Limit:** HOME shows 360 icons (`HOME_SLOTS` minus a reserve for its own apps minus every other application title on the card); a new forwarder past it is not
built and its game id is listed in `over_limit` in `forwarders.json` for Settings > Storage (the DS Games cart still lists every game). The earliest-added games get the tiles.

## Folders (`tools/home_layout.py`, `python3 -m games folders`, `eternalos-games-folders.service`)
**Format** (3dbrew "Home Menu"; the spec expected it in SaveData.dat, it is not: the folder table is in **Launcher.dat**, SaveData.dat only holds each SD title's folder id):
| File | Offset | What |
|---|---|---|
| both | SaveData 0xF80 / Launcher 0x106A | 360 x s8: the folder a title is in, -1 = top level (parallel to the title-id slots) |
| both | SaveData 0xCB0 / Launcher 0xD9A | 360 x u16: the title's position. Top level: the sort key shared with the folders and system apps; in a folder: its index inside it |
| Launcher | 0xD80 | u16: the number the next folder gets (starts at 1) |
| Launcher | 0x11DC | 60 x s16: the folder's own tile position, -1 = unused slot (same sort key as the icons) |
| Launcher | 0x1434 / 0x1470 / 0x14E8 | 60 x u8 rows (2) / 60 x u16 cursor / 60 x u16 scroll |
| Launcher | 0x1560 | 60 x 0x22 bytes UTF-16LE name, not terminated (17 characters) |
| Launcher | 0x1D58 | 60 x u32 folder number |
`fill_folders` creates the folder (first free slot, position after the highest top-level one) and moves each listed title in (position = next free index inside it). A folder holds 60 icons and
there are 60 folders; past either the tile stays where it is and is reported (`full`, `folder_limit`). A title that is not in SaveData.dat yet waits (the folder pass lists it first). Only these arrays change.
**Never move a tile the user moved**: every title we file is stamped in `eternalos-folders.json` (Azahar user dir); a stamped title is never touched again, a title already in some folder counts as
filed, and stamps of titles no longer wanted are dropped (a reinstalled game is filed again). HOME honours a patched file only for titles whose `Cache.dat` entry exists (`docs/image.md`), and **HOME does not write a new title into `SaveData.dat`/`Cache.dat` by itself**: it lists it in memory (a gift box) and
writes it only when a tile is launched (VM, 2026-12-17: ten minutes, page flips, unwrap, a restart and a SIGINT changed nothing; pressing Open on a tile wrote both files at once, with exactly the titles HOME had in memory).
So the watcher does not wait for HOME: once HOME's files are there and quiet (size and mtime stable), under the same lock as `eternalos-home-layout.service` it stops `kiosk`, **lists** the new titles itself
(`list_titles`: first free SaveData slot, the position after every other one, no folder; the first free `Cache.dat` entry with the flags HOME writes for a known title, its `0xB48` used byte set, and that entry's
`CacheD.dat` icon slot emptied so HOME fills it from the title), files them and starts `kiosk` (one HOME restart, only when something changed). A title HOME can not see (the synthetic cart of `tests/games-vm.sh`
is never shown) is dropped again by HOME's next write and listed again at the next boot.
**Filing into the folders is off (`home_layout.FILE_INTO_FOLDERS = False`).** The VM shows HOME draws the folder we create (name, tile), but its list is empty: HOME ignores the folder id we set for the title in
`SaveData.dat` (0xF80), and its next write moves the title back to the top level (position 14, folder -1) and leaves the empty folder. So today only the listing runs and no folder is made (an empty "DS" folder on HOME is worse
than none). Open: the field that really holds a title's membership (3dbrew was unreachable, 403; a folder made on HOME's own touch screen, then a diff of both files, will show it). `tests/forwarders-vm.sh` checks the listing and
leaves the folder check off until then.


Older consoles (mode `retro`): one tile per game in a folder per console, drawn icons and the `<storage>/art/<game id>/{icon.png,banner.png}` slot; see `docs/classic-consoles.md`.
