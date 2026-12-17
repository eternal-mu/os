# DS and DSi settings applets: placement, pages, build plan

Checklist row 6 of `docs/release-rgds.md`. Kyle 2026-12-15: DS and DSi modes ship in the RG DS beta "with their own settings
applets". The 3DS applet (`docs/settings-app.md`, `mockups/settings`) is the reference; this doc is the DS/DSi twin. Background on
melonDS hooks, transport and slices: `docs/ds-dsi-integration.md` (sections 4, 5, 8).

Mockups: `mockups/ds-settings/`, `mockups/dsi-settings/` (one page each, 256x192 per screen, Dark/Light), shared engine
`mockups/ds-shared/dsx.js` + `dsx.css` on top of the `mockups/eternalos-shared` tokens and icons. Click-through:
`cd mockups && npm i && node ds-shared/test.mjs [--shots]` (56 checks, both modes; `--shots` rewrites `*/shots/*.png`).

## 1. Where each applet lives

Both are the same `.nds` binary family built from `settings-app/shared/` (C99) with BlocksDS; only the entry point differs.

### DS mode: a virtual cartridge, booted by our launcher
A DS has no menu that launches homebrew: the firmware boot menu only offers the cartridge, the GBA slot and its own settings.
**Decision:** the applet is a DS `.nds` our launcher boots as a cartridge. "Settings" in the EternalOS launcher (and the
overlay's Settings row) starts melonDS with the applet as the cart and `Emu.DirectBoot=true`, so it opens straight away like
the 3DS applet does from HOME. Closing it (B on the home page, "Close") exits to the EternalOS launcher.
- Why: it is the only native entry a DS has (software comes from the cart slot); no firmware is touched; the DS firmware
  never verifies a cart signature, so an unsigned cart is fine (melonDS encrypts the secure area for non-direct boot).
- Fallback / option: with `Emu.DirectBoot=false` the user's own firmware menu shows the applet as the cart tile with our
  banner and name, and the user taps it. Same binary; we only pick the flag. Kept as an option, not the default, because it
  adds the firmware's boot screen to every open.

### DSi mode: a DSi Menu tile, launched by our melonDS hook (built 2026-12-16, `eternalos-dsi-launch-hook`)
**Decision:** the DSi applet is a tile on the user's own DSi Menu, in EternalOS' working copy of their NAND. Tapping START on it
boots the applet. The launcher/overlay entry (`eternalos-mode applet`, direct boot) stays as the second way in. DS/DSi games can
use the same route later.
- **Spike D3 (2026-12-16):** an unsigned DSiWare title imported with melonDS' `NANDMount::ImportTitle` is listed on the Menu
  (its own icon and name) but START on it gives "An error has occurred", with the right content SHA-1 in the TMD too. Recipe:
  `settings-app/nds/spike/`.
- **Where the Menu refuses it** (traced on melonDS `068ef39`, the user's DSi firmware and NAND copy, headless, ARM9 traces in a
  private scratch build; addresses are ARM9 RAM addresses of that DSi Menu, no Nintendo code or bytes copied):
  - It refuses **before any launch request**: no launch parameter block is written and no system reset happens. A stock
    launch has no reset either (the Menu loads the title itself), but it calls the BIOS RSA routine (SWI 0x20/0x22) on the
    title's header right after START. The unsigned title never gets that far.
  - On START the Menu re-reads the title's `title.tmd` and the first 4 KiB of its `.app` (melonDS NAND block log). It never
    reads the ticket. Its launch routine (`0x02683a20`, called via `0x026839fc` with the title ID) runs an asynchronous
    launch-prep job, waits for it, reads back an error flag and code (`0x026a34a4` / `0x026a34c4` return 1 / `0x2100`), logs
    the title ID and returns. The caller, the launch scene's update (`0x02683eac`), treats any return as failure and calls the
    Menu's panic routine at `0x02683f48` (code 0x32). That is the fatal error screen.
  - So the failing check is inside the launch-prep job, after it reads the TMD and the header and before the header RSA. The
    likely cause is the TMD's (or header's) signature check in the Menu's own code. The exact instruction was not isolated:
    the route below does not need it.
