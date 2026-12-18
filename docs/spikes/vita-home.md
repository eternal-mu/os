# Vita home: Vita3K and the real LiveArea / SceShell (spike, 2026-12-17)

**Verdict (updated after the shell gate 4 run): the real SceShell boots in Vita3K and draws its real LiveArea home (empty, no app bubbles yet) and stays up in 8 of 8 runs (the libpaf job crash was a thread-ordering race between two IME job queues, fixed in patch 0009). Still no for "usable LiveArea today".** *Older text follows.* **Earlier verdict (libpaf shim run): the real SceShell boots and draws but does not reach the home.** The estimate drops from XL (10+) to about 8 build steps. The first spike's wall was one missing kernel export, not the whole PAF stack: with `libpaf` run as the real module (LLE) and `ksceKernelMemcpyKernelToUser` implemented (the real `sysmodule.skprx` returns its load result through it), the real firmware 3.74 shell gets through the PAF loader, GXM setup, its IPMI server thread and database init, and draws its real cold-boot logos at 60 fps. Then it goes idle in its main loop and never opens the home or LiveArea resources. The gate after the logos is unidentified, so the wall list below is a lower bound. Patches (our code only, pinned Vita3K commit) are in `vita3k/`. **Fallback unchanged: product mode as "Vita3K, styled by us, launching Vita games": 4 steps plus hardware, heavy for low-end ARM.**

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

## Shell gate run (3 h box, about 2 h of it spent)

Goal: find what keeps the shell on its logos. Patch `0006` adds the trace aids and the one fix that worked. Result: three gates found and passed, the home is **not** reached yet.

| # | Gate | What the shell wants | What we did |
| --- | --- | --- | --- |
| 1 | Registry `/CONFIG/SYSTEM initialize` | Reads it in its start function. With 0 (default) the cold-boot parameter callback never fires, so the boot ladder never advances. With 1 it fires about 4 s after start. | `V3K_REG_INT="/CONFIG/SYSTEM:initialize=1"` (env override in `SceRegMgr`). Shipping default still open: seed the registry or make it a code default. |
| 2 | `sceSblUsGetSpkgInfo(0x17)` | A first-boot job requires the second info word to be `0x01000010` (a completely installed release firmware). Otherwise it asks `vshSblUtMgrHasComTestFlag`, and when that fails too the job result is `0x80AF0002` and the shell takes its "system software damaged" path, which never loads a home. | Our own `sceSblUsGetSpkgInfo` returns that word for kind `0x17`. After it the shell takes the normal boot path and loads `power_manage`, `telephony`, `musiccore`, `impose`, `indicator` and `audiocodec`. |
| 3 | `SceIniFileProcessor` NID `0xD5C7B3EE` | The shell expects `0x00840001` or `0x80840005`. Our guess stub returns 0, so it spun in a tight loop (541k calls in 14 s). | Add `ini_file_processor` to `lle-modules` (now `[libpaf, ini_file_processor]`). |

