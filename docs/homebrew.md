# Free homebrew, alternative menus and the optional install step (research, 2026-12-16)

Follows the homes-and-games design (`docs//specs/2026-12-16-homes-and-games-design.md`). Research and run checks only: no product code
changed. Run scripts are in `tests/homebrew/` (Mac, private scratch; see "Reproduce").

## Answers in four lines
1. **Starter set: 9 titles** (5 3DS, 4 DS), all MIT/BSD/Apache/CC0/GPL, all run in our builds, about 45 MB together (table 1).
2. **3DS homebrew launcher as a fourth home: yes, with a small Azahar patch (about 150 lines, one new HLE service)**. Unpatched Azahar cannot chain-launch from it (table 3).
3. **TWiLight Menu++ as a fifth home: plausible, not proven.** It boots to its splash in melonDS DSi mode but did not reach its menu in 5 minutes headless; one more run needed.
4. **Install step: our own signed mirror, fetched by the Connect page, streamed over the existing USB pipe.** Upstream GitHub release assets cannot be fetched from a browser page (no CORS), verified.

## 1. Starter shortlist (run-checked)

Run check = one headless run on the Mac: 3DS in our `azahar-out/azahar` (Xvfb + Vulkan on llvmpipe, scratch user dir, no 3DS system files), DS in our
`melonds-out/melonDS` (Xvfb + software renderer, FreeBIOS direct boot). Scripted input (Start/A/B/arrows + one touch), screenshots at +8 s/+16 s (DS) or
+30 s/+45 s (3DS); "works" = title or menu drawn and the frames change after input. "Touch" is not separately proven (one tap only). Licences are the repo's SPDX
id from the GitHub API; **asset licences were read from README/CREDITS only, not audited file by file.**

| # | Title (source) | Sys | Author | Licence | Redistribute (free image + web installer) | Last release | Size | Needs | Run check |
|---|---|---|---|---|---|---|---|---|---|
| 1 | SuDokuL (github.com/Mode8fx/SuDokuL) | 3DS | Mode8fx | MIT | yes; keep licence text; third-party MOD music credited in README | v1.5, 2026-05-10 | 2.1 MB zip | nothing | **works** (title, input) |
| 2 | Blockamok Remix (Mode8fx/blockamok) | 3DS | Mode8fx | MIT | yes; keep licence text | v1.21, 2025-11-29 | 1.8 MB zip | nothing | **works** |
| 3 | Mars3DS (BotRandomness/Mars3DS) | 3DS | Bot Studio | MIT | yes | v1.0.0, 2024-01-05 | 0.7 MB | nothing | **works** (starfield shooter) |
| 4 | Super Haxagon (RedTopper/Super-Haxagon) | 3DS | AJ Walter | GPL-3.0 | yes; GPL: ship licence + source offer; font is CC-BY-SA 3.0 (credit it), sounds credited in CREDITS.md | 3.9.1, 2025-04-23 | 20 MB zip (22 MB .3dsx) | nothing | **works** (59 fps) |
| 5 | 2048 port (0rientd/2048-port-3ds) | 3DS | 0rientd | MIT | yes | v1.1.1, 2026-03-19 | 133 KB | nothing | **works** (tiles move on input) |
| 6 | 3DVier (Universal-Team/3DVier) | 3DS | Universal-Team | GPL-3.0 | yes, GPL duties | v0.1.0, 2020-05-17 | 0.9 MB | nothing | **works** (menu) |
| 7 | 3DZwei (SuperSaiyajinStackZ/3DZwei) | 3DS | Universal-Team | GPL-3.0 | yes, GPL duties | v0.2.0, 2020-07-26 | 1.1 MB | nothing | **works** (menu) |
| 8 | pong-3ds (AntonioND/pong-3ds) | 3DS | AntonioND | GPL-3.0 | yes, GPL duties; repo archived | v1.0.2, 2015-02-21 | 0.5 MB zip | nothing | **works** (2D/3D room menu) |
| 9 | Bottomless Block Barrage (TricksterGuy/bottomless-block-barrage) | 3DS | TricksterGuy | GPL-3.0 | yes, GPL duties; a clone of a console puzzle game's mechanics (name omitted), check comfort | v0.2.0, 2017-09-11 | 0.7 MB zip | nothing | **works** (title; Press Start) |
| 10 | Blimp Chicken DS (My-name-is-TJ/blimp-chicken-ds) | DS | TJ | CC0-1.0 | yes, no conditions; all art/sound original per README | 2026-07-12 (tag `NdsFile`) | 1.1 MB | optional SD for saves ("no SD - saves off" shown) | **works** (title + menu) |
| 11 | Traffic Escape DS (Warioware64/Traffic-Escape-DS) | DS/DSi | Warioware64 | Apache-2.0 | yes; keep licence/NOTICE | v1.2, 2026-02-16 | 18.8 MB | nothing | **works** (level select) |
| 12 | Parking Rampage (DesperateProgrammer/ParkingRampage) | DS | Tim Seidel | BSD-3-Clause | yes; keep notice | file in repo, push 2023-08-31 (no release tag) | 675 KB | nothing | **works** (title, menu) |
| 13 | Tic-Tac-DS (Jonatan6/Tic-Tac-DS) | DS | Jonatan | GPL-3.0 | yes, GPL duties | v3.1, 2021-03-07 | 156 KB | nothing | **works** (difficulty menu) |
| 14 | Gravity (Garhoogin/Gravity) | DS | Garhoogin | BSD-2-Clause | yes | v1.0.0.0, 2021-10-31 | 377 KB | ? | **fails**: white screens, no response, FreeBIOS and real BIOS |
| 15 | Box (Garhoogin/Box) | DS | Garhoogin | BSD-2-Clause | yes | v1.0.0.0, 2021-08-16 | 435 KB | ? | **fails**: same as Gravity |
| 16 | 3DEins (Universal-Team/3DEins) | 3DS | Universal-Team | GPL-3.0 | yes, GPL duties | v0.2.0, 2020-06-20 | 1.4 MB | nothing | **fails** in Azahar: "Undefined Instruction" exception in the game thread. Its DS build `DSEins.nds` also fails in DS mode: `fatInitDefault() failed` (needs an SD card) |
| 17 | 3dsdod (pyroticinsanity/3dsdod) | 3DS | pyroticinsanity | GPL-3.0 + the original author's written grant | yes with the grant file | 1.1, 2020-06-05 | 4 MB | nothing | **fails**: valid 3DSX header, but Azahar returns to its game list without a message (no log line) |
| 18 | word-guess clone (repo by Epicpkmn11; name omitted because it is a commercial title) | DS/DSi | Pk11 | GPL-3.0 | yes, GPL duties; **repo name carries a commercial title: skip unless Kyle says otherwise** | v3.2.3, 2026-06-10 | 955 KB | nothing | **works** (how-to screen) |

