# Vita home: Vita3K and the real LiveArea / SceShell (spike, 2026-12-17)

**Verdict: NO for the real SceShell/LiveArea; PARTLY for a Vita3K-based home.** Vita3K installs the user's firmware in 12 s and loads the real `SceShell` and the real system apps (Settings, Content Manager, Trophies…) as SELF files, but every PAF-based app, the shell included, dies in the same place within ~100 ms: the firmware's `libpaf` loader ("[PAF PRX Loader] Failed to load the PAF prx", result `0xdeadbeef`). Vita3K has no working PAF (its `ScePaf` HLE appears to be unimplemented stubs: only function headers were read), and the real `libpaf` needs kernel-side services Vita3K does not provide. A real home is a research-sized emulator project (XL, 10+ work step, outcome uncertain), not recommended. What works today is Vita3K's own app list and LiveArea viewer, which already reads a few real firmware assets. **Product mode as "Vita3K, styled by us, launching Vita games": 4 work step plus hardware, and heavy for low-end ARM.**

Files used: the user's own PSVUPDAT.PUP (firmware 3.74) and PSP2UPDAT.PUP (3.73) from `~/private/psp-vita/`. Nothing from them is in the repo. Scratch dirs under `~/private/vita-spike/` were deleted at the end. No screenshots of system UI exist because nothing drew (see Capture).

## Setup

- Vita3K continuous build (v0.2.1, Dec 17 2026 master, the new Qt frontend plus an SDL frontend), x86_64 AppImage, extracted with `--appimage-extract`. Vulkan on RADV VANGOGH. Private data dir via `XDG_DATA_HOME`/`XDG_CONFIG_HOME` (`docs/spikes/psp-vita-scripts/v3k.sh`).
- Run inside `gamescope --backend headless …`. The SDL frontend (`--frontend sdl -r <installed title id>`) is the headless-friendly one: a plain window that quits with the app.

## Install firmware (documented way, works)

