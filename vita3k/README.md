# Vita3K patch set for the LiveArea shim spike

Our own patches on top of Vita3K (GPLv3) master, pinned in `PIN`. They contain only our code and
NIDs; no firmware, Sony code or assets. The user's firmware and every screenshot stay under
`~/private/` and never enter the repo. See `docs/spikes/vita-home.md` for results.

| Patch | What |
| --- | --- |
| 0001 | Debug env vars: `V3K_TRACE_IMPORTS` (log every import call), `V3K_DUMP_ELFS` (dump relocated modules) |
| 0002 | `ksceKernelMemcpyKernelToUser`: the real `sysmodule.skprx` returns the libpaf load result through it. This one export is what cleared the "PAF PRX Loader failed" wall |
| 0003 | Server side of the IPMI stub (create/estimate plus a vtable whose run slot sleeps), shared framebuffer allocated as a CDRAM memblock so `sceGxmMapMemory` accepts it, `V3K_TRACE_ARGS` |
| 0004 | Host-crash fixes: null-safe `sceClibStrncpy`, bounded `sceClibStrnlen` |
| 0005 | `sceAppMgrGetAppMgrState` zero-fills, `V3K_AUTOSHOT=<secs>` periodic screenshots in the SDL frontend |
| 0006 | Shell gate: `sceSblUsGetSpkgInfo` answer for kind 0x17 (the fix for the shell's "damaged" error path), debug env vars `V3K_LOG_NIDS`, `V3K_TRACE_REG`, `V3K_REG_INT`, `V3K_HOOKPC`, `V3K_COVER`, `V3K_PEEK`, `V3K_POKE`, `V3K_THREADS` |
| 0007 | Shell gate 2: the system-core bit and system priorities in thread creation (the thread stall), `/CONFIG/SYSTEM initialize` read as 1 by default, `IPMI::Client::invokeSyncMethod` answers success, `waitEventFlag` sleeps, `V3K_TRACE_LW`, `V3K_FULL_FAULT` |
| 0008 | Shell gate 3: debug aids `V3K_WAITMEM=pc:addr[:ms]` (hold a guest thread at a pc until a guest word is non-zero), `V3K_HOOKMEM=addr` (print a pointer chain at each `V3K_HOOKPC` hit), `V3K_POLLMEM=addr` (log changes of a guest word) |
| 0009 | Shell gate 4: the IME job queue threads (`Sce*Ime*JobQueue`) run one job at a time, highest priority first (bounded wait of 300 ms). Fixes the libpaf job crash; `V3K_JOBGATE=off` disables it, `V3K_JOBGATE=<text>` gates other job queue threads by name |
| 0010 | Shell gate 4: debug aids `V3K_CRASHDUMP=1` (stack and pointer-register dump when the guest jumps to unmapped code), `V3K_LOGFREE=1` (ring of heap writes, printed for the crashing objects; turns fastmem off), `V3K_TRACE_NAME=<text>` (limit `V3K_TRACE_IMPORTS` to threads with that name), `V3K_LOG_LINK=0xNID` and `V3K_LOG_LIB=<text>` (where import stubs point), `sceAppMgrLaunchAppByName` and `sceAppMgrIsNonGameProgram` log their arguments (`V3K_NONGAME=<n>` stores n through the last pointer), `V3K_HOOKSTR=<reg>` (print the C string at a register on each `V3K_HOOKPC` hit), priority and affinity in `V3K_THREADS` |
| 0011 | Shell gate 5: debug aids `V3K_TEXDUMP=1\|2` (log each uploaded and bound texture; `2` also writes the first mip to `V3K_TEXDUMP_DIR`), `V3K_DRAWDUMP=<scene>` (every draw of one scene: surface, clip, viewport, program, textures), `V3K_MEMDUMP=addr:len@secs=/path` (write a guest range once), `V3K_LOG_ARGS=name,name` (log r0 to r3 of those imports), `V3K_APPRET=<n>` (return value of the app manager status calls), `V3K_PVF=1\|2\|3` (log or fake the font library), `V3K_PAD=t0-t1:mask,...` and `V3K_TOUCH=t0-t1:x,y,...` (scripted pad buttons and front-panel touches, times in seconds since the first read) |
| 0012 | The app manager's launch call (`sceAppMgrLaunchAppByPath4`) ends the process and starts the named title; with `V3K_HOME_APP=<title id>` the session starts that title again when the launched one ends |
| 0013 | The stub server's run loop (`SceIpmiServer_run`) returns when its delay ends early, which is how a removed thread ends, so the process can shut down (without it the session hangs when the home starts a title) |
| 0014 | Shell gate 5: debug aids `V3K_TOUCH` entries that start with `l` (live only while the start screen is up) or `u` (seconds counted from the first drawn bubbles), and `V3K_LOG_SHUTDOWN=1` (names the shutdown step or the threads that do not end) |

IPMI export names in 0003 are inferred from call patterns, not from published symbols.

## Reproduce (Linux with podman; the build runs in an Arch container)

1. `podman build -t localhost/v3k-build -f vita3k/container/Containerfile vita3k/container`
2. `vita3k/scripts/fetch-and-patch.sh` (clone at `PIN`, apply patches to `~/private/vita-spike/src/v3k-src`)
3. `vita3k/scripts/build.sh` (`bld.log` last line `done=0`)
4. Install the user's firmware with the container's `Vita3K --firmware <PSVUPDAT.PUP>` then `<PSP2UPDAT.PUP>` (same data dirs as `run-shell.sh`).
5. Make the shell bootable: create `ux0/app/SHELL0001/` in the data dir, copy `vs0/app/NPXS10015/sce_sys` into it and `vs0/vsh/shell/shell.self` as `eboot.bin`.
6. `vita3k/scripts/run-shell.sh 30 shell.log`. The log says "Game started: Settings (SHELL0001)" and screenshots land in `xdg/Vita3K/screenshots/`.

Config needed in `xdgc/Vita3K/config.yml`: `modules-mode: 2` and `lle-modules: [libpaf, ini_file_processor, sqlite, dbutil, common_gui_dialog, activity_db, bXCe]`. No env var is needed for the registry any more (patch 0007 makes `/CONFIG/SYSTEM initialize` 1 by default).
RADV works only with a real display (the Deck's headless gamescope plus the host X socket); Xvfb gets lavapipe.
