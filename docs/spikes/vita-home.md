# Vita home: Vita3K and the real LiveArea / SceShell (spike, 2026-12-17)

**Verdict (updated after the libpaf shim run): the real SceShell now boots in Vita3K and draws, but it does not reach the home yet. Still no for "usable LiveArea today"; the estimate drops from XL (10+) to about 8 work step (median), 12 (slow case).** The first spike's wall was one missing kernel export, not the whole PAF stack: with `libpaf` run as the real module (LLE) and `ksceKernelMemcpyKernelToUser` implemented (the real `sysmodule.skprx` returns its load result through it), the real firmware 3.74 shell gets through the PAF loader, GXM setup, its IPMI server thread and database init, and draws its real cold-boot logos at 60 fps. Then it goes idle in its main loop and never opens the home or LiveArea resources. The gate after the logos is unidentified, so the wall list below is a lower bound. Patches (our code only, pinned Vita3K commit) are in `vita3k/`. **Fallback unchanged: product mode as "Vita3K, styled by us, launching Vita games": 4 work step plus hardware, heavy for low-end ARM.**

Files used: the user's own PSVUPDAT.PUP (firmware 3.74) and PSP2UPDAT.PUP (3.73) from `~/private/psp-vita/`. Nothing from them is in the repo. The shim run used scratch data under `~/private/vita-spike/` (source, build, firmware, screenshots); it stays private. No screenshots are in the repo.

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
| Settings with `--lle-modules libpaf` | The real `vs0:sys/external/libpaf.suprx` loads, then the same failure after unimplemented imports `ksceKernelMemcpyKernelToUser`, `ksceKernelSetPermission`, `SceThreadmgrForDriver_20C228E4`, `SceQafMgrForDriver_B9770A13`. Only `ksceKernelMemcpyKernelToUser` mattered (see the shim run below). |
| Real SceShell (`vs0/vsh/shell/shell.self` as `eboot.bin` of a scratch title with Settings' `sce_sys`) | `Module SceShell loaded`, same `libpaf` failure at start. So the real LiveArea home is blocked at the same wall. |
| All 50 preinstalled apps probed (copy → boot 12 s) | 39 reach "Game started"; **34 of those stop at libpaf** (including Content Manager, Trophy Collection, Photos, Music, Store, Messages, Videos, Sign Up). 5 start but are services, not UI: PspEmu (stops on two missing NIDs and a missing `ur0:/emu_list`), MarlinMTP, Dtcpip, two SceWebKit instances. 11 do not start (carrier "Mobile Network Operator" stubs, User's Guide, an alternate Settings, in-game Store, Package Installer Spawn, Internet Browser): no usable `eboot.bin` flow. `sysapps.sh` reproduces the table. |

So **no system app with a UI launches**, and neither does the real shell. Settings/Content Manager specifically: no.

## Libpaf kernel shim run (3 h box, about 2 h of it spent)

Built Vita3K from source at `addc221` (`vita3k/PIN`) in an Arch container, applied `vita3k/patches/`, ran the real SceShell as a scratch title with `modules-mode: 2` and `lle-modules: [libpaf]`. Each wall, in the order hit:

| Wall (import or module) | What it needed | Size / status |
| --- | --- | --- |
| `ksceKernelMemcpyKernelToUser`, called by the LLE `sysmodule.skprx` to hand back the PAF load result | A plain copy (Vita3K has one address space) plus a null check. This was the whole "Failed to load the PAF prx" | S, done |
| `SceThreadmgrForDriver_20C228E4`, `SceQafMgrForDriver_B9770A13`, `ksceKernelSetPermission` | Nothing; the old stubs are enough. They were not the blockers the first spike guessed | S, none needed |
| `sceGxmMapMemory` on the shared framebuffer (`SCE_GXM_ERROR_DRIVER`) | `sceSharedFbCreate` must return a real sysmem CDRAM memblock, not a bare allocation | S, done |
| IPMI server (`SceShellSvcServer` thread: `IPMI::Server::create`, `estimateServerMemorySize`, vtable slot 2) | A server object with a vtable whose run slot blocks. Stub only; real IPMI service semantics (clients, messages) are not implemented | M, stub done |
| `sceClibStrncpy(NULL, …)` and unterminated `sceClibStrnlen` after an unknown import returned 0 | Host robustness: a guest fault must not segfault the emulator | S, done |
| About 44 unresolved private NIDs (network, power, rtc, id-storage, the one polled every frame) and 49 imported variables stubbed with a poison value | Names are not in the public vita-headers database, so each has to be identified by call pattern. Returning 0 so far | M to L, unknown which matter |
| Unimplemented HLE seen: sceRegMgr register/callback/region calls, `sceAppMgrDeclareShellProcess2`, `sceSharedFbUpdateProcessBegin/End`, `sceGxmVshSyncObjectCreate`, `sceGxmColorSurfaceSetClip`, `sceTouchPeekRegion` (ignores region), pad calls with no pad, `scePvf*`, `sceAudioOutOpenPort`, keyboard/HID hints | Mostly stubs; effect on the stall unknown | M |
| **Current wall: idle after the cold-boot logos** | The shell draws the first logo, then the second, then stops opening files. `topmenu_plugin.rco` and `livearea_plugin.rco` are never opened. The main thread polls AppMgr state, pad, touch, vblank and an event flag; the job thread waits on a semaphore. The function that loads the top menu has no direct caller, so it is callback or event driven; the trigger (probably an IPMI/AppMgr/registry notification) is not identified. Tried without effect: zeroed AppMgr state, dummy audio, injected keys | L, unknown |

Measured: the real firmware shell runs under the emulator for 150 s without crashing (one early race crash seen once in about ten runs, not investigated). About 460 MB resident, 52 threads, roughly 60% of one core averaged over the first 45 s on lavapipe.

## Estimate to a usable LiveArea (work step, spike per-run planning numbers: 139 min median, 244 min slow case)

| Step | Runs |
| --- | --- |
| 1. Find and satisfy the gate after the logos (names for the polled NIDs, the notification that loads the top menu) | 1-2 |
| 2. Home and LiveArea bubbles drawn from the user's app database (promoter and app.db filled from installed apps, sqlite LLE) | 1-2 |
| 3. Launch a title from the shell and come back (AppMgr launch to a Vita3K relaunch in the SDL frontend, shell kept alive) | about 2 |
| 4. Input and touch for the shell's privileged ports (touch region, pad) | 1 |
| 5. Pin, package for aarch64, EternalOS mode manager, overlay and Close (same shape as the PSP estimate) | about 2 |
| 6. Hardware pass on a Duo-class ARM device (RG DS class is not realistic) | 1-2 |

**About 8 work step to a usable LiveArea (median), 12 or more at slow case; roughly 18 h median / 49 h slow case on the critical path.** The range is wide because step 1 is open: if the gate is one missing notification it is cheap, if the shell needs a working IPMI service layer it is the old XL. Decision point: spend 1 run on step 1 alone before committing to the rest.

## Touch and input

- Front touch is handled in source: `SDL_EVENT_FINGER_*` in the SDL frontend (`sdl-frontend/src/session.cpp`) and in the Qt `main_window.cpp`, mapped to Vita front touch; mouse also maps to touch, and `keyboard-gui-toggle-touch` (T) toggles. Not exercised on the shell: no touchable UI came up. The shell calls `sceTouchPeekRegion`, which Vita3K only stubs (region ignored), so home-screen touch would need real region handling (step 4).
- Gamepad: Vita3K detected the Deck pad ("Steam Deck Controller", motion supported).
- Single screen: Vita is one screen; the Vita3K window at 960×544 is 1× native, no second-screen issues.

## Capture and performance

Vita3K's own screenshot (`V3K_AUTOSHOT`, patch 0005) captures the shell; an X-root grab of a Vulkan window is black. Captured frames (private only, never published): the first logo, a second logo, then black. The home never drew, so there is nothing to show beyond that.

FPS, from the display queue: **60 fps for the splash on lavapipe (software Vulkan, Xvfb) and on the Deck GPU (RADV VANGOGH via the host's headless gamescope, per-second counts 47, 60, 60, 60, 60, 60, 28 over the 6 s splash).** The splash is the only animation, so there is no steady-state home FPS. Vita3K is a desktop-class emulator (Dynarmic CPU, Vulkan renderer with shader recompilation). It publishes an aarch64 AppImage and an Android APK, so Duo-class devices are conceivable; the RG DS class is not realistic.

## If we still want a Vita home

Use Vita3K's own list/LiveArea (Qt frontend) as the home and launch installed titles, treating it as a "Vita library" rather than the real Vita home. Needs: pin and package (S), control socket/liveness plus overlay and origin-aware Close (M, Qt `main_window.cpp` seams, `--frontend sdl` for a plain window), game index/install via `--installed-path` and VPK/zrif handling (M), touch zones (S). **About 4 work step plus hardware.** Honest label: not the real Vita home.

## Open

- What triggers the top menu load after the cold-boot logos (step 1 above). Everything else in the estimate depends on it.
- The unresolved private NIDs need names; the public database has none of them.
- Qt app list not captured; Vita titles not run (no game files provided). Home screens must be real ones, so the "Vita3K list as home" fallback stays labeled as a library, not the real Vita home.

## Reproduce

`vita3k/README.md` (pinned commit, patch set, container, scripts, scratch-title setup for the shell). Earlier probes: `docs/spikes/psp-vita-scripts/v3k.sh`, `v3kapp.sh`, `sysapps.sh`. Paths assume `~/private/vita-spike`.