(Row 18 is listed for completeness only; ask me for the repo if wanted.)

Excluded without a run: source-only ports with no declared licence (the SkyLyrac Codeberg BlocksDS ports: no release asset, licence field empty);
fan clones and ports of commercial games or with third-party assets (not named here); engines, emulators and interpreters (EasyRPG, ScummVM-likes, Pico-8 players);
anything needing a modded console, system tools, or dump/decrypt tools (not researched or linked).

### Recommended starter set (9)
| Order | Title | Why |
|---|---|---|
| 3DS | SuDokuL, Blockamok Remix, Mars3DS, 2048 port | MIT, tiny (under 3 MB together), all run, 3 genres: puzzle, dodge, shooter, plus a classic |
| 3DS | Super Haxagon | the most polished 3DS title here; GPL-3 (source offer), 22 MB |
| 3DS | 3DVier | GPL-3, small, a touch-friendly menu, two-player |
| DS | Blimp Chicken DS | CC0 (no duties), polished, original assets |
| DS | Traffic Escape DS | Apache-2, 3D puzzle, 19 MB |
| DS | Parking Rampage | BSD-3, small, plays well on a touch screen |
Total about 45 MB. Dropped from the set: Tic-Tac-DS (trivial), Gravity, Box, 3DEins, 3dsdod (fail), the word-guess clone (name), bottomless-block-barrage (clone of a console game's mechanics).
Notes: Blimp Chicken wants an SD card for saves; **does our DS mode expose a DLDI/SD folder?** (melonDS has `DLDI.FolderSync`; see open questions.)
GPL titles need the licence text and a source offer shipped with the binary (we mirror the matching source tarball next to it). The Super Haxagon font needs a CC-BY-SA credit line.
Nothing in the set is a 3DS CIA: they are `.3dsx`, which is why the homebrew launcher home (section 2) matters; the install pipeline of D2 handles `.cia` only.

## 2. Alternative menus as switchable homes

How homes are switched today: `modes/modes.json` (one manifest entry per mode, `launch` command, `emulator`, `process`), `eternalos-mode` stops the emulator and starts the next
(logo transition), sysbridge `mode.switch {mode, game, origin}`; the 3DS mode is `eternalos-azahar dual`, which already boots an arbitrary file (`APP`, with a test-only `/run/eternalos-test/boot-file` override).

### 2.1 Homebrew launcher (hbmenu) as home 4: "3DS apps"

Source: `devkitPro/3ds-hbmenu`, v2.4.4 (2026-11-01), release zip 316 KB with `boot.3dsx`. **Licence: no licence file, but a written permission** in its README ("Contributing", read at tag `v2.4.4` = commit `5a0110a6e8f790c1b6a621e91ed6c733ebfcefd7`), quoted verbatim: "Feel free to use code from hbmenu for your own projects, so long as you give credit to its original authors." The condition is credit; the authors are listed in the README "Credits" and recorded with the permission in `licences/texts/hbmenu-permission.txt` (component `hbmenu` in `licences/components.toml`, shown in the settings app's licence list). We ship upstream's release `boot.3dsx` **unmodified**, so nothing is derived from it.

**Run check (unpatched Azahar): it starts and draws** ("the homebrew launcher v2.4.4", "No applications found" on an empty card), because its loader probe falls through to the old Ninjhax2 loader (`amInit` succeeds).
**Launching from it cannot work unpatched**, from its source (`source/launch.c`, `loaders/rosalina.c`, `loaders/hax2.c`): it tries the loader service `hb:ldr` first (`svcConnectToPort("hb:ldr")`, then two IPC calls: `SetTarget(path)` = cmd 0x0002 with a static buffer, `SetArgv(buf,size)` = cmd 0x0003, then it exits). Azahar has no `hb:ldr` named port, so it picks the Ninjhax2 path, which jumps through a bootloader stub that does not exist in Azahar. I did not run a launch: this is from reading the source.

**Route (a), Azahar patch (recommended, Kyle's lean).** Smallest clean patch, `azahar/patches/0008-hbldr.patch`:
| Piece | What | Lines |
|---|---|---|
| `core/hle/service/hbldr/hbldr.{h,cpp}` | HLE named port `hb:ldr` (as `ServiceFramework` installed with `InstallAsNamedPort`; `service.cpp:146` already does `kernel.AddNamedPort`): cmd 2 stores the target path, cmd 3 stores the argv blob and arms a pending chain; both reply `ResultSuccess` | ~110 |
| registration + CMake | init in `service.cpp`, two CMake lines | ~8 |
| exit hook | in `KernelSystem::TerminateProcess` (`hle/kernel/process.cpp:119`): if a chain is armed, `system.RequestReset(<sdmc path of target>)`; `Core::System::Reset()` already reloads from `m_chainloadpath` (`core.cpp:869`) and `APT HardwareResetAsync` already calls `RequestReset` from a service thread, so the mechanism is proven | ~20 |
| return to the launcher | remember the first 3DSX as `launcher`; when a chained app exits (`svcExitProcess`, which is how non-homebrew-ABI libctru apps end) `RequestReset(launcher)` | ~15 |
| path mapping | `sdmc:/3ds/x/x.3dsx` is root-relative to the SD; map onto the Azahar SDMC user dir | ~10 |
Total about 150 lines, one new service file. Work: one work step (patch + incremental ccache build, ~5 min, cold ~12 min per `docs/mac.md`; test with `tests/homebrew/run-3dsx.sh` plus a fixture `sdmc/3ds/<app>/<app>.3dsx`, tap the entry, expect the app's first frame).
**Optional +60 lines, argv:** Azahar's 3DSX loader does not set up the homebrew-ABI block (`_prm`: arg list, run flags, handle list; no `argv/_prm` handling in `loader/3dsx.cpp`). Without it a chained app starts as if launched directly: `envIsHomebrew()` is false, so libctru takes the normal RomFS path (that is exactly how the 8 titles above ran), and `argv` is empty. Apps that locate data from `argv[0]` fall back to `sdmc:/3ds/<name>/`. Do it only if a wanted title needs it.
What I could not check: libctru's exact `_prm` layout (not needed for the minimal patch), and a real chain-launch (needs the patch).
**Route (b), one line:** no Azahar change; EternalOS relaunches Azahar on the picked `.3dsx` and relaunches the launcher on return (needs a launcher that tells sysbridge the pick: our own small `.3dsx` over `eos:sb`, as the Settings applet already does).

**As a fourth switchable home (how it fits):** a `modes.json` entry `3ds-apps` (emulator `azahar`, same process and overlay style as `3ds`; `launch` = `eternalos-azahar dual --boot sdmc:/boot.3dsx`, i.e. the existing `APP` variable pointed at the launcher). `mode.switch 3ds <-> 3ds-apps` is an Azahar restart with another boot file, behind the usual logo transition. Origin rules (D5) become: an app started from the launcher returns to the launcher (patch piece 4); EternalOS HOME (B tap) in a chained app does the same (`RequestReset(launcher)` instead of APT's HOME). Saves are the app's own, under `sdmc:/3ds/<name>`, shared with the 3DS home (same SD). The launcher lists `sdmc:/3ds/*`, so the card layout needs `/3ds` mapped to a card folder (for example `homebrew/3ds`): open question.
Verdict: **needs a patch of about 150 lines**; user-visible: pick "3DS apps" in the home switcher, see the familiar launcher, tap a title, it runs, exit returns to the list.

**Implemented (the fourth home, `hb`, label "3DS apps").**
- *Patch:* `azahar/patches/0008-hbldr.patch` holds only the hooks (about 21 lines: CMake, service table, `TerminateProcess`, 3DSX loader, HOME button in `ButtonUpdateEvent`); the service and its state machine are our own files in `azahar/overlay/src/core/hle/service/hbldr/` (`hbldr_logic.h` is header-only and host-tested by `tests/azahar/hbldr_test.cpp`, about 210 lines). `hb:ldr` is a named port: `SetTarget` (cmd 2) maps `sdmc:/...` onto Azahar's SDMC dir, refuses a path that is no file, and arms a chain; when the calling process exits, Azahar resets onto the target; when the chained app exits, or HOME is pressed in it, it resets onto the launcher. `SetArgv` (cmd 3) is accepted and dropped (Azahar's 3DSX loader has no homebrew-ABI `_prm` block; apps then use `sdmc:/3ds/<name>/`). The state is not part of a savestate.
- *Home:* `modes/modes.json` entry `hb` (`standalone`: it never counts as a ready home, setup still asks for a real one; last in the first-enabled order 3DS, DS, DSi, 3DS apps). Switch rows: DS and DSi applets list "3DS apps" as a target (the 3DS applet is the home it replaces, so it has none; the quick overlay has no switch rows in this tree). `eternalos-azahar dual hb` boots the launcher: the card copy `<card>/eternalos/system/hbmenu/boot.3dsx` if present, else the image's factory copy `/usr/share/eternalos/system/hbmenu/boot.3dsx`.
- *Card mapping:* `sdmc:/3ds/` (what hbmenu lists) is a symlink to `eternalos/games/3ds/` on the card, so a `.3dsx` (or `<name>/<name>.3dsx`) in the games folder shows up in the launcher, and an app's saves (`sdmc:/3ds/<name>/`) land in the games folder too. A real `sdmc/3ds` directory is left alone. Both ways to start an app work: from the 3DS home through HOME's own app list, or from this home through hbmenu.
- *Updater (verified releases only):* the device never reads upstream. The signed OTA manifest carries `components.hbmenu`:
  `{"components": {"hbmenu": {"version": "v2.4.5", "url": "<https url, or relative to the manifest>", "size": 391000, "sha256": "<64 hex>"}}}`
  The URL must be on the manifest's own host or a host in `ota.json` `hosts`; the file is the raw `boot.3dsx`, not upstream's zip. sysbridge `hbmenu.status` / `hbmenu.update` / `hbmenu.rollback` (`sysbridge/hbmenu.py`): download, check size, 3DSX magic and sha256, no downgrade, write beside the target, fsync, `os.replace`, keep the previous as `previous/boot.3dsx`; refused while the 3DS apps home runs. The 3DS settings applet shows "Homebrew Launcher: <version>" with "Update Homebrew Launcher" on the Updates page. Errors: `home_running`, `no_update`, `bad_size`, `bad_hash`, `bad_file`, `network`, `write_failed`, `unsafe`, `busy`, `no_previous`.
- *Which release goes in the manifest:* only one that passed `tests/homebrew/verify-hbmenu.sh <version>` (downloads the release, boots its `boot.3dsx` in the patched Azahar headless, checks the launcher draws, lists a test `.3dsx`, launches it through `hb:ldr` and is back in the launcher after it exits; prints PASS, the sha256 and the manifest line). `tools/hbmenu-latest.sh` prints upstream's latest tag. `tools/ota-make-release build --components FILE` writes the entry into a release.
- *Image:* `image/build-system.sh` installs an optional `HBMENU_DIR` (`boot.3dsx` + `VERSION`) as the factory copy.

### 2.2 TWiLight Menu++ as home 5

**Run check (melonDS DSi mode, our build, real BIOS/firmware/NAND from the Mac's private files, direct boot of `BOOT.NDS` from a real 512 MB FAT32 SD image holding the release files):** unpatched melonDS stays on "Please wait. This may take a while." for the whole 15 minutes (same screen throughout, SD image unchanged). **Cause:** TWiLight carries its own SD driver (`universal/sdmmc/arm7/source/my_sdmmc.c`, `sdmmc_check_command_ndma`); during the first multi-block read it waits for the SD host's CMD_BUSY bit. melonDS finishes SD commands instantly and never sets it, so the loop spins forever (2.96 million `unknown arm7 read8 04FFFA00` lines, ARM7 parked in the driver). The driver only leaves that loop if ARM7 reads the emulator ID at `0x04FFFA00` as `no$gba`; melonDS answers that address only for ARM9 (`melonDS x.y`). **Fix:** `melonds/patches/0005-ndsid-arm7.patch`, 6 lines: ARM7 reads of `0x04FFFA00..0F` return `no$gba v2.6a`. With it the menu appears in about 75 s (headless Docker run, no GPU), first run shows its language/region wizard (we seed `settings.ini` so it does not). Blimp Chicken DS (CC0, from the redistributable list) started from the menu through nds-bootstrap and played (HUD, score, lives).
**Wiring (shipped):** `modes.json` home `twilight` ("TWiLight Menu++"; `emulator melonds`, `console_type 1`, `home: relaunch`, applet = the DSi one). Files: the unmodified release pack under `/usr/share/eternalos/twilight` (`image/fetch-twilight.sh` pins URL + sha256, `TWILIGHT_DIR` in `image/build-system.sh`); `homes.status` shows it enabled when the DSi files and the pack are there. On each start `modes/common/twilight.py` composes a DSi SD **folder** in the data partition (the card volume is exFAT: no symlinks): pack copy with `_nds/` (persisted: TWiLight settings live there), `roms/nds` and `roms/dsi` filled with **symlinks** to the card's `games/ds` and `games/dsi` (melonDS `DSi.SD.FolderSync`), a seeded `settings.ini` (games folder, `SAVE_LOCATION=1` = save next to the game). Games are never copied; nothing but symlinks leaves the card. Switch rows ("TWiLight Menu++") are in the DS and DSi settings applets; HOME in TWiLight restarts it (`eternalos-mode return`), games started from TWiLight return to TWiLight, and the DSi/DS origin is remembered as for the other homes (D5).
**Saves (D6):** the canonical save of a game is `saves/<ds|dsi>/<name>.sav` on the card (what direct boot writes). Before TWiLight starts, the composer copies each canonical save next to its linked game in the work folder; when TWiLight stops it syncs back both ways by sha256 against what it last synced; if both sides changed, the canonical one wins and TWiLight's version is kept as `<name>.sav.twilight` (nothing is lost). Only linked games are touched; symlinked saves are ignored. **Limits:** DS and DSi homes already keep separate `saves/ds` and `saves/dsi` (`docs/ds-dsi-integration.md`); TWiLight uses `ds` for `.nds` in `games/ds` and `dsi` for `games/dsi`, so a game's save is the same in TWiLight as in the home that owns that folder. Not verified end to end: Blimp Chicken writes no save; behaviour of nds-bootstrap with a pre-existing save from direct boot (size/type detection) is unmeasured, as is real-hardware speed. A direct-boot save and nds-bootstrap's save of the same game are the same raw file format for cart saves of the common sizes, but that is the upstream design, not something I proved here.
**Compared with our direct boot:** nds-bootstrap patches RAM and emulates card reads from the SD, so it is slower and less compatible than direct boot (the design already rejected TWiLight as the DS/DSi home for that reason; it is an optional fifth home for people who want its menu). The melonDS ID patch is the only emulator change. Verdict: **works in melonDS with one 6-line patch; shipped as an opt-in home.** Source offer: `licences/components.toml` (ids `twilight`, `nds-bootstrap`) and `README-GPL.txt` beside the pack.

### 2.3 Anything else
- 3DS: no other menu in common use that runs in emulation (3DShell and Checkpoint are file/save managers; GodMode9 and Luma tools are system tools, out of scope).
- DS: `nds-hb-menu` (devkitPro, licence not declared by the API) is a flashcard-era `.nds` lister, redundant next to TWiLight; flashcard kernels (R4-style) need cart hardware: not feasible. Not run.

## 3. Optional install step ("Add free homebrew", "Use an alternative menu")

Facts checked (curl with an `Origin` header, 2026-12-16):
- `https://github.com/<o>/<r>/releases/download/...` answers 302 with **no** `Access-Control-Allow-Origin`; the file host it redirects to (`release-assets.githubusercontent.com`) sends none either. The REST route `api.github.com/repos/.../releases/assets/ID` (Accept: octet-stream) sends `ACAO: *` on its 302, but the same blob host answers without it. **A browser page cannot read GitHub release assets.**
- `raw.githubusercontent.com` (files in a repo, not release assets) and `api.github.com` JSON send `ACAO: *`. GitHub Pages sends it too (our test host `eternal-mu/docs` is on GitHub).
- The device can fetch release URLs directly (the OTA code already does: HTTPS only, up to 5 redirects), only a page cannot.

| Option | Browser path | Manual path | Cost / risk |
|---|---|---|---|
| A. Browser fetches upstream | blocked by CORS | n/a | not possible |
| **B. Our mirror, signed manifest (recommended)** | page fetches `homebrew-pack.json` + files from a CORS-enabled host we control (Pages or a bucket), checks sha256 + the OTA signature, streams over the existing USB pipe into the card folders (same path as a game copy) | the same files as one zip on the Connect page: "copy the folders to the card" | licence: needs the redistribution terms in section 1 (all fine for the starter set; GPL titles ship licence + matching source tarball); we host about 45 MB + 28 MB TWiLight pack |
| C. Bundled in the card image | none | none | adds about 45 MB for everyone; loses "optional"; GPL source offer for the whole image |
| D. Device downloads over Wi-Fi (Settings > Add homebrew) | later add-on | same | needs Wi-Fi; reuses the OTA downloader and the same signed manifest as B, so B's manifest is not wasted |

Recommendation: **B**, with D as a later reuse of the same manifest. Connect gets two unchecked steps after the system-file step: "Add free homebrew (9 titles, 45 MB)" and "Use an alternative menu" (the latter lists the 3DS-apps launcher and TWiLight Menu++ as extra homes in the switcher, never replacing the stock homes). hbmenu is not in the mirror: the image carries it and the signed manifest updates it (section 2.1).

## Open questions for Kyle
1. ~~hbmenu licence~~ resolved: its README permits use with credit (section 2.1); we ship the release unmodified and credit the authors.
2. Does DS mode give games an SD/DLDI folder (Blimp Chicken saves, `fatInitDefault`-style titles fail without one)? melonDS has `DLDI.FolderSync`.
3. Card layout: `sdmc:/3ds` is mapped to `games/3ds` (section 2.1); where `.nds` homebrew goes versus games is still open.
4. TWiLight saves vs D6 (per-game, shared): accept two save sets, or map one onto the other?
5. Trademark comfort for clone-style titles (a word-guess clone, a hexagon-survival game, a puzzle clone): the set avoids the first and the last.
6. Spend the follow-up run on TWiLight (FAT-image SD, longer wait) before committing to it as a fifth home?

## Reproduce (Mac; private scratch under `~/eternalos/work/hb-scratch`, deleted after this research)
- `tests/homebrew/Dockerfile.azahar-run` (guest runtime libs + Xvfb/xdotool), `tests/homebrew/run-3dsx.sh <path> <tag>` (Azahar), `tests/homebrew/run-nds.sh <path> <tag>` (melonDS, `REALBIOS=1` for the private DS BIOS), `tests/homebrew/run-twilight.sh [game] [tag]` (`SLEEP=50` for slower shots).
- Colima mounts only `~/eternalos/work` (and private-src read-only), so scratch lives there. Downloads came only from each project's official release page; nothing is committed.
- No product code, no Connect site, no RG DS run; no golden moves (no screens changed).