How the shell boots (decoded from the dumped ELF, addresses are in the shell's own image, not committed): a flag byte at the start of its data has four bits. 1 = cold-boot parameter callback ran, 2 = `power_manage` plugin loaded, 4 = on its way to `dbrecovery_plugin`, 8 = `dbrecovery_plugin` callback ran (it also creates the icon-cache singleton). A "next boot step" function walks `coldboot`, `dbrecovery`, `power_manage` plugins in order. Only when all are done and bit 8 is set does it load the home (`applauncher`, `topmenu`, `livearea`). Forcing bit 8 early (`V3K_POKE`) does load `applauncher_plugin.rco`, then crashes on the null icon-cache singleton. So the dbrecovery step has to run for real.

State at the end of the box, with all three fixes: the shell gets past the error path and loads many plugins and `ux0:id.dat` is created, but the flag byte stays 0 for 60 s and none of the boot-step functions run. The main thread stops making import calls right after `sceKernelCreateThread('SceGameGcPromoteJobQueue')` and sits running at one spot in libpaf with the new thread never starting; the six `SceShellMusicCore` threads stay created and dormant. No error is logged. The ini LLE change may also have moved the order, so whether the coldboot callback still fires with `initialize=1` is unverified.

Best next guess (do in this order):
1. Find why thread `SceGameGcPromoteJobQueue` never starts, and why the main thread parks in libpaf: `V3K_HOOKPC` on the return address after the create, plus an LwMutex/LwCond trace (those exports are blacklisted from the import trace). Likely a thread-start or a mutex in `SceKernelThread` HLE.
2. Make `sqlite` and `dbutil` LLE (their imports have no HLE, `ur0:shell/db/app.db` is never created); the dbrecovery step needs the database.
3. Flaky crash with `initialize=1`: a libpaf vtable call on a null or freed object (`PC 0x4`, `r3=0xdeadbeef`; once `Undefined instruction` in guest heap). One in a few runs; looks like a race, not investigated.
4. Still stubbed by guess: SceShellUtil, SceShellSvc, SceIpmi (about 17), SceCompatForVsh, SceNpCommonPs4, SceLsdb and the AppMgr calls `sceAppMgrGetStatusByName`, `sceAppMgrSetSystemImposeState2`.

New env vars (all debug only, in patch 0006): `V3K_LOG_NIDS` (library, NID, name and stub address per import), `V3K_TRACE_REG`, `V3K_REG_INT`, `V3K_HOOKPC` (log register state on each run of listed addresses), `V3K_COVER` (log every translated pc in a range), `V3K_PEEK`, `V3K_POKE`, `V3K_THREADS` (guest thread list: status, pc, lr).

## Shell gate 2 run (3 h box, about 1 h 10 min of it spent)

Patch `0007`. Result: the thread stall is fixed, the database layer and dbrecovery run for real, the shell loads the home's `applauncher_plugin.rco`, and it then crashes on an object that is still being built. The LiveArea is **not** drawn yet (no screenshot kept).

| # | Gate | What the shell wants | What we did |
| --- | --- | --- | --- |
| 4 | **Thread stall** (`SceGameGcPromoteJobQueue`) | Not a wait: libpaf's thread class does `if (sceKernelCreateThread(...) < 0) assert` and the assert is a `bkpt` stub, so the main thread sat on it. The create failed twice: affinity `0xF0000` (bit 19, the system core, refused as `ILLEGAL_CPU_AFFINITY_MASK`) and priority `0xE5` (a system priority above the user range, `ILLEGAL_PRIORITY`). The error was logged, buried in the trace. | Drop the system-core bit from the mask (user cores if nothing is left), fold priorities 192-251 onto the lowest user priority. `V3K_TRACE_LW` lifts the LwMutex/TLS blacklist of the import trace. |
| 5 | Registry default | With the ini LLE change the cold-boot callback still fires. | `/CONFIG/SYSTEM initialize` reads 1 by default in the patch, no env needed (`V3K_REG_INT` still adds or replaces reads). |
| 6 | Database | `sqlite` and `dbutil` as LLE (`lle-modules: [libpaf, ini_file_processor, sqlite, dbutil, common_gui_dialog]`) load and start. The shell copies its templates into place (addressbook, calendar, friends, messages, group messages, AVContent music/photo/video) and opens them through the real sqlite. It marked databases corrupt (`*.db-corrupt`, `ur0:shell/db/dbr.db-err`) because the VFS asks an IPMI service (`IPMI::Client::invokeSyncMethod`, our stub was "unimplemented") about its open file and treats anything but result 0 as corruption. | `invokeSyncMethod` (both overloads) answers success with result 0 and no output. dbrecovery's plugin then loads, runs, and stops itself normally (`module_stop` 0). `app.db` is still not created; `near.db` neither. `IPMI::Client::waitEventFlag` sleeps 2 ms instead of spinning at full speed. |
| 7 | `SceCommonGuiDialog` | `common_gui_dialog` was HLE with three unknown NIDs, and the dbrecovery plugin's call into them crashed the shell (`0x24` read). | `common_gui_dialog` as LLE: it loads and the crash is gone. |

Where it stops now: after dbrecovery the shell loads `applauncher_plugin.rco` (the first home plugin; `topmenu`/`livearea` are not opened) and the main thread faults with a read at 0x10 and 0x14, in every run. Cause, from the shell and libpaf code: a singleton factory (the callers only call it once, it runs on a `ScePafJobDefault` thread) stores the singleton pointer to a global first, and stores its inner holder (the plugin handle) only after `Plugin::LoadSync` has returned. The main thread reads `[[global]]` about 45 ms after the factory starts, finds the holder still null, and passes it to a libpaf function. So the main thread proceeds too early: it should wait for the plugin load to finish (some completion event or callback our emulation gives no or too early). The next gate is what the main thread should be blocked on there.

Flaky crash (item 4 of the plan): the null-vtable crash is a libpaf job worker (`SceImeSetupJobQueue` and similar): in the job loop `[[object]+0]+28` is called with a vtable slot reading as 4 (r0 = the job object, r4 = 0xFC, r3 = 0xDEADBEEF); it showed in 2 of the first 8 runs and in none of the last 13 (the hook perturbs timing). It looks like a use-after-free in libpaf's job object (its refcount decrement then a call on the job's owner), not a race in our stubs; not fixed.