`Vita3K --firmware PSVUPDAT.PUP` then `--firmware PSP2UPDAT.PUP` (same switch as the GUI's Install Firmware / Install Font Package). PSVUPDAT: 36 files, 8 s. PSP2UPDAT: 18 files, 4 s. Result: `os0`, `sa0`, `vs0` under the Vita3K data dir, 204 MB. `vs0/app/` holds 56 preinstalled apps (`NPXS10000` near, `…15` Settings, `…26` Content Manager, `…08` Trophy Collection and so on) with a real, already-decrypted `eboot.bin` each; `vs0/vsh/shell/shell.self` is the real SceShell.

## Which real assets Vita3K's own shell loads (from source and logs)

- **Fonts:** the SDL/overlay font dir is `sa0/data/font/pvf/`; games' `sceFont`/`libpvf` use `vs0:sys/external/libpvf.suprx` and the PVF fonts (`vs0/data/external/font`). Confirmed in the log ("Overlay font firmware dir: …/sa0/data/font/pvf/").
- **LiveArea:** `gui-qt/src/live_area_widget.cpp` reads each app's own `sce_sys/livearea/contents` and falls back to the firmware default template `vs0/data/internal/livearea/default/sce_sys/livearea/contents`. Default app icon: `vs0/data/internal/common/default-icon.png`.
- **System libraries:** games link the real `vs0:sys/external/*.suprx` (libc, libfios2, libSceFt2, libpvf, libhttp, libssl, …) and `os0:kd/*.skprx` (bootimage, sysmodule) through the LLE loader.
- **Not from firmware:** themes and their BGM come from user-installed Vita theme packages (`theme_manager.cpp`, `vita_theme.cpp`), not from `vs0/data/internal/theme` or `…/bgm`, which Vita3K never opens. Bubble/boot animations and system sounds are not used.

## Booting the real shell and system apps

Vita3K only lists/launches apps installed under `ux0/app` (`-r NPXS10015` says "No installed app matches"). Workaround for the spike: copy `vs0/app/NPXS10015` to `ux0/app/NPXS10015`, then `--frontend sdl -r NPXS10015`.

| Target | Result |
| --- | --- |
| Settings (`NPXS10015`) | "Booting game", real `eboot.bin` loaded and linked (`Module SceSettings loaded`), main module started, then `Module libpaf is HLE. Skipping load.` and the PAF loader failure. Nothing drawn. |
| Settings with `--lle-modules libpaf` | The real `vs0:sys/external/libpaf.suprx` loads, then the same failure after unimplemented imports `ksceKernelMemcpyKernelToUser`, `ksceKernelSetPermission`, `SceThreadmgrForDriver_20C228E4`, `SceQafMgrForDriver_B9770A13`. The loader is user code that calls kernel-only exports to set up PAF; Vita3K stubs them. |
| Real SceShell (`vs0/vsh/shell/shell.self` as `eboot.bin` of a scratch title with Settings' `sce_sys`) | `Module SceShell loaded`, same `libpaf` failure at start. So the real LiveArea home is blocked at the same wall. |
| All 50 preinstalled apps probed (copy → boot 12 s) | 39 reach "Game started"; **34 of those stop at libpaf** (including Content Manager, Trophy Collection, Photos, Music, Store, Messages, Videos, Sign Up). 5 start but are services, not UI: PspEmu (stops on two missing NIDs and a missing `ur0:/emu_list`), MarlinMTP, Dtcpip, two SceWebKit instances. 11 do not start (carrier "Mobile Network Operator" stubs, User's Guide, an alternate Settings, in-game Store, Package Installer Spawn, Internet Browser): no usable `eboot.bin` flow. `sysapps.sh` reproduces the table. |

So **no system app with a UI launches**, and neither does the real shell. Settings/Content Manager specifically: no.

## What a real SceShell would take

Implement what `libpaf` expects of the kernel (the unimplemented imports above are the first four; more follow once past them), then the scePaf C++ widget/resource layer (the `ScePaf*` HLE files cover widgets, resources, SHA1 and clock, and look like stubs), then SceShell's service modules (`SceShellSvc`, AppMgr events, regmgr, system registry, NP stubs, the plugin `.suprx` files under `vs0/vsh/shell`). That is emulator-core work with unclear convergence; I found no sign in the Vita3K tree that anyone has. Not a spike-sized patch; I did not build from source because no small patch exists to test.

## Touch and input

- Front touch is handled in source: `SDL_EVENT_FINGER_*` in the SDL frontend (`sdl-frontend/src/session.cpp`) and in the Qt `main_window.cpp`, mapped to Vita front touch; mouse also maps to touch, and `keyboard-gui-toggle-touch` (T) toggles. Not exercised on a running title (no UI ran, and `xdotool` mouse injection is unreliable in the nested gamescope; it crashed the nested gamescope in the PSP half).
- Gamepad: Vita3K detected the Deck pad ("Steam Deck Controller", motion supported).
- Single screen: Vita is one screen; the Vita3K window at 960×544 is 1× native, no second-screen issues.

## Capture

An X-root grab of the nested gamescope is black for Vulkan/Qt windows; Vita3K's own screenshot hotkey (F12 in `config.yml`, `keyboard-take-screenshot`) only works in-game. No title drew a frame, so there are no screenshots, and the Qt app list was not captured (it ran: `qt1.sh`, no errors in log).

## Performance and devices

No UI ran, so no meaningful FPS. The processes idle after the loader failure. Vita3K is a desktop-class emulator (Dynarmic CPU, Vulkan/OpenGL renderer with shader recompilation, pipeline cache). It publishes an aarch64 AppImage and an Android APK, so Duo-class devices are conceivable; the RG DS class is not realistic.

## If we still want a Vita home

Use Vita3K's own list/LiveArea (Qt frontend) as the home and launch installed titles, treating it as a "Vita library" rather than the real Vita home. Needs: pin and package (S), control socket/liveness plus overlay and origin-aware Close (M, Qt `main_window.cpp` seams, `--frontend sdl` for a plain window), game index/install via `--installed-path` and VPK/zrif handling (M), touch zones (S). **About 4 work step plus hardware.** Honest label: not the real Vita home.

## Open

- Whether a minimum LLE libpaf kernel shim (4–5 missing exports) gets one more step is unmeasured; I did not read libpaf. A time limited 1–2 run follow-up could answer it, but even then SceShell needs the full PAF/service stack.
- Qt app list not captured; Vita titles not run (no game files provided).

## Reproduce

`docs/spikes/psp-vita-scripts/v3k.sh` (private data dir wrapper), `v3kapp.sh` (run an installed title in the SDL frontend with keys, 60 s), `sysapps.sh` (probe every preinstalled app). Paths assume `~/private/vita-spike`.
