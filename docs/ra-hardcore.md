# RetroAchievements hardcore for DS, DSi and 3DS (research, 2026-12-16)

## Status (2026-12-16): option a is built

Kyle chose option (a): "lets do A". A DS or DSi game played with `ra.hardcore` on and a signed-in RetroAchievements account runs in RetroArch with the RA-approved libretro **melonDS DS** core (JesseTG/melonds-ds **v1.4.0**, commit `f394adbacb5722ee97c1b37c8064da9a25818310`, GPL-3.0-or-later, built unmodified; `retroarch/cores/melondsds.pin`, its dependencies pinned in `retroarch/deps/melondsds/`), behind the normal mode-switch transition. Softcore and off stay on our patched melonDS, which never gets hardcore any more (`ETERNALOS_RA_HARDCORE*` are always "0"). Code: `modes/common/dshardcore.py` (decision, retroarch.cfg, core options, staged system folder, save bridge, window, session mark); wiring in `modelib.switch`, `runtime.Real`, the keeper, `eternalos-mode`, sysbridge. Details and the rules enforced: `retroachievements.md`, "DS and DSi hardcore in RetroArch". Not yet run on a device or against RA (needs Kyle's go); the device checks are listed there.

Limits that follow from RA needing the content named at launch (`ra-hardcore-spike.md`): only a game started from the Games list (or an app tile) can be hardcore. A game picked inside the firmware's DS menu, the DSi Menu or TWiLight starts on patched melonDS and stays softcore. A DS-only game on a DSi console stays softcore as rcheevos decides.


Research only; nothing was sent to RA. Existing client work: `docs/retroachievements.md`.
Sources: [compliance](https://docs.retroachievements.org/general/hardcore-compliance-requirements), [supported emulators](https://docs.retroachievements.org/general/emulator-support-and-issues), [unsupported](https://docs.retroachievements.org/developer-docs/unsupported-emulators-and-cores), [melonDS DS core](https://docs.libretro.com/library/melonds_ds/), [melonds-ds repo](https://github.com/JesseTG/melonds-ds).

## 1. 3DS: none possible
| Fact | Source |
|---|---|
| 3DS is on RA's "unsupported consoles" list ("Move 3DS to unsupported consoles (#404)"); only Citra libretro cores listed, all unsupported (64 MB memory exposed, no save states) | unsupported page |
| No Azahar/Lime3DS entry, no public plan found; only user requests on RA game pages, no staff answer | web search 12-16 |
| Conclusion: no 3DS sets, so no 3DS hardcore, softcore or otherwise. Stop. | |

## 2. DS / DSi: who RA accepts
| Console | Approved (supported page) |
|---|---|
| DS | libretro: melonDS DS, melonDS (2021 core marked unknown), DeSmuME (no DSi); BizHawk melonDS; standalone **melonDS Android** |
| DSi | libretro **melonDS DS** (no save states); BizHawk melonDS; melonDS Android |
| Frontends | RetroArch, RALibRetro, Firelight, Manic EMU, Delta |

Getting a client approved (compliance page):
- Casual needs no approval. Hardcore: DM RAdmin on the RA site (not GitHub, not Discord).
- Send: site, repo, public download, proof of **6 months public availability** (betas don't count), consoles, exact User-Agent plus minimum compliant version, UA history (forks must disclose), privacy policy, FOSS core licences, monetisation/feature matrix.
- UA format `Name/v1.0.0 (OS) core/v0.5.0`: numeric incrementing version, unique name, identical on all Connect calls in a session.
- RA tests sections A-G; auto-fail: loading states, rewind/slowmo/frame advance, cheats, hardcore without reset, non-unique UA, privacy policy with placeholders.
- Unrecognised client: server treats UA as unknown, shows "Unknown Emulator" warning, **downgrades hardcore unlocks to casual**. RA advises hiding hardcore until approved.
- Libretro frontends must call `rc_libretro_is_system_allowed` / `rc_libretro_get_disallowed_settings` and put core name+version in the UA.
- Recompilations and unofficial ports "don't support hardcore".

## 3. Options
| # | Option | Effort (median / slow case) | User sees | Risks |
|---|---|---|---|---|
| a | Hardcore on: launch DS/DSi through RetroArch + melonDS DS core (already approved). Normal play stays on patched melonDS | ~3-4 runs: ~5 h / ~12 h; plus a device run per device | Game switches emulator for hardcore: different layout/overlay, own menus | **DSi mode has no save states** (core limit), so sleep-resume and our save-state UI differ; layout needs `melonds_screen_layout` mapping to our layouts; our overlay rows (RA account, hardcore) don't exist in RetroArch; return-to-origin flow needs the RetroArch wrapper (as for classics, agent 4b43c4f1); two code paths to maintain; unverified: DSi core stability on our devices |
| b | Get patched melonDS approved | ~1 run (UA string, privacy page, licences, minimum version) = ~1.5 h / 4 h of work, but **calendar wait**: 6 months public after release, then RA review | Hardcore in the normal player, our overlay, states in softcore | Release date sets the clock (earliest ~mid 2027 if public at release); our fork is a "fork" so RA wants UA history; rejection risk if any gate leaks |
| c | Ship casual only, flip `RA_HARDCORE_ALLOWED` after (b) | 0 | Softcore points | None; current state |

**Recommendation: b as the main path, started now (it is mostly waiting), c until approved. Do a only if Kyle wants hardcore before ~mid 2027**; a costs the most and degrades DSi. Prep for b is the spec in `ready/eternalos-ra-hardcore-impl.md`: it makes the client submission-ready (UA with real version, tests of every rule below, hardcore indicator, privacy/licence pages) while the flag stays off.

## 4. Hardcore checklist (testable; RA compliance sections B, E)
| Rule | Required | EternalOS state (`retroachievements.md`) |
|---|---|---|
| Cheats | blocked, incl. built-in engines | gated (`enableCheats`) |
| Load state / undo load | always blocked | gated |
| Save state write | allowed (can't be loaded) | allowed |
| Rewind | blocked | melonDS has none |
| Slow motion, frame advance | blocked | gated |
| Fast forward | allowed | allowed |
| Memory editors, debuggers, scripting, input playback | prohibited | **audit**: any EternalOS/ctl memory peek, input injection or macro path |
| Resume/quick resume | drops session to casual | `resume_load` drops, reset restores |
| Casual -> hardcore mid-game | full reset | done in `Client::Reset` |
| Hardcore -> casual | allowed | |
| Rich presence, leaderboards | cannot be disabled in hardcore (popups may be) | **audit** |
| Offline unlock queue | required | offline retry exists |
| Hardcore state visibly indicated in play | required | **missing**: overlay row/indicator |
| Hardcore one click away if off by default | required | hidden today; add row when flag on |
| Pause spam limit | `rc_client_can_pause` | wired, not enforced by overlay |
| DS firmware/time change | no explicit RA rule found; treat clock/firmware setting changes as a reset | **unverified**, ask nothing of RA |
| DS-only on DSi console | softcore (rcheevos rule) | `HardcorePossible` |
| UA | unique, versioned, same all session | version not wired (`ETERNALOS_VERSION` falls back to 0.1.0) |