Next gate (in order):
1. What blocks the main thread until the `applauncher` plugin object is complete (the main-thread function that loops over its plugin list calls a libpaf function whose result gates the factory use). Candidates: an event the real job system or `ScePafJobDefault` completion sets, or an AppMgr / registry notification that arrives first on hardware. The `0xD71D8245` SceShellUtil call at the start of every frame and `sceAppMgrReceiveNotificationRequestForShell` are the likely sources.
2. `app.db` creation: nothing opens `ur0:shell/db/app.db` yet. After the plugin gate, see whether the promoter creates it from installed apps.
3. Still unnamed imports hit on the way: `SceNetCtl 0xAC326DB7`, `SceShellUtil 0xBB54D049 / 0xD71D8245`, `SceNetInternal 0xA9F2277C`, `SceCommonGuiDialog` (now LLE).

New env vars in `0007`: `V3K_TRACE_LW` (include LwMutex and TLS calls in the import trace), `V3K_FULL_FAULT` (registers at every invalid access; the pc in the normal fault line is the last synced one, not the faulting instruction, use the registers and `V3K_COVER`).

## Shell gate 3 run (3 h box)

Patch `0008` (debug aids only) plus two config entries. Result: **the real LiveArea home is drawn.** Status bar with battery, the empty home page with its page curl and the notification icon, held steady. One screenshot kept in `~/private/vita-spike-shots/` (private, not in the repo). There are no app bubbles yet.

The "main thread reads the plugin holder too early" reading in gate 2 was wrong. The real cause:

| # | Gate | What the shell wants | What we did |
| --- | --- | --- | --- |
| 8 | **`activity_db` as LLE** | The singleton factory (job thread, the one the main thread later reads) calls `SceLsdb` (`livespace_db.suprx`), whose wrapper calls `SceActivityDb 0x82B45E74`. That import was an HLE stub returning 0, and Lsdb turns 0 into `0x80101003`. The factory then takes its error path and never stores the global. The main thread's init callback (libpaf calls it right after framework init) takes that global and dereferences it with no null check, so it read 0x10 and 0x14. It was never a timing race: the global stays 0 for the whole run. | `activity_db` added to `lle-modules`. Nothing else. After it the shell opens `ur0:shell/db/app.db` and dbrecovery starts filling it from the installed apps. |
| 9 | **`bXCe` as LLE** | dbrecovery parses each app's `livearea/contents/template.xml` through `ScebXCe` (NIDs `0x181EA0A6`, `0x5E4DEC29`), stubbed. The first call faulted the dbrecovery thread (read at `0xFFFFFFFB`). | `bXCe` added to `lle-modules`. dbrecovery finishes, then the shell loads `applauncher`, `topmenu` and `livearea` plugin resources and draws. |

