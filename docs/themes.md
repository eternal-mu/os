# Custom HOME themes (3DS) and Connect

Users add their own or community 3DS HOME themes from Connect. Nothing is downloaded or bundled by EternalOS, and no Nintendo files are
involved: the user brings `body_LZ.bin` (+ optional `bgm.bcstm`), we validate, keep a copy and write HOME's own theme cache. Code:
`themes/` (shared by sysbridge and the USB bridge, like `saves/`); tests: `tests/unit/test_themes_*.py`.

Sources (public only): 3dbrew [Home Menu](https://www.3dbrew.org/wiki/Home_Menu) (SaveData.dat, theme extdata, ThemeManage.bin) and
[Home Menu/Themes](https://www.3dbrew.org/wiki/Home_Menu/Themes) (body_LZ.bin); the open-source theme installer Anemone3DS (what it writes, a
format cross-check). Everything marked **(unverified)** has not been run on a device (no device work in this task).

## 1. How HOME stores a custom theme

A custom (non-DLC, non-built-in) theme is not an installed title: HOME reads a *cache* in its **theme extdata** (SD extdata, not NAND).

| Region | Theme extdata id | HOME extdata id (SaveData.dat) |
|---|---|---|
| JPN | `000002cc` | `00000082` |
| USA | `000002cd` | `0000008f` |
| EUR | `000002ce` | `00000098` |
| KOR | `000002cf` | `000000a9` |

AUS/CHN/TWN have no theme support (Anemone refuses; 3dbrew: themes only on USA/EUR/JPN, KOR by Anemone). Layout under the Azahar user dir
(ROCKNIX: `/storage/roms/3ds/azahar`, the same tree `saves/` backs up): `sdmc/Nintendo 3DS/<id0>/<id1>/extdata/00000000/<extid>/user/<file>`.
`id0`/`id1` vary per console, so everything is found by glob (as `tools/home_layout.py` does for `SaveData.dat`). Azahar keeps extdata as plain
files in `user/` (no encryption, no hashed names).

Theme extdata `user/` files (sizes are enforced by HOME: a wrong size is an error at start):

| File | Size | Holds |
|---|---|---|
| `ThemeManage.bin` | 0x800 | management info, below |
| `BodyCache.bin` | 0x150000 | the active theme's `body_LZ.bin` (LZ11), at offset 0, zero padded; all zero when no theme |
| `BgmCache.bin` | 0x337000 | the active theme's `bgm.bcstm`, offset 0, zero padded |
| `BodyCache_rd.bin` | 0xD20000 (10 x 0x150000) | shuffle: body i at `0x150000 * i` |
| `BgmCache_00.bin` .. `_09.bin` | 0x337000 each | shuffle: BGM of slot i |

**ThemeManage.bin** (little-endian u32 unless noted): 0x08 body size, 0x0C BGM size (the payload lengths in the caches), 0x338..0x35F ten u32 body
sizes (shuffle slots), 0x360..0x387 ten u32 BGM sizes. 0x18..0x337 is an array of 100 theme entries (DLC membership); 0x10/0x14 are the stored
country/language (SpotPass maintenance). Anemone, which is proven on hardware, writes for any install: `0x00 = 1`, `0x04 = 0`, `0x10 = 0xFF`,
`0x14 = 1`, `0x18 = 0xFF`, `0x1C = 0x200` (a type-2 entry with index 0xFF), leaving the rest as it was; we do the same and never touch the rest.
Single install: sizes at 0x08/0x0C. Shuffle: 0x08 = 0x0C = 0 and the per-slot arrays, unused slots 0.

**SaveData.dat** (HOME's own SD extdata `<homeid>/user/SaveData.dat`, the same file `tools/home_layout.py` edits for tile positions; theme part):

| Offset | Size | Field |
|---|---|---|
| 0x13B8 | 8 | selected theme entry |
| 0x13C0 | 0x50 | ten shuffle theme entries |
| 0x1410 | 1 | position in the shuffle order |
| 0x1411 | 10 | shuffle order (indices into the entries) |
| 0x141B | 1 | shuffle enabled (0/1) |
| 0x141C | 10 | member -> cache slot |

Theme entry (8 bytes): `u32 index`, `u8 dlc selector`, `u8 type`, 2 unknown bytes. Type 0 default, 1 built-in, 2 DLC, **3 = cache (custom
theme), index 0xFF**, 5 shuffle. Single custom theme: selected = `{index 0xFF, type 3}`, shuffle entries zero, flag 0. Shuffle: selected zero,
entries `0..n-1` = `{index i, type 3}`, flag 1, bytes 0x1410..0x141A = `{0,1,2,...,9,0}`, 0x141C.. = `0..9` (Anemone's values; **(unverified)** for n < 10
how HOME skips the unused order entries). Shuffle needs 2..10 themes.

**Theme package** (what a user has; this is the theme's RomFS): `body_LZ.bin`, optional `bgm.bcstm`, optional `info.smdh` (0x36C0 bytes: title,
description, author, icon; used by the theme installers for the list), optional preview picture. `body_LZ.bin` is LZ11 (first byte 0x11, 24-bit
size) around the decompressed body: `u32 version = 1` at 0, **byte 5 = 1 enables the BGM**, u32 top draw type at 0xC (< 4), bottom at 0x20 (< 4, not 2),
enable words at 0x2C/0x34/0x3C/0x48 (< 2). Limits: body <= 0x150000 compressed, BGM <= 0x337000. When a BGM is shipped and the body's byte 5 is 0
the installer rewrites the body with byte 5 = 1 as an *uncompressed* LZ11 stream (a literal flag byte before every 8 bytes); we do the same.

## 2. DSi menu

The DSi Menu has no user themes (its look is fixed in the NAND's launcher; no supported theme mechanism). TWiLight Menu++ has its own themes
(`sd:/_nds/TWiLightMenu/...` folders: DSi, 3DS, R4, Wood, Saturn, ...), chosen in TWiLight's settings and distributed as folder packs; they are
TWiLight's, not ours. This feature is 3DS only; TWiLight theme management would be a separate verb if wanted.

## 3. Our setup

- **Library** (our own copy, the user's files, `/storage/eternalos/themes/<id>/`): `body_LZ.bin`, optional `bgm.bcstm`, `info.smdh`, `preview.png`, and
  `theme.json` `{v:1, id, name, author, description, body_size, bgm_size, sha256, added, preview}`. The id is a slug of the SMDH name or the package
  name (collisions get `-2`...). Install writes into a `.tmp-` dir and renames it, so a half install never shows in the list. Identical content
  installed twice answers `already: true`. At most 100 themes.
- **Active** = HOME's cache. It is a copy, so removing a theme from the library never changes what HOME shows. `themes.list` finds the active
  theme(s) by hashing the cache payload (`BodyCache.bin[:size]`, `BodyCache_rd.bin` slots) against `theme.json.sha256`; a theme not in the library
  (picked in HOME, DLC, built-in) shows as `active.mode` `other`/`default` with no ids.
- **Writes to extdata** (activate, reset) only when Azahar is **not running** (HOME rewrites SaveData.dat at exit and would overwrite us):
  `busy` otherwise. Every file is written to `<name>.new` in the same directory first (a full card fails here, before anything changed), then
  moved over in the order caches -> `ThemeManage.bin` -> `SaveData.dat` (the commit point). Only the files above are written, and only the fields
  above inside `ThemeManage.bin` / `SaveData.dat`; every other extdata (HOME's grid, saves, other titles) is never opened. `SaveData.dat` is
  patched in place (all other bytes kept); if it is not there (HOME never started) the answer is `no_home`; if the theme extdata is missing,
  `no_theme_extdata` (we do not fabricate an extdata; HOME creates it at its first start **(unverified under Azahar)**).
- **Staging.** Connect PUTs the package into the `transfer` root, either a folder `themes-in/<name>/{body_LZ.bin,...}` or one `<name>.zip` (any
  name `[A-Za-z0-9._ -]`, entries matched case-insensitively at the zip's top level or one folder down), then calls `themes.install {path}` (relative to
  the transfer dir, no `..`). The client DELETEs the staged package afterwards (the module never deletes outside the library).

**Applying a theme now.** HOME reads its theme cache once, at its start, and the cache may only be written while Azahar is stopped, so a theme
chosen while HOME runs used to be refused (`busy`) until the system was stopped. `themes.apply` (below) decides from what runs (`themes/apply.py`):

| Running | Answer | What the user sees |
|---|---|---|
| 3DS HOME, idle | without `confirm`: `{needs_confirm, action:"restart_home", message:"Apply now? HOME restarts."}`, nothing changes; with `confirm: true`: `{restarting:true}` | HOME restarts behind the usual system logo (`eternalos-mode 3ds`, the stop and start Switch System uses) and comes back with the theme; the files are written by `themes.apply_pending` between the stop and the start (`modes/common/modelib.py` `theme_sync`) |
| A game or 3DS app (also an unknown state) | `game_running`, "Close your game or app first, then apply the theme." | nothing changes |
| DS, DSi, TWiLight | `{applied:true, restarting:false}`, written at once (Azahar is not running) | nothing restarts; 3DS HOME shows the theme the next time it starts |

A restart request that never reaches its stop (another switch is running, the call is refused) is dropped after 120 s; a failed write (theme removed
in between, HOME never started) never stops HOME from starting: the outcome is only in the `apply_pending` reply.
Settings has no HOME-theme page (its Appearance row is dark or light for Settings and the overlay and already restyles open applets within about a second);
choosing a HOME theme is a Connect action, and Connect asks "Apply now? HOME restarts." from the `needs_confirm` answer.

## 4. API (`themes.*`; sysbridge commands and the USB bridge's THEMES verb 0x1F, same JSON)

| cmd | request | reply |
|---|---|---|
| `themes.list` | | `{ready, reason?, themes:[{id, name, author, description, body_size, bgm_size, has_bgm, has_preview, added, active}], active:{mode:"default"\|"single"\|"shuffle"\|"other", ids:[...]}, limits:{max_themes:100, shuffle_max:10, body_max, bgm_max}, free_bytes}`; `ready:false` + `reason` `no_home`/`no_theme_extdata`/`busy`: the library still lists, activate/reset will fail |
| `themes.install` | `{path, activate?: bool}` | `{id, name, already, warnings:[...], activated}`; `activate` = `themes.activate {ids:[id]}` after (its failure leaves the install done and reports `activate_error`) |
| `themes.activate` | `{ids:[id]}` 1 id = single, 2..10 = shuffle | `{mode, ids}` |
| `themes.reset` | | `{mode:"default"}`: HOME's default theme (selection zero, caches zero, sizes zero) |
| `themes.apply` | `{ids:[id]} \| {reset:true}`, `confirm?: bool` | see "Applying a theme now": `{needs_confirm, action, message}` \| `{restarting:true}` \| `{applied:true, restarting:false, mode, ids}`; error `game_running`. Sysbridge only (the USB bridge answers `bad_request`) |
| `themes.apply_pending` | | `{applied:bool, error?}`: run by `eternalos-mode` while the system is stopped; one shot |
| `themes.remove` | `{id}` | `{removed:id, was_active}` library only |
| `themes.preview` | `{id}` | `{root:"transfer", path:"theme-preview.png", size}` (the client GETs and DELETEs it) |

Errors (USB: `BAD_REQUEST`/`NOT_FOUND`/`NO_SPACE`/`BAD_STATE`/`IO` with message `<code>: <detail>`): `bad_request`, `not_found`,
`bad_package` (detail `missing_body`, `bad_body`, `body_too_big`, `bad_bgm`, `bgm_too_big`, `bad_archive`, `too_big`), `library_full`, `no_space`,
`busy`, `game_running`, `no_home`, `no_theme_extdata`, `io`.

## 5. Connect screens (for the teammate)

**Built** (Connect `src/scripts/os/themes.ts`, `src/lib/os/themes.ts`; the same page over WebUSB and in `connect/`, served by the device): the five screens below, shown only when INFO says `themes: true`. A package whose folder or `.zip` name has characters outside `[A-Za-z0-9._ -]` is staged under a cleaned name. Shuffle needs 2 to 10 ticked themes; a `ready:false` reason is a notice, the Use, shuffle and default actions are off, add and remove still work. Preview pages: `?fake=usb&themes=busy|no_home|no_theme_extdata`.

1. **Themes** list: rows from `themes.list` (name, author, size, a tick on `active`); header shows `active.mode`; if `ready:false` a notice with `reason`
   (`busy`: "close the 3DS system first"; `no_home`: "start 3DS HOME once").
2. **Add theme**: pick a folder or `.zip` -> PUT into `transfer` (`themes-in/<name>/<file>` or `<name>.zip`) -> `themes.install {path, activate:false}` -> DELETE the staged
   package. Show `warnings` and map `bad_package` details to messages.
3. **Set active**: row action -> `themes.activate {ids:[id]}`; a multi-select of 2..10 -> shuffle. "Back to the default theme" -> `themes.reset`.
4. **Remove**: confirm -> `themes.remove {id}` ("HOME keeps showing it until another theme is picked").
5. Row preview: `themes.preview {id}` -> GET `transfer/theme-preview.png` -> DELETE.

## 6. Applet colours (not HOME themes)

The Settings applets (3DS, DS, DSi) and the Games cart follow the system's dark/light setting, `ui.appearance`, not a HOME theme. Their one palette is
`settings-app/shared/palette.h`; see "Layout, theme and checks" in `docs/settings-app.md` for the contrast bar and how an open applet picks up a change.