- **Route: intercept the launch attempt, not answer the check.** There is no launch request to intercept, and faking a check
  would mean hooking the Menu's code by address (tied to one Menu version, and skipped by melonDS' JIT). Instead melonDS
  watches the NAND blocks the console reads (`DSi_SDHost::NANDReadHook`, patch 0004). These are the same on every Menu
  version and the JIT cannot skip them. When the Menu reads a EternalOS title's TMD and its `.app` header within 3 s, and no
  other title's TMD in that window (building the list reads every title's TMD in one burst), melonDS direct-boots the
  `.nds` that title maps to (`melonds/eternalos/dsi_launch.cpp`, the same direct boot `eternalos-mode` uses). The reads come right
  after START, about 1.5 s before the Menu's panic, so the error screen does not appear.
- **Scoped, never global:** a title triggers only if its ID is in the EternalOS range (category `00030004`, game code `ZD??`),
  the map file has an entry for it, and the content SHA-1 in its TMD on the NAND, the map entry and the `.nds` file all
  match (checked when the console starts). Any other unsigned or altered title gets the stock refusal, and so does a EternalOS
  title whose `.nds` was changed. Off switch: melonDS config `EternalOS.DsiLaunchHook` (default `true`).
- **Importer:** `tools/dsi-import add <app.nds> --code ZDxx --name NAME | remove ZDxx | list`. It writes only EternalOS' working
  copy `/storage/eternalos/state/dsi/nand.bin`, created from `system/dsi/nand.bin` on first use; the user's own NAND is never
  written. It stores the tile copy (the `.nds` with its header's title ID set to `00030004-ZDxx`, header CRC fixed) under
  `state/dsi/titles/` and the map `state/dsi/eternalos-titles.tsv` (title, SHA-1, path, name) next to the NAND, which is where
  the hook looks. The NAND edits run as `melonDS --eternalos-dsi-nand <list|import|remove>` (melonDS' own NAND code, in our
  build). Re-running is idempotent. Codes outside `ZD??`, a missing or empty NAND, and the user's own NAND are refused
  before anything is written (`tests/unit/test_dsi_import.py`, 13 tests). The applet's code is `ZDSA`.
- **Proof (headless, Mac, 2026-12-16; screenshots private):** (a) EternalOS Settings tile -> the applet runs: pass, on screen
  0.8-1.7 s after START (screenshots every 0.5 s: black at 0.8 s, applet at 1.7 s);
  (c) a non-EternalOS unsigned title on the same NAND, hook armed -> stock error: pass; (d) `EternalOS.DsiLaunchHook=false` ->
  the Settings tile gets the stock error again: pass. (b) a homebrew test game as a tile: not run. `tests/guest/mkhomebrew.py` now has a `dsi`
  option (unit code 3, 4 KiB header, banner), which a Menu tile needs; the run is what is left.
- **Working copy in DSi mode (built 2026-12-16, `eternalos-dsi-workcopy`):** `eternalos-mode dsi` (and every switch into DSi, HOME,
  Close) points melonDS's `DSi.NANDPath` at `/storage/eternalos/state/dsi/nand.bin`, never at `system/dsi/nand.bin`
  (`modes/common/workcopy.py`, `modes.json` `dsi.workcopy` and `dsi.tiles`). It runs after the old system stops and before the config is
  written (`Controller.prepare`):
  - missing or empty user NAND: refused before anything is written, DSi stays off (`homes.status` still decides on `system/dsi/nand.bin`);
  - first start: copy the user's NAND to the working copy, then `dsi-import add` for each tile whose `.nds` is installed: the Settings
    applet (`ZDSA`) and the Games cart (`ZDGC`, the DSi build's tile; skipped when the image has no cart);
  - later starts: nothing runs. `state/dsi/eternalos-import.json` records the SHA-1 of each imported `.nds` and the user NAND's size and
    mtime at copy time. A tile whose `.nds` changed (an OTA) is imported again alone; an importer failure is logged and retried at the next
    start, and the copy is still used;
  - the user's NAND changed since the copy (replaced from Connect): the copy is made again and the old one kept once as `nand.bin.prev`
    (what melonDS saved inside it, such as DSiWare saves, is in the `.prev` only). The check compares the recorded size and mtime, not the
    copy's mtime against the file's, because the RG DS has no RTC and its clock can be behind a file made on a PC. With no record yet
    (a copy made by `dsi-import` by hand), a copy older than the user's file by mtime counts as stale;
  - the user's NAND is only read (unit tests hash it and compare its mtime before and after each case: `modes/tests/test_workcopy.py`).
- **Limits:** the tile opens the applet, and the applet's Close goes back to the Menu by relaunching melonDS on the working copy, as
  for direct boot. Not run on a device: the whole path above is unit-tested with a fake importer; the copy-then-import chain with the
  real melonDS NAND code is the Mac headless run of section 1 (cases a, c, d) done by hand before this change, not re-run with `eternalos-mode`
  driving it. The image installs `tools/dsi_import.py` to `/opt/eternalos/tools/` (`image/build-system.sh`), unbuilt. The copy is 240 MB on
  the card (a second one while `.prev` exists). Case (b), a homebrew test title as a tile (`tests/guest/mkhomebrew.py out.nds dsi`):
  the title is built and unit-tested to be accepted by the importer, but the headless Menu run was not done (no melonDS build with
  patch 0004 on the Mac that built this: its build outputs had been cleared, and the Docker rebuild plus the screenshot driver were outside the time limit).
  If a Menu version read another
  title's TMD during a launch, the tile would get the stock error. Not tested: whether System Settings' Data
  Management, when it shows this one title, reads its TMD and `.app` header with no other title's TMD. If it does, that
  view would boot the applet. Title count: the 16 DSiWare titles on this NAND plus our two are all listed. No limit was
  reached, and none was probed beyond that.
- Ruled out: the DSi Menu's cart tile (a DS-mode homebrew cart in a DSi needs a whitelist/signature pass), and patching the
  Menu or any Nintendo file.

## 2. Pages (both modes; Settings never repeats what the system's own Settings has)

| Page | Rows | sysbridge (existing unless **new**) |
|---|---|---|
| Display | Upper Screen, Lower Screen (Fit/Fill/Matched), Integer scale, 3D Resolution (Auto/1x-4x), Filter (Nearest/Smooth), Appearance (Dark/Light) | `screen.top.mode`, `screen.bottom.mode`, `screen.integer`, `gfx.resolution`, **`gfx.filter`**, `ui.appearance` |
| Audio | Sound Quality (None/Linear/Cosine/Cubic), Microphone (Device mic/Blow/Off) | **`audio.interp`**, `audio.mic` widened from bool to **`device|blow|off`** (or a new **`audio.mic.input`** to keep `audio.mic` bool) |
| Controls | Overlay on/off, Overlay Hotkey, Fast Forward Key, Fast Forward Speed | `overlay.enabled`, `overlay.hotkey`, **`ff.key`**, **`ff.speed`** (also needed by the 3DS mockup's game options), `profile.reserved_keys` |
| RetroAchievements (rows at the end of Controls) | Account (status line), Sign in, Sign out, Achievements on/off (no hardcore row: softcore only) | melonDS mailbox `ra.status/login/logout` (answered by melonDS itself, never forwarded: the password must not reach sysbridge), **`ra.enabled`**, **`ra.hardcore`** (`docs/retroachievements.md`). Sign in needs the applet's text prompt, which the DS applet does not have yet. The 3DS applet has the same rows at the end of its Overlay page, answered by sysbridge (`docs/retroachievements.md`) |
| Updates | Check for updates, Install update, Update channel, Automatic updates, What's new, Roll back | `ota.status/check/rollback/channel/auto`, `update.start/status/reboot` |
| Switch System | Switch to each other system (DS: 3DS, DSi; DSi: 3DS, DS), confirm "Save your game first" | **`mode.current`**, **`mode.switch {mode}`** (session stops melonDS gracefully, writes the next config, relaunches; `ds-dsi-integration.md` 5) |
| Report a Problem | Collect Logs, Where Is My Report? | `report.collect` (melonDS log + `melonDS.toml` added, row 16 of the integration map) |
| Developer | SSH over USB / Wi-Fi, USB Debugging (adb), Addresses, Show Password, New Password | `dev.*` |
| About | EternalOS Version, System (DS/DSi), System Files (yours / built-in), Open-source licences | `about.get` (+ **`files`** field: which BIOS/firmware/NAND set is in use, roles only), `about.licences` (the generated list, docs/licences.md) |

Left out on purpose: nickname, birthday, colour, language, touch calibration, alarm, Wi-Fi connections, parental controls (the
DS firmware settings and DSi System Settings own them; the guest-state writer syncs the shared fields at switch, integration map
2.1/2.2). Volume and brightness stay in the quick overlay as on 3DS (DSi has its own brightness: see open question 2).
"Overlay" and "Internal Resolution" from the 3DS home are folded into Controls and Display to fit eight tiles on a 256x192 screen.

New keys and commands are additive (no `api` bump), and go through `sysbridge/schema.py` so `pages_gen.c` picks them up.
The 3DS applet has the same page: a last row of About ("Switch System", not a new tile: the home stays at seven) opens it. It is schema rows (`switch` page of `sysbridge/schema.py`, one `mode.switch {mode}` row per home), lists every home but the running one (`mode.current`), greys a home `homes.status` says is off with "Add its files in Connect", and asks "Save your game first" before it sends the switch. The 3DS apps home and TWiLight have no Settings app: they switch from the quick overlay (docs/overlay.md, "Switch system").

## 3. Look and feel per mode

- **DS:** stylus-first. Home: 2x4 grid of large buttons on the lower screen; upper screen shows the hero, then the focused
  item's description. Lists: big pills, five visible, ▲/▼ stylus arrows for longer lists. One bar at the bottom: Back, or
  Cancel | OK on choices. D-pad and A/B work too.
- **DSi:** DSi Menu feel. Home: a horizontal strip of rounded icons with the focused one centred and larger, its name below, a
  scroll bar under it; tap a side icon to scroll it to the centre, tap the centre to open; D-pad/L/R scroll. Lists: flat rows
  with a right-hand scroll bar. Bottom bar Close | Open on home.
- Both: EternalOS Dark/Light from `ui.appearance` (one key across all three systems; colours in `settings-app/shared/palette.h`, contrast-tested; re-read about
  once a second, so a change made elsewhere restyles an open applet), Lucide-based icon set from
  `eternalos-shared`, Fold on the hero. Status line shows the system name.

## 4. Build targets

| | DS | DSi |
|---|---|---|
| Toolchain | BlocksDS (libnds), pinned release, Docker image like `settings-app/3ds/Dockerfile` | same |
| Output | `eternalos-settings-ds.nds`, DS-mode header, banner icon (our mark) + name | `eternalos-settings-dsi.nds`, DSi-mode header (TWL, 16 MB, `sd:/`); for Plan A also a `.tmd` + title ID in the homebrew range |
| Shared | `settings-app/shared/*` unchanged | same |
| Platform layer | `settings-app/nds/source/main.c` (screens, touch, keys, keyboard for prompts), `transport_melonds.c` (mailbox) | same sources, `#ifdef` only where TWL differs |
| Host side | melonDS patch: mailbox reader at VBlank -> sysbridge socket on a worker thread (`ds-dsi-integration.md` 4.4 A) | same |
| Installed | read-only in the image (`/usr/share/eternalos/applets/`) | same, plus NAND import if Plan A wins |

## 5. Open questions for Kyle

**maintainer decisions 2026-12-15 (Kyle away; standing rules applied, Kyle may override):**
1. The DSi Menu spike runs in the VM with a private copy of Kyle's NAND (his own files, private paths only, never in the repo or a shot name); it is the first step of the build spec.
2. Overlay brightness stays in every mode as the quick in-game control; in DSi mode it and the DSi's own brightness drive the same backlight value, so they never disagree. The applets never repeat the system setting.
3. Fast-forward key and speed apply to all three systems (parity), one shared setting.


1. DSi Menu icon: OK to spend one spike run with your NAND (VM, copy of the image) to confirm the title is refused? If
   refused, the DSi applet opens from the launcher and the overlay only.
2. DSi brightness: the DSi has its own brightness setting; the overlay also has one. Keep ours only (hide the guest one is not
   possible), or drop ours in DSi mode?
3. Fast forward key/speed are new store keys; they also cover the 3DS mockup's game options. OK to add them for all modes?

## 6. Build spec (ready to dispatch, after D1/D2 and the D4 mailbox patch exist)

> **eternalos-ds-dsi-applet-build** ( high, feature branch on `epic/ds-dsi`, ~3-4 runs). Read `docs/ds-dsi-applets.md` and
> `docs/settings-app.md` "Layers". Build `settings-app/nds/` with BlocksDS (pinned, Docker) producing the DS and DSi `.nds`
> from `settings-app/shared/` unchanged plus `main.c` and `transport_melonds.c` (mailbox, 4.4 A). Implement the look in
> `mockups/ds-settings` / `mockups/dsi-settings` (both themes, all pages in section 2; layout numbers from `mockups/ds-shared/dsx.js`).
> Add the new keys/commands in section 2 to `sysbridge/schema.py` + `sysbridge` with tests, regenerate `pages_gen.c`.
> Wire "Settings" in the DS/DSi launcher and the overlay row to boot the applet (`Emu.DirectBoot=true`). Host unit test of the
> mailbox codec; VM check: each page round-trips a value through sysbridge in both modes (melonDS headless, FreeBIOS, no
> Nintendo files). No game names, no Nintendo files in the repo; user files only from the private dir. No device runs.
> Separately, spike D3 (1 run, VM, Kyle's NAND copy): import the DSi applet as a title, record listed/launch result, update
> section 1.

## 7. Built (2026-12-16, `eternalos-ds-dsi-applet-build`)

`settings-app/nds/`: `build.sh` (pinned BlocksDS image) builds `eternalos-settings-ds.nds` and `eternalos-settings-dsi.nds` (DSi-only unit code) plus `-selftest`
variants (default unit code, so FreeBIOS on a DS console runs them). The shared page engine (`model.c`, `sbproto.c`) is staged unchanged; three additive
`sbm_choice_*` helpers were added to `model.c/h` for option pages (the 3DS applet does not use them, its 185 checks stay green). The DS table is
`DS_PAGES` in `sysbridge/schema.py` -> `source/pages_ds_gen.c` (`tools/gen-pages.py`; `pages_gen.c` for the 3DS is unchanged). Fonts and icons are
rasterised once into `source/assets_gen.h` (`tools/gen-nds-assets.py`: Inter, Lucide, Fold and About artwork).
- `source/gfx.c` software renderer (RGB555), `source/ui.c` screens/navigation/stylus per `mockups/ds-shared/dsx.js` (numbers copied), `source/main.c` libnds,
  `source/transport_melonds.c` the mailbox (guest half `melonds/eternalos/mailbox_guest.h`), `source/selftest.c`.
- New keys: `gfx.filter`, `audio.interp`, `audio.mic.input` (`audio.mic` stays the bool master), `ff.key`, `ff.speed`; commands `applet.open`, `report.last`;
  `about.get` gains `system`, `files`. `modelib` maps them to melonDS (`Screen.Filter`, `Audio.Interpolation`, `Mic.InputType`, per-window aspect/integer scaling, Matched picture size via patch 0006).
- Launch: `eternalos-mode applet` (also sysbridge `applet.open`, and the melonDS overlay's new "Settings" row) = `eternalos-mode <mode> --game <applet>`, `Emu.DirectBoot=true`.
  Close/B on the home page = `mode.switch` to the same mode with no game: the system's own menu comes back. There is no separate DS/DSi "launcher" screen in the
  repo yet; the overlay row and `eternalos-mode applet` are the entries.
- Installed read-only at `/usr/share/eternalos/applets/` when `image/build-system.sh` gets `APPLETS_DIR=`.
- Tests: `tests/settings-app/nds/run.sh` (UI against a real sysbridge, every store key round-tripped, screenshots in both themes), `tests/melonds/run.sh`
  (guest transport against the host mailbox), `tests/unit/test_ds_applet.py`, `modes/tests`, `settings-app/nds/run-melonds.sh` (applet in melonDS, FreeBIOS),
  `tests/ds-dsi-applets.sh` (VM: same thing with the image's sysbridge).
- Left out / differs from section 2: no battery or signal icon in the status line (the applet cannot read them); no per-option descriptions on choice pages
  (the row's help shows); "What's New" shows the changelog from the last update check; no press-flash animation; the glow on the focused control.
