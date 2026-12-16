# Fast forward (ff.key, ff.speed)

Two settings apply to every system (`sysbridge/schema.py`, Controls page of the applets): `ff.key` (`default` = the device profile's **last** reserved key,
never the overlay's; sysbridge refuses equal keys) and `ff.speed` (`2x`, `3x`, `unlimited`). Hold the key to run faster, release to go back.

| Setting | melonDS (`modes/common/modelib.build_config`, `melonDS.toml`) | Azahar (`modelib.azahar_ff_ini`, merged into `qt-config.ini` by `eternalos-azahar` through `eternalos-mode azahar-ff`) |
|---|---|---|
| `ff.key` (a function key, `f1`..`f24`) | `Instance0.Keyboard.HK_FastForward` = Qt key code (`f10` = 16777273); hold semantics are melonDS's | `[UI]` `Shortcuts\Main Window\Turbo Mode (Hold)\KeySeq` = `F10`; Azahar's own hold hotkey |
| `ff.speed` `2x` / `3x` | `FastForwardFPS` = 120.0 / 180.0 (base `TargetFPS` 60) | `[Renderer] turbo_limit` = 200 / 300 (percent) |
| `ff.speed` `unlimited` | `FastForwardFPS` = 1000.0 | `turbo_limit` = 0 (no limit) |
| bad or missing value | `2x`, and the default key | same |

Rules: the key must differ from `overlay.hotkey` (a profile with one reserved key binds nothing); a key with no keyboard code (a chord such as
`select+r`, or `pad:guide`) binds nothing here: those are the buttons daemon's, which would have to tap the hold key itself (as it taps `B` for melonDS's HOME).
`profiles/qemu-vm.json` (and `stage/overlay/etc/eternalos/device.json`) now list `f12` (overlay) and `f10` (fast forward).
Tests: `modes/tests/test_modes.py` class `FastForward` (mapping, bad values, CLI merge). VM proof: `tests/fast-forward.sh`.

## VM proof (2026-12-16, Mac, HVF, llvmpipe; no game, melonDS's own firmware menu and Azahar's HOME Menu)
- DS mode, melonDS's FPS counter (window title, read through sway), F10 held 6 s: `2x` 60 -> 120 -> 60; `3x` 60 -> 180 -> 60; `unlimited` 60 -> ~385 (the VM's ceiling) -> 60.
- 3DS mode, Azahar has no counter on screen, so presented frames are counted (`WAYLAND_DEBUG=client`, `wl_surface.commit` per second). The VM cannot run the HOME Menu at
  full speed, so the proof lowers Azahar's own `frame_limit` to 30 % first: 13-18 commits/s idle, 66-77 while the key is held (about 4-5x), as `turbo_limit` 200 % allows.
- Not proven: that the rate returns to the idle value after release (it settles at 2x idle with a second surface presenting; cause not found). Azahar's source restores the
  limiter on release.
- Azahar in the two-window sway layout dies with a Wayland protocol error (`invalid object`, Mesa software Vulkan WSI) when turbo starts in the VM; the 3DS half therefore runs in
  the single-window (cage) layout. Not a mapping problem; unverified on the RG DS's libmali.
- Keyboard focus: in the sway layout Azahar's windows have no keyboard focus until something focuses them (melonDS gets it from `eternalos-mode`'s `arrange()`); a keyboard-type `ff.key` needs that.
