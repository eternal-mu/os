# Quick overlay

A hotkey pauses the game and shows live settings over the picture on both screens. On by default; **Settings > Overlay** (the native
applet) turns it off and picks the hotkey. While a game runs the overlay offers only quick live options: full Settings is the applet,
opened from HOME with the game closed, and the overlay never launches it.

## Rows (the approved list, mockup `mockups/overlay/`)
Resume, Save state, Load state (3 slots, each with its time; greyed while nothing is saved), Fast forward (toggle), Screenshot,
Brightness (Upper/Lower when the schema has per-screen keys), Volume, Screen mode, Internal resolution, Swap screens, Wi-Fi, Sleep,
Return to HOME. Pages of four (3+3 when there are six), D-pad or touch; sliders have five steps; choices and slots open a list; Return
to HOME asks first. No rewind (Azahar has none), no RetroAchievements, no "open full settings" row.

## How it is built
| Piece | File | Notes |
|---|---|---|
| Rows from the schema | `sysbridge/overlay.py`, command `overlay.rows` | Built from `quick` flags and `ACTIONS` in `schema.py`; a key the schema flags `quick` appears with no code change. Screen mode and resolution are shown through `EXTRA_QUICK` because the schema does not flag them yet; `audio.mute` is hidden (not in the approved list) |
| Chord matcher | `azahar/overlay/src/core/eternalos/overlay_chord.h` | Pure. Tokens are lowercase key names (`f12`, `pad:guide`); a chord is `a+b`; every token must be one of the profile's `reserved_keys` and never a 3DS game key. Disabled = nothing fires, nothing is swallowed. Re-read when sysbridge's `overlay.enabled`/`overlay.hotkey` change (polled once a second) |
| Row model | `.../overlay_model.h`, `overlay_json.h` | Pure and portable (a melonDS build reuses it): rows in, buttons/touch in, `Effect`s out (set a key, run a sysbridge command, a native action, close) |
| Look | `.../overlay_style.h` | `Style3ds()`: palette (upstream, dark and light from `ui.appearance`), radii, spacing, fonts, layout per screen. A DS or DSi mode adds its own `Style` |
| Drawing + glue | `azahar/overlay/src/citra_qt/eternalos_overlay.cpp`, `eternalos_overlay_icons.h` (generated from the mockup's Lucide icons by `tools/gen-overlay-icons.py`) | One frameless transient window per Azahar window (top: status card; bottom: controls, touch), a single window with both halves in single-window layouts |
| Hooks in Azahar | `azahar/patches/0004-overlay.patch` | Key hook in `GRenderWindow`, `GMainWindow::InstallEternalOSOverlay()` (pause/resume with the volume muted, save/load state, turbo, screenshot, HOME press), Qt6::Svg |

## Behaviour
- The chord pauses with Azahar's own pause (`OnPauseGame`), mutes Azahar's volume while paused and restores it on resume; closing (same chord, or B) resumes exactly there.
- Every change goes through sysbridge `settings.set` / `wifi.enable` / `power.sleep` and applies live (the screen mode, swap and resolution change behind the panel through the existing display service).
- Keys the overlay swallows never reach the game; a key released while the overlay had focus is released in Azahar's keyboard device so nothing sticks on resume.
- Navigation: the user's own keyboard bindings for A/B/D-pad plus arrows, Enter and Esc/Backspace; controller buttons are polled from the 3DS profile's bindings.

## Default chord per device profile
| Profile | `reserved_keys` | default |
|---|---|---|
| `qemu-vm` | `f12` | `F12` |
| RG DS | no profile yet (`profiles/` has only `qemu-vm`) | unset: the first `reserved_keys` entry once the profile lists the pad's function button as `pad:<name>` |

## Not done / limits
- Controller hotkeys: the matcher takes `pad:<name>` tokens, but only keyboard keys are fed to it today (a physical RG DS button arrives as a gamepad through SDL, which needs a profile entry and a source for the token).
- Per-screen brightness: the schema has one `display.brightness`; per-screen rows appear as soon as `display.brightness.top/bottom` exist.
- Save-state thumbnails: Azahar's states carry none; slots show their time only.
- Fast-forward hold key and the "Return to HOME" close semantics: Return to HOME presses HOME for the game (the HOME Menu opens, game suspended).
- Brightness cannot be seen in the VM (no backlight); the stored value and the slider are checked instead.
- Fonts: Outfit and Inter are not in the image; the overlay falls back to DejaVu Sans.
