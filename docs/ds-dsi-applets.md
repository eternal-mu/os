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

### DSi mode: a title in the user's NAND (proven: listed, launch refused), so the same direct boot
**Decision:** no DSi Menu icon. Ship with direct boot (Plan B); the DSi applet is a launcher/overlay entry only.
- **Spike D3 result (run on melonDS `068ef39`, real DSi firmware and a copy of a user NAND, headless, 2026-12-16):** an unsigned
  homebrew (BlocksDS, DSi-only unit code, title category 00030004) imported with melonDS' own `NANDMount::ImportTitle`
  (`DSi_NAND.cpp:1122`; it writes the dummy-signature ticket, as read from source) **is listed** on the DSi Menu with its own
  banner icon and name (a control run on the same NAND without the import shows no such tile), **but launching it is refused**:
  the Menu goes to its black "An error has occurred" screen and stays there. Repeated with the correct content SHA-1 in the
  TMD: same result, so it is not a missing TMD hash. Only the TMD signature and ticket remain, which we cannot supply
  without Nintendo keys. Screenshots stay private; recipe in `settings-app/nds/spike/`.
- Caveat: the Menu's exact check was not isolated (signature vs. another header field); either way it needs a Nintendo-signed
  title, so the decision holds. The only other route this doc names (the cart tile) was ruled out as the same blocker.
- Not done: patching the DSi Menu or replacing any Nintendo file (both modify Nintendo files, so out of bounds).
- Plan B (chosen): same as DS mode, the launcher and the overlay boot the applet with `Emu.ConsoleType=1`,
  `Emu.DirectBoot=true` as a DSi-mode `.nds` (16 MB, `sd:/`). Close returns to the DSi Menu by relaunching melonDS on the NAND.
- Not done either way: patching the DSi Menu, or installing a launcher replacement in the NAND (both modify Nintendo files).
- Ruled out: the DSi Menu's cart tile (a DS-mode homebrew cart in a DSi needs a whitelist/signature pass the DSi applies to
  carts; same blocker as Plan A).

## 2. Pages (both modes; Settings never repeats what the system's own Settings has)

| Page | Rows | sysbridge (existing unless **new**) |
|---|---|---|
| Display | Upper Screen, Lower Screen (Original/Fill/Integer of 256x192), 3D Resolution (Auto/1x-4x), Filter (Nearest/Smooth), Appearance (Dark/Light) | `screen.top.mode`, `screen.bottom.mode`, `gfx.resolution`, **`gfx.filter`**, `ui.appearance` |
| Audio | Sound Quality (None/Linear/Cosine/Cubic), Microphone (Device mic/Blow/Off) | **`audio.interp`**, `audio.mic` widened from bool to **`device|blow|off`** (or a new **`audio.mic.input`** to keep `audio.mic` bool) |
| Controls | Overlay on/off, Overlay Hotkey, Fast Forward Key, Fast Forward Speed | `overlay.enabled`, `overlay.hotkey`, **`ff.key`**, **`ff.speed`** (also needed by the 3DS mockup's game options), `profile.reserved_keys` |
| RetroAchievements (rows at the end of Controls) | Account (status line), Sign in, Sign out, Achievements on/off (no hardcore row: softcore only) | melonDS mailbox `ra.status/login/logout` (answered by melonDS itself, never forwarded: the password must not reach sysbridge), **`ra.enabled`**, **`ra.hardcore`** (`docs/retroachievements.md`). Sign in needs the applet's text prompt, which the DS applet does not have yet |
| Updates | Check, Channel, Automatic Updates, What's New, Roll Back | `ota.status/check/apply/rollback/channel/auto` |
| Switch System | Switch to each other system (DS: 3DS, DSi; DSi: 3DS, DS), confirm "Save your game first" | **`mode.current`**, **`mode.switch {mode}`** (session stops melonDS gracefully, writes the next config, relaunches; `ds-dsi-integration.md` 5) |
| Report a Problem | Collect Logs, Where Is My Report? | `report.collect` (melonDS log + `melonDS.toml` added, row 16 of the integration map) |
| Developer | SSH over USB / Wi-Fi, USB Debugging (adb), Addresses, Show Password, New Password | `dev.*` |
| About | EternalOS Version, System (DS/DSi), System Files (yours / built-in), Open-source licences | `about.get` (+ **`files`** field: which BIOS/firmware/NAND set is in use, roles only), `about.licences` (the generated list, docs/licences.md) |

Left out on purpose: nickname, birthday, colour, language, touch calibration, alarm, Wi-Fi connections, parental controls (the
DS firmware settings and DSi System Settings own them; the guest-state writer syncs the shared fields at switch, integration map
2.1/2.2). Volume and brightness stay in the quick overlay as on 3DS (DSi has its own brightness: see open question 2).
"Overlay" and "Internal Resolution" from the 3DS home are folded into Controls and Display to fit eight tiles on a 256x192 screen.

New keys and commands are additive (no `api` bump), and go through `sysbridge/schema.py` so `pages_gen.c` picks them up.
The 3DS applet hides Switch System until modes land; then the same page appears there too.

## 3. Look and feel per mode

- **DS:** stylus-first. Home: 2x4 grid of large buttons on the lower screen; upper screen shows the hero, then the focused
  item's description. Lists: big pills, five visible, ▲/▼ stylus arrows for longer lists. One bar at the bottom: Back, or
  Cancel | OK on choices. D-pad and A/B work too.
- **DSi:** DSi Menu feel. Home: a horizontal strip of rounded icons with the focused one centred and larger, its name below, a
  scroll bar under it; tap a side icon to scroll it to the centre, tap the centre to open; D-pad/L/R scroll. Lists: flat rows
  with a right-hand scroll bar. Bottom bar Close | Open on home.
- Both: Dark/Light from `ui.appearance` (one key across all three systems), Lucide-based icon set from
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
  `about.get` gains `system`, `files`. `modelib` maps them to melonDS (`Screen.Filter`, `Audio.Interpolation`, `Mic.InputType`, per-window aspect/integer scaling).
- Launch: `eternalos-mode applet` (also sysbridge `applet.open`, and the melonDS overlay's new "Settings" row) = `eternalos-mode <mode> --game <applet>`, `Emu.DirectBoot=true`.
  Close/B on the home page = `mode.switch` to the same mode with no game: the system's own menu comes back. There is no separate DS/DSi "launcher" screen in the
  repo yet; the overlay row and `eternalos-mode applet` are the entries.
- Installed read-only at `/usr/share/eternalos/applets/` when `image/build-system.sh` gets `APPLETS_DIR=`.
- Tests: `tests/settings-app/nds/run.sh` (UI against a real sysbridge, every store key round-tripped, screenshots in both themes), `tests/melonds/run.sh`
  (guest transport against the host mailbox), `tests/unit/test_ds_applet.py`, `modes/tests`, `settings-app/nds/run-melonds.sh` (applet in melonDS, FreeBIOS),
  `tests/ds-dsi-applets.sh` (VM: same thing with the image's sysbridge).
- Left out / differs from section 2: no battery or signal icon in the status line (the applet cannot read them); no per-option descriptions on choice pages
  (the row's help shows); "What's New" shows the changelog from the last update check; no press-flash animation; the glow on the focused control.
