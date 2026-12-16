# Games index and install

Design: `docs//specs/2026-12-16-homes-and-games-design.md` (parts 6 and 1). Code: `games/`, hooked into `usbbridge/` and one boot service.

## Index (`games/index.py`, `games/library.py`)
- Scans `<storage>/games/{3ds,ds,dsi}/` (`/storage/eternalos` on the card; same layout as `sysbridge/firstboot.py` TREE and the Connect `games` root), recursive, regular
  non-symlink non-hidden files with a known extension (3ds: `3ds cci cxi app cia 3dsx`; ds, dsi: `nds dsi srl`).
- Written atomically to `<storage>/state/games.json` (schema 1; a corrupt or foreign file reads as empty and the next scan rebuilds it). Icons: `<storage>/state/games-icons/<id>.png`.
- **Id** = first 16 hex digits of sha256(`"eternalos-game-v1"` + size + sampled bytes): files up to 8 MiB whole, bigger ones by the first and last MiB and 32 evenly
  spaced 64 KiB blocks. Same content = same id, whatever the name or folder. Sampling is a cache key, never a safety check: nothing destructive trusts it
  (install verifies the full sha256 from disk). A file's id/title/icon are cached by (path, size, mtime) so a boot scan reads only new or changed files.
- Entry: `id, system, path (relative to games/, null once a 3DS game is installed and its file removed), size, mtime_ns, title, icon, homebrew, added, played, install`.
  Title and icon come from the file's own header: 3DS SMDH in the NCCH ExeFS, DS/DSi banner; the file name when there is none. A second file with the same content is
  listed under `dupes` and never touched.
- **Homebrew flag** (header heuristic, `games/fmt.py`): `.3dsx` always. 3DS `.3ds .cci .cxi .app .cia`: NCCH maker code empty or `00`, or product code not `CTR-…`, or title
  unique id in `0x0F8000-0x0FFFFF` (the dev/test range); a CIA with no readable NCCH is judged by its TMD title id. DS: maker code empty or `00`, or game code `####` or not four letters/digits.
  `.3dsx` files are indexed (`install.state: "unsupported"`) and never installed; a later forwarder part gives them tiles.
- `diff(old, new)` -> `{added, removed, changed}` (ids; timestamps don't count as changes). `Library.sync()` returns that plus `installed` and `errors`.
- **For parts 2-5**: read `games.json` (`games.index.load(path)` -> `{id: entry}`), or `Library(storage, azahar_user).games()`. `Library.mark_played(id)` stamps `played`.
  `system` tells which home lists it; `install.title_id` is the 3DS title for an installed 3DS game; `homebrew` and `icon` are for the tile. Sort for "recent" by `played` then `added`.

## When it runs
- Boot: `eternalos-games-sync.service` (root, before `kiosk.service`; `python3 -m games sync`; a failure never holds HOME back).
- After each Connect copy or delete in the `games` root: `usbbridge/files.py` calls `on_change`, `usbbridge/usbd.py` `GamesSync` runs a background sync (bursts coalesce).
- One lock (`state/games.lock`) serialises runs. The profile may set `games: {storage, azahar}`; the default storage is the parent of the `games` root.
- CLI: `python3 -m games [--storage D] [--azahar D] sync | list | remove ID` (cwd `/opt/eternalos`).

## 3DS install (`games/install.py`)
- **Entry point: our own writer of Azahar's on-disk install layout** (what Azahar's `CIAFile` writes; `azahar -i` boots the whole Qt GUI per file and never exits, see
  `NOTES.md`), so no Azahar start and no Azahar patch. Into `<azahar user>/sdmc/Nintendo 3DS/<0*32>/<0*32>/title/<hi>/<lo>/content/{00000000.tmd,<cid>.app}` and a ticket in
  `nand/dbs/ticket.db` (HOME lists a title only with a ticket). Installing while HOME runs: HOME reads the list at its start, so the tile shows after HOME restarts.
- `.cia`: its TMD, ticket and contents as they are. A decrypted cart image (`.3ds .cci`, or `.cxi .app`): partition 0 (the NCCH) is content 0 with a synthetic TMD (content sha256 recorded) and
  ticket. Only application titles (`00040000…`) are installed; system titles, sysmodules and the Settings applet are out of range. Encrypted content is refused (also at copy time by
  `usbbridge/gamecheck.py`); the file stays on the card and the index shows `install.reason`.
- Install stages in `<azahar user>/eternalos-staging/`, hashes while copying, swaps the content dir in, then **verifies from disk** (every content file's size and sha256, the TMD's
  title id, the ticket). A failed verify restores the previous install. A title id that exists but wasn't installed by the index is a `conflict` (kept) unless its content is byte-identical (then adopted).
- **Delete the source only after** the verify, and only if the file is still the one that was read (size, mtime, inode), is a regular non-symlink file inside `games/`, and the record verifies again at
  that moment. The index is saved (owning the title) before the delete, so a crash in between is finished by the next sync.
- **Saves** live in `title/<hi>/<lo>/data/`; install, reinstall and uninstall never touch them (D6). Running as root (the USB daemon), created paths are chowned to the Azahar tree's owner so Azahar can write saves.
- **Uninstall** (`Library.remove(id)`): only a title in the index's own install records, in the application range, whose content still matches what was installed; content and tickets go, `data/` stays. Anything else
  returns false and is left alone. An installed game has no file on the card, so it leaves through `remove(id)` (Settings > Storage or a Connect "installed" list is a later item); a source deleted before its
  install finished just leaves the index.
- Retries: a refused file (`encrypted`, `bad_file`, `unsupported_title`, `conflict`) is not retried until it changes; `incomplete`, `io`, `changed` retry on every sync.

## Tests
`tests/unit/test_games_install.py` (written first; destructive paths), `tests/unit/test_games_library.py` (index, formats, homebrew, sync, the Connect path end to end), `tests/games-vm.sh`
(VM, needs the image harness). Synthetic content only: `tests/guest/mkcart.py`, `tests/unit/ciahelp.py`.