How it was found: a hook at the factory showed it entered and left by the error path (`V3K_HOOKPC`, `V3K_COVER`); the only writer of the global is the factory's success path; the error value came back from a lib call into the Lsdb module, which returns its error when an import returns 0. `V3K_WAITMEM` (hold the main thread until the global is set) showed it never is, so waiting was not the fix. SceShellUtil `0xD71D8245` and `sceAppMgrReceiveNotificationRequestForShell` were not involved.

Where it stops now: the flaky libpaf job crash (gate 4 below) ends 3 of 8 runs about 6 s in; the other 5 of 8 reach the home and stay up for the whole 25 s. The home has no bubbles: `app.db` is created and opened, but the shell lists no installed apps (the preinstalled `vs0/app` entries are not registered as launchable, and `ux0/app` has none besides the scratch title). Unnamed imports still hit on the way: `SceShellUtil 0xD71D8245 / 0xBB54D049`, `SceNetInternal 0xA9F2277C`, `SceNetCtl 0xAC326DB7`, `0xE45E4003`, `0xCFAEB050`.

Next gate (in order):
1. The libpaf job use-after-free: it is now the main blocker for reliability. Thread `SceImeSetupJobQueue` (and its siblings) runs a job whose owner is freed (`PC 0x4` with `r3 = 0xDEADBEEF`, or a jump into `0xAFAFAFxx`, the guest allocator's freed-block fill). 3 of 8 runs, always on that thread class. Find who frees the job's owner and whether a missing wait in an HLE function (event flag, semaphore, thread delete) lets it happen.
2. App bubbles: what fills the home from `app.db`. Install a homebrew-sized test title under `ux0/app` and see whether the promoter registers it, or whether dbrecovery's pass over `vs0/app` fills the list.
3. Input: pad and touch into the shell, so the home can be moved.
4. The unnamed imports above.

New env vars in `0008` (debug only): `V3K_WAITMEM=pc:addr[:ms]`, `V3K_HOOKMEM=addr` (pointer chain on each `V3K_HOOKPC` hit), `V3K_POLLMEM=addr`.

## Shell gate 4 run (3 h box)

Patches `0009` (the fix) and `0010` (debug aids). Result: **the libpaf job crash is fixed. 8 of 8 runs reach the home and stay up 60 s** (36 more 11 s runs also clean; before, 3 of 16 and 1 of 8 died about 6 s in). The home still lists no apps, see "Bubbles" below.

### The crash

| # | Gate | What happened | What we did |
| --- | --- | --- | --- |
| 10 | **Parallel IME job queues** | The shell loads the IME plugin and wakes two job queue threads, `SceImeSetupJobQueue` (priority 149) and `SceImePredictionJobQueue` (170). Both run jobs that load the same plugin resource and share objects through reference-counted pointers. When the prediction job drops the last reference and the object is freed, the setup job calls through the freed object (vtable word is a heap pointer, so `PC` becomes 0, 4, `0xAFAFAFxx` or a heap address). A crash dump showed the control block with a strong count of 0 while the setup job's copy was alive. On the console the priority order and the wake order keep the setup job ahead. Our guest threads run in parallel (no priority scheduler) and wake in random order. | `0009`: a gate lets one job of the `Sce*Ime*JobQueue` threads run at a time, highest priority first. A job runs from its return from `sceKernelWaitSema` to its next wait; the wait for the gate is bounded to 300 ms so a job that waits for the other queue cannot deadlock. `V3K_JOBGATE=off` turns it off. 0 crashes in 44 runs. |

How it was found: `V3K_CRASHDUMP` (stack and pointer register words at the fault) showed an object whose vtable word was a heap pointer and a holder with strong count 0; `V3K_HOOKPC` on the shared-pointer deleter showed the prediction thread disposing the same address 3 ms before the setup thread faulted; `V3K_THREADS` (now with priority) showed the two queues' priorities; `V3K_TRACE_NAME=Ime` with `V3K_TRACE_IMPORTS` showed both threads running the same sequence at the same moment. Turning fastmem off (`V3K_LOGFREE`) or tracing everything hides the race (0 of 18 runs), so the aids that change timing are poor for this. Atomics were checked: exclusive stores are compare-and-swap on the host and processor ids are unique per thread, so the count was not lost to the emulation of `ldrex`/`strex`.

A general priority scheduler (strict priority on a few cores) would be the broader fix; the gate is the narrow one. If other job queue threads show the same pattern, `V3K_JOBGATE=<name text>` tries the gate on them.

### Bubbles (app.db) facts

`ur0:shell/db/app.db` after dbrecovery (schema facts only, no rows from a user's content):

- Tables: `tbl_appinfo_page` (pageId, pageNo, themeFile, bgColor, ...), `tbl_appinfo_icon` (pageId, pos, iconPath, title, type, command, titleId, icon0Type, parentalLockLv, status; primary key pageId+pos), `tbl_appinfo` (key/value rows per app, about 2000), `tbl_livearea` (titleId, org_path, style, formatVer, ... one row per app with LiveArea contents), `tbl_livearea_frame`, `tbl_livearea_file`, `tbl_uri`, `tbl_config`, `tbl_theme`, `tbl_newevent`. Triggers keep `pageNo` contiguous.
- dbrecovery fills it from the apps under `vs0:app/` (the system apps): 3 pages (one with `pageNo` -100000000, then pages 0 and 1), 17 icon rows with `iconPath` `vs0:app/<id>/sce_sys/icon0.png`, `type` 0, `icon0Type` 5, `status` 0, and 20 `tbl_livearea` rows (`org_path` `vs0:app/<id>/sce_sys/livearea/contents`). `ux0:app` titles are not added by Vita3K's install path (it writes no app.db rows); on the console the promoter does that.
- `ux0:iconlayout.ini` is created empty by the shell on each start; deleting it changes nothing.
- The shell opens every one of the 17 `icon0.png` files about 6 s in (so the icon list is read and the load jobs run) and then draws about 26 000 GXM draw calls, but the home page shows no bubbles and no page dots: an empty page frame, page curl and notification icon.

So the gate after this run is not "the database is empty". It is between "icon files opened" and "bubble drawn". Not yet checked: whether the icon textures decode (the PNG decode path), whether the bubble draw is clipped or hidden by a state flag the shell sets from an AppMgr answer, and the SQL the home runs (the shell does not import `sqlite3_prepare_v2` / `_v16` / `prepare16_v2` by their public NIDs, so the queries go through `dbutil`).

Checked and ruled out: the one `sceAppMgrLaunchAppByName` call (about 7 s in) is the remote-download system app with the `RemoteDownload` argument, not a bubble; `sceAppMgrIsNonGameProgram` runs about once per app thread start with arguments that are not an app id, and forcing its result to 1 leaves the frame pixel-identical. The shell's sqlite imports (100 of them, from `SceSqliteVsh`) have no public names, so the home's SQL cannot be read by name yet.

Unimplemented imports the home still calls (all return 0 from the stub): `sceAppMgrGetStatusByName`, `sceAppMgrGetStatusByAppId`, `sceAppMgrIsNonGameProgram`, `sceAppMgrGetAppIdByAppId`, `sceAppMgrGetSystemDataFile`, `sceAppMgrLaunchAppByName` (needed for the tap, step 3), `sceTouchActivateRegion`, `sceSharedFbGetShellRenderPort`, `scePvf*`. Each ran 1-3 times, so none is a per-bubble check.

### Next gate (in order)

1. Find why the 17 loaded icons are not drawn. Cheapest checks: capture the frame with `V3K_AUTOSHOT` right after the icon loads at a higher scale and compare to the page (are the textures black?); give `sceAppMgrGetStatusByName` an error return and see if the page changes; trace the `dbutil` calls to see the home's query and its row count.
2. Then add one `ux0:app` homebrew title (own build) with its rows in `tbl_appinfo_icon`, `tbl_appinfo` and `tbl_livearea` (copy the shape of a system app's rows), or find the AppMgr call that makes the shell run the promoter.
3. The tap: `sceAppMgrLaunchAppByName` to a Vita3K relaunch (needs the stub implemented), input via `sceTouchActivateRegion`/`sceTouchPeekRegion` and the existing aids.

New env vars (debug only, patch `0010`): `V3K_CRASHDUMP=1`, `V3K_LOGFREE=1`, `V3K_TRACE_NAME=<text>`, `V3K_LOG_LINK=0xNID`, `V3K_LOG_LIB=<text>`, `V3K_HOOKSTR=<reg>`, `V3K_NONGAME=<n>`; `V3K_THREADS` also prints priority and affinity. `V3K_JOBGATE` belongs to `0009`.

## Shell gate 5 run (4 h box)

Patches `0011` to `0014`, `tests/vita3k/make_testapp.py`, `vita3k/scripts/add_app_to_home.py`, `vita3k/scripts/run-home-flow.sh`. Result: **the home draws its bubbles and page dots, one homebrew title of ours is on it, and a tap on its gate starts the title and brings the home back when it ends.** The empty home of gate 4 was never empty: it was the start screen.

### The empty home was the start screen

- What gate 4 saw (rounded frame, page curl in the top right corner, notification icon, wallpaper) is the **start screen**. The shell builds the home behind it and draws none of it until the screen is opened, which is why 17 icon files were read and decoded but no bubble was drawn.
- Textures are fine: `V3K_TEXDUMP=2` and a guest memory dump (`V3K_MEMDUMP`) show the 17 icons as 8-bit paletted textures with real palettes and opaque alpha, uploaded and never bound while the screen is up. A draw census (`V3K_DRAWDUMP=<scene>`) shows 17 draws per steady frame while locked (wallpaper, curl, frame, status items) and 12 distinct bound textures; after opening it jumps past 40, including eight 128x128 bubble textures.
- Opening it takes a **touch drag from the page curl (about 900,70) toward the lower left**. Pad buttons, including the home button mask, do not open it. X11 key and mouse events do not reach the shell either, so touch is injected in the emulator (`V3K_TOUCH`).
- Ruled out as the gate (changed nothing): `iconlayout.ini`, `sceAppMgrIsNonGameProgram`, `sceAppMgrLaunchAppByName`, every answer of `sceAppMgrGetStatusByName`, `...ByAppId`, `sceAppMgrGetAppIdByAppId`, `sceAppMgrGetSystemDataFile` (their arguments are the shell asking about itself; a forced error return, `V3K_APPRET`, changes nothing), the 17 "NID not found" errors (they happen early, not per icon), a deleted first page, `tbl_config`, a fresh database.
- The drag is **not taken on every boot**: about one boot in two ignores it for the whole run, with no curl response. `run-home-flow.sh` starts the swipe at 20 s, repeats it, and restarts the boot (up to `TRIES`, default 5) when the bubbles have not drawn 45 s in. `V3K_TOUCH` entries starting with `l` are only live while the screen is up; entries starting with `u` count their seconds from the first drawn bubbles (30 distinct fragment textures bound), so the taps after the swipe do not depend on how long the boot took.

### One homebrew title on the home

- `tests/vita3k/make_testapp.py` builds the title from scratch (no vendor code or tools): a one-segment 32-bit ARM executable with one import, the call that ends the process, wrapped in a plain (unencrypted, uncompressed) SELF header, plus the parameter file, `icon0.png` and a LiveArea folder (`template.xml`, background, gate picture). `--dir` writes it into a data folder, `--vpk` writes an installable archive. `tests/unit/test_vita_testapp.py` parses what it makes (header fields the loader reads, the import record, the branch to the stub, the parameter file, the pictures).
- Booted alone, it loads, runs and the session ends with exit code 0 in about 0.2 s.
- The home lists a title only through its database rows. `add_app_to_home.py DB TEMPLATE NEW_ID TITLE` copies the rows of a title that is already in the user's own database (`tbl_appinfo_icon`, `tbl_appinfo`, `tbl_livearea`, `tbl_livearea_frame`) with the ids, paths and titles swapped, replaces earlier rows of the new id only, and stubs the helper functions the database's triggers call. No row layout is written down in the repo. The title lands on the last position of the page it is told to use; the bubble draws and opens its LiveArea with our gate picture.
- Text is missing everywhere (status bar, dialogs, labels): `scePvf*` is all stubs. The system `.pvf` fonts are plain OpenType (CFF) and load in FreeType, so a Pvf layer on FreeType is the next piece for labels. Faking only the handles (`V3K_PVF=2`) sends the shell into a scan of every character that runs for minutes.

### Tap, launch, return

- Tap a bubble: the LiveArea opens (a first-time help dialog appears; its close button is at about 138,182). Tap the gate (our gate picture is centered, about 450,255): the shell calls `sceAppMgrLaunchAppByPath4` with the title id, then polls `sceAppMgrGetProcessIdByAppIdForShell` (stub, returns 0; the shell does not need a real answer to start the title).
- Patch `0012` implements the launch call: it ends the process with a relaunch request for that title id, and the SDL session boots it in-process. With `V3K_HOME_APP=<title id>` the session boots the home again when a title started from it ends. The logs of one run: launch call, `Booting game` for the test app, `Returning to the home`, `Booting game` for the home, start screen drawn again.
- Patch `0013` was needed for that: the stub server's run loop (10 system server threads) never returned when its thread was removed, so the session hung in shutdown. `V3K_LOG_SHUTDOWN=1` names the step or the threads that do not end.
- The home comes back as a fresh boot, on the start screen. Keeping the shell alive behind the title (suspend, resume at the same page) is not done.

New env vars (debug only): `V3K_TEXDUMP=1|2`, `V3K_TEXDUMP_DIR`, `V3K_DRAWDUMP=<scene>`, `V3K_MEMDUMP=addr:len@secs=/path`, `V3K_LOG_ARGS=name,name`, `V3K_APPRET=<n>`, `V3K_PVF=1|2|3`, `V3K_PAD=t0-t1:mask,...`, `V3K_TOUCH=t0-t1:x,y,...` (prefix `l` or `u` per entry), `V3K_HOME_APP`, `V3K_LOG_SHUTDOWN` (table in `vita3k/README.md`). `run-shell.sh` passes them into the container and takes `V3K_TITLE=<id>` to boot another title.

### Next gate (in order)

1. A real `scePvf*` on FreeType (labels, status bar, dialogs), so the home reads as a home.
2. Open the start screen every boot: find what the shell checks (it ignores half the swipes), or start the home with the screen already open; today the swipe is retried by the script.
3. Keep the shell running behind a launched title and return to its last page (suspend and resume in the session loop), and real answers for `sceAppMgrGetProcessIdByAppIdForShell`, `sceAppMgrActivateApp` and the frame capture call (all stubs).
4. Rows for a real library of titles: the promoter path or a rows writer driven by Vita3K's apps list, instead of copying a template title.

## Estimate to a usable LiveArea

| Step | Runs |
| --- | --- |
| 1. Find and satisfy the gate after the logos (names for the polled NIDs, the notification that loads the top menu) | 1-2 |
| 2. Home and LiveArea bubbles drawn from the user's app database: drawn for system apps and one added title (rows copied from a template title); rows from installed apps left | 1 |
| 3. Launch a title from the shell and come back (AppMgr launch to a Vita3K relaunch in the SDL frontend): done with a fresh shell boot on return; shell kept alive and resumed is left | 1 |
| 4. Input and touch for the shell's privileged ports: touch works through the region peek stub; the start-screen swipe is flaky; labels need a Pvf layer on FreeType | 1-2 |
| 5. Pin, package for aarch64, EternalOS mode manager, overlay and Close (same shape as the PSP estimate) | about 2 |
| 6. Hardware pass on a Duo-class ARM device (RG DS class is not realistic) | 1-2 |

**About 8 build steps to a usable LiveArea, 12 or more in the bad case.** Step 1 is now partly paid: three gates passed in one run, but the shell is still short of its home and the next stall (thread start, then the database) is a different kind of problem than a missing notification. So step 1 stays 1-2 steps and the risk moves to step 2 (database via LLE sqlite/dbutil). The "needs a working IPMI service layer" case has not shown up yet. Decision point: the thread stall and the database/dbrecovery step are done in one step (see "Shell gate 2 run"); the next gate is a main-thread/plugin-load ordering problem, not a missing service.

## Touch and input

- Front touch is handled in source: `SDL_EVENT_FINGER_*` in the SDL frontend (`sdl-frontend/src/session.cpp`) and in the Qt `main_window.cpp`, mapped to Vita front touch; mouse also maps to touch, and `keyboard-gui-toggle-touch` (T) toggles. Not exercised on the shell: no touchable UI came up. The shell calls `sceTouchPeekRegion`, which Vita3K only stubs (region ignored), so home-screen touch would need real region handling (step 4).
- Gamepad: Vita3K detected the Deck pad ("Steam Deck Controller", motion supported).
- Single screen: Vita is one screen; the Vita3K window at 960×544 is 1× native, no second-screen issues.

## Capture and performance

Vita3K's own screenshot (`V3K_AUTOSHOT`, patch 0005) captures the shell; an X-root grab of a Vulkan window is black. Captured frames (private only, never published): the first logo, a second logo, then black. The home never drew, so there is nothing to show beyond that.

FPS, from the display queue: **60 fps for the splash on lavapipe (software Vulkan, Xvfb) and on the Deck GPU (RADV VANGOGH via the host's headless gamescope, per-second counts 47, 60, 60, 60, 60, 60, 28 over the 6 s splash).** The splash is the only animation, so there is no steady-state home FPS. Vita3K is a desktop-class emulator (Dynarmic CPU, Vulkan renderer with shader recompilation). It publishes an aarch64 AppImage and an Android APK, so Duo-class devices are conceivable; the RG DS class is not realistic.

## If we still want a Vita home

Use Vita3K's own list/LiveArea (Qt frontend) as the home and launch installed titles, treating it as a "Vita library" rather than the real Vita home. Needs: pin and package (S), control socket/liveness plus overlay and origin-aware Close (M, Qt `main_window.cpp` seams, `--frontend sdl` for a plain window), game index/install via `--installed-path` and VPK/zrif handling (M), touch zones (S). **About 4 steps plus hardware.** Honest label: not the real Vita home.

## Open

- What finishes the boot ladder after the three gates above (thread stall, then the dbrecovery step). Everything else in the estimate depends on it.
- The unresolved private NIDs need names; the public database has none of them.
- Qt app list not captured; Vita titles not run (no game files provided). Home screens must be real ones, so the "Vita3K list as home" fallback stays labeled as a library, not the real Vita home.

## Reproduce

`vita3k/README.md` (pinned commit, patch set, container, scripts, scratch-title setup for the shell). Earlier probes: `docs/spikes/psp-vita-scripts/v3k.sh`, `v3kapp.sh`, `sysapps.sh`. Paths assume `~/private/vita-spike`.
