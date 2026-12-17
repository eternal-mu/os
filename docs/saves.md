# Save backup, restore, export and import

An update must never cost a user a save (release checklist item 13). Code: `saves/` (`store.py` backups, `archive.py` zip export/import,
`api.py` the `saves.*` commands). Tests: `tests/unit/test_saves.py`, `test_saves_archive.py`, `test_saves_api.py`, `test_update_bridge.py` (`SavesTest`),
`installer/test/saves.test.mjs`. The destructive parts (prune, restore, import) were written test-first.

## What counts as a save
The device profile's `saves` block (`stage/overlay/etc/eternalos/device.json`, `devices/rgds/usb-bridge.json`): `backups_dir`, `transfer_dir` and
`roots` = `{id: {path, include: [glob...]}}`. Only files matching an include glob are read, copied or overwritten; `*` stays inside one path
component, `**` crosses them. Symlinks are never followed. Games, BIOS, firmware and states are not saves.

| root id | path (RG DS / VM) | include |
|---|---|---|
| `azahar` | `/storage/roms/3ds/azahar` / `/home/kiosk/.local/share/azahar-emu` | `sdmc/Nintendo 3DS/*/*/title/00040000/*/data/**` (game saves), `sdmc/Nintendo 3DS/*/*/extdata/**`, `nand/data/*/sysdata/**`, `nand/data/*/extdata/**`, `nand/*/title/*/*/data/**` |
| `saves` | `/storage/eternalos/saves` | `**` (melonDS DS/DSi `.sav` and NAND saves, `modes/common/modelib.py`) |

The root id is written into every backup and export zip, so it never changes again. Pre-release builds called it `eternalos-saves`: `store.ROOT_ALIASES` maps that name to `saves` when reading a zip or a backup (import, restore); nothing writes it any more.

The `nand/*` patterns are from Azahar's documented layout, not yet read off a device: check them on the RG DS. File names are title ids (the
folders they live in); nothing here writes a game name anywhere.

## Backups
`/storage/eternalos/backups/<UTC time>-<from version>/` (`20261216T123000Z-0.3.1`): `manifest.json` (`file` = `<root>/<path>`, `size`, `sha256`) and
`data/<root>/<path>`. Built in `<name>.partial`, every file fsynced and re-read against its hash, then renamed. A leftover `.partial` (power
loss) is never listed or restored and is removed after the next complete backup.
- **Space:** free space below 2x the saves' size means no backup is made (reason `no_space`, nothing pruned) and the update flow refuses (below).
- **Keep:** the newest 5 update backups, and apart from them the newest 3 safety copies (`before-restore`, `before-import`). Pruning runs only
  after the new backup is complete and verified. Only complete, readable backups are ever pruned: a damaged or foreign directory is left alone,
  and the one good backup is never removed because newer ones are damaged. Nothing is pruned when no backup was made (no saves, no room, error).
- One operation at a time across processes (`flock` on `backups/.lock`; the second gets `busy`).

## The update hook
`sysbridge/update_bridge.py` `UpdateBridge._backup_saves()`, called once in `_run` after the pre-checks (battery, space) and before `ota.apply`:
before anything is downloaded to the other slot or marked. No room -> `OtaError("saves_no_space", "<MB>")`, error `052-0942`, text "Free up N MB
so saves can be backed up first." (N = shortfall to 2x the saves, rounded up, at least 1). Any other backup failure -> `saves_backup_failed`
(`052-0943`): the update is not started. An empty save library lets the update proceed. Nintendo's System Update,
EternalOS Settings, and the legacy sysbridge `ota.apply` install command all go through this backup.

## Restore
`saves.restore {number|id}` (number 1 = newest listed): verify the backup (manifest and every hash; a corrupt one is refused) -> check every
destination (a symlink anywhere in the way refuses) -> keep the current saves in a verified `<time>-before-restore` backup (no room for that =
refuse) -> place each file atomically (`.restoring`, fsync, rename). Files the backup lacks stay. Restoring the `before-restore` backup undoes it.
Settings app, **Saves** (the last five rows of the About page in every applet, no home tile): Backups (date, version, size), Back up now, Restore backup (confirm, then the backup's number), Export to card,
Import from card. The 3DS app shows it as a last home tile (borrowing the Updates icon) and the DS/DSi applets after Updates; the DS home tiles
are now icon-left and 5 rows to fit nine.

## Export and import
Zip = `manifest.json` + one member per file named `<root>/<path>`. `saves.export {id?}` writes `transfer/saves-export.zip` atomically (current
saves, or backup `id`). `saves.import {path?}` takes `transfer/<path>` (default `saves-import.zip`) and checks, before touching anything: it is a
zip; the manifest parses and has format 1; every name is a plain path of a known root that matches that root's include globs (no `..`, no
absolute, no backslash, no NUL, nothing outside the save dirs); no link, special, encrypted or duplicate member; every member's size and sha256
match the manifest (reads are bounded by the declared size); nothing in the zip is unlisted. Then the current saves are backed up
(`before-import`; no room = refuse), then files are placed atomically. An invalid zip is deleted, a valid one is deleted after import.

- **USB bridge (Connect):** protocol v2 gained `SAVES` (0x19, JSON `{cmd:"saves.*", ...}`, `installer/PROTOCOL.md`) and a `transfer` root. Export: `saves.export`,
  then GET `transfer/saves-export.zip`, then DELETE it. Import: PUT `transfer/saves-import.zip` (overwrite), then `saves.import`. Client:
  `BridgeClient.exportSaves()` / `importSaves(file)` (`installer/site/lib/protocol.mjs`), panel `installer/site/lib/saves-panel.mjs`, page `installer/site/saves.html`.
- **Without WebUSB** (the manual steps the page lists): put the card's exFAT partition (`ETERNALOS`) in a reader. Export: Settings > About > Export to
  card, then copy `transfer/saves-export.zip` off. Import: copy a zip made by Export into `transfer/` as `saves-import.zip`, then Settings > About >
  Import from card. Backups are plain folders in `backups/` on the same partition (copy them out to keep them off the device).
- User saves leave the device only through the user's own export.

## Not covered
The real device (RG DS paths for nand/extdata, a real Chrome + cable run of the Connect page), the 3DS app's new home tile on a screen. The
Connect site proper (the `eternalos/` pages on eternal.mu) is not in this repo: `saves-panel.mjs` is the piece to drop into its device page.
