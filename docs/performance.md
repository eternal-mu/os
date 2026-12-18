# Performance review: EternalOS on the RG DS

Measured 2026-12-16 on the maintainer's rc0 card over `ssh rgds-rocknix`, read-only, HOME idle (the Azahar HOME Menu, no game), 14-25 min after boot,
4 cores (policy0 `performance`, max 1.608 GHz), 70 C, 1.4 GB available, no swap use. Plus code reading and the host unit tests. Boot/HOME/mode-switch
numbers below the boot row are single samples.

## 1. Where the CPU goes (HOME idle, per second, one core = 100%)

| Consumer | Number | How measured | Verdict |
|---|---|---|---|
| Azahar `EmuThread` | 93% | per-thread `/proc/<pid>/task/*/stat` ticks over 10-20 s | HOME is emulator-bound. The single biggest cost; see 5.1 |
| Azahar `VulkanWorker` / `mali-cmar-backend` | 26% / 16% | same | GPU command submission for HOME's 3D scene |
| sway | 14% (stime 63% of it) | ticks over 20 s | Two 640x480 outputs at 60 Hz fed by Azahar; see 5.4 |
| **sysbridge children (nmcli, ip, rfkill)** | **22%** | `cutime+cstime` of pid 475 = 253 s in ~19 min | **Fixed here (2.1)** |
| sysbridge itself | 7.5% (86 s / 19 min) | `/proc/475/stat` | Audio thread 2.2%, rest request handling and forks. 2.1, 2.4 |
| NetworkManager + wpa_supplicant + dbus-daemon | 4.5% + 1.9% + 3.6% (sampled 6.6% total in 30 s, pid CPU 69 s + 29 s + 56 s over 24 min) | `ps` TIME | Caused by the scan loop; see 2.2 |
| dw-mci (SDIO Wi-Fi) interrupts | 5,585 IRQ/s average, bursts of 16-20k/s every 7 s, 18/s between | `/proc/interrupts` irq 66, 1 s steps | The rescan every 6 s; all on CPU0. Fixed here (2.2) |
| `usbnet.sh` supervisor children | 2% (22 s / 19 min) | `cutime+cstime` of pid 352 | Proposal 5.3 |
| `bench-failsafe.sh` | 1.2% (14 s) | same, pid 297 | Bench-only; check the flag file is absent on release cards (5.3) |
| usbbridge `wifi.py` + children | 2% (22 s: 7 own, 13 children) | pid 563 | `ip` every 3 s; fixed here (2.3) |
| CPU pressure | `some` avg10 12-16% | `/proc/pressure/cpu` | Azahar threads queueing on 4 cores, mostly CPU0 IRQs |

Load average 4.0 at idle is Azahar (about 1.6 cores) plus the rows above; nothing else is near a core.

## 2. Fixed (each tests-first). Round 1: `tests/unit/test_perf_polling.py`, red 11/12 then green 12/12. Round 2 (2.5-2.11): `tests/unit/test_perf_round2.py` and the files named per row

| # | Finding | Measured | Cost | Fix |
|---|---|---|---|---|
| 2.1 | Every `wifi.status` forked 3-4 times (`nmcli device` to find the interface twice, `nmcli device show`, `rfkill`, plus `nmcli wifi list` when linked) and Azahar's `NetBridge` asks `wifi.status` + `settings.all` every second (`azahar/patches/0001-sysbridge-hle.patch`). `nmcli` costs 78 ms CPU per call on this SoC (`rfkill` 5, `ip` 8, `true` 3 ms) | 2.5 nmcli forks/s seen from sysbridge (49 in 20 s); 253 s of child CPU in 19 min | 22% of one core | `NMWifi`: the interface name is found once and kept; `status()` is cached for 3 s (`STATUS_TTL`) and dropped by connect, disconnect, enable, slot set/delete. A one-second poll is now about 0.7 forks/s |
| 2.2 | The background rescan ran `nmcli ... --rescan yes` every 6 s whether anyone read the list or not. With the card disconnected the SDIO radio (`rtw88_8821cs`) was busy about 85% of the time: IRQ bursts every 7 s, wpa_supplicant 1,164 wakeups/s, NetworkManager and dbus churn ("Reject scan trigger since one is already pending" in the journal). A rescan also takes the link off-channel, which hurts online play | IRQ trace `5111 3663 3241 2389 54 16632 8916 4557 3663 3260 1850 18 16597 ...` per second | NM+wpa+dbus ~10% of a core, CPU0 IRQ load, Wi-Fi latency spikes | `Bridge`: the loop rescans every 120 s (`SCAN_IDLE_S`) until a `wifi.scan` read arrives, then every 6 s for 60 s (`SCAN_ACTIVE_FOR`). The first read after idle wakes the loop at once and gets the cache as it is; reads while active do not hurry it |
| 2.3 | `dev.loop`, `connect.loop` (5 s) and usbbridge `wifi.py` (3 s, two interfaces) forked `ip -4 -o addr show` for the interface address | `ip` 8 ms CPU, about 1.2 forks/s | ~1% of a core | `iface_addr` uses `SIOCGIFADDR` (no fork) when no runner is injected |
| 2.4 | `EvdevJack.read` (audio thread, every 0.3 s) opened and closed the evdev node on every poll | 1,000 reads = 6.4 s CPU, 44.6 ms wall each (open of an evdev node is the cost) | 2.2% of a core, 3.3 wakeups/s | The descriptor is kept open between polls and reopened after an `OSError` |
| 2.5 | (was 5.2) Azahar `NetBridge` asked `wifi.status` and `settings.all` every second | 1 request pair/s from Azahar | a fork-free `settings.all` still costs a thread per request; `wifi.status` is the fork when the 3 s cache is cold | `NetPoll` (`azahar/overlay/src/core/eternalos/net_poll.h`, wired into `NetBridge::Run` in `0001-sysbridge-hle.patch`): `wifi.status` every 3000 ms, a new in-memory `settings.rev` counter (`Store.rev`, bumped by every accepted `settings.set`) every 1000 ms, and `settings.all` (which now also returns `rev`) only when it moved, so volume and brightness still follow Linux within 1 s. A sysbridge without `settings.rev` is refetched on the 3 s cadence. Tests: `SettingsRev` (4) and `tests/azahar/net_poll_test.cpp` (15 checks, in `tests/azahar/run.sh`); the patched `ac_net.cpp` was syntax-checked against the pinned tree, not built |
| 2.6 | (was 5.3) the `usbnet.sh` supervisor forked `ip` (x2), `ss`, `awk`, `grep`, `tr`, `cat` and a subshell per listener every 5 s | 22 s of child CPU in 19 min | ~2% of a core | `devices/rgds/boot/eternalos-usbnet.sh`: `has_addr` (`/sys/class/net` + `/proc/net/fib_trie`), `listening` (`/proc/net/tcp`, `tcp6`, state 0A, port 0016), `ensure_ll6_listeners` (`/proc/net/if_inet6`, pid files named by the 32 hex digits, `read` not `cat`) are shell builtins, same checks and same recovery, interval still 5 s; only the `sleep` remains. The link-local listeners are now started on the uncompressed form (`fe80:0:0:0:80ba:1cff:fe92:78b1%usb0`), and `has_addr` is per local address, not per interface (fib_trie has no interface names). `bench-failsafe` was already conditioned: `eternalos-bench-failsafe.service` has `ConditionPathExists=/run/eternalos/boot/eternalos/bench-failsafe` and only `tryboot.sh` writes that flag, so on a release card systemd never starts it (the device sample was a bench card). Tests: `tests/unit/test_rgds_usbnet_ssh_listeners.py` (14: fake sysfs/procfs, `ip ss awk grep tr cat sed cut head` as trapped fakes, the unit condition, the flag's single writer) |
| 2.7 | (was 5.5) the audio thread read the jack every 0.3 s; localplay and motion woke 4 times a second with their setting off | 3.3 wakeups/s + 4.65 + 4 | ~2% of a core | `EvdevJack.wait`: `select` on the open evdev fd, wakes on `EV_SW`, re-reads the switch at least every 30 s, and falls back to the 0.3 s poll while the node is missing or dead (`Audio.wait_change`). `localplay.Service` idle wait is `idle_poll` (4 x poll = 1 s) while the setting is off, `motion` waits `IDLE_WAIT_S = 1.0` with no subscriber (a DSU packet still wakes its `select`). Tests: `JackEvents` (7), `IdleWaits` (3) |
| 2.8 | (was 5.6) `kiosk.service` waited for `NetworkManager.service` two ways: `systemd-user-sessions.service` is `After=network.target`, and `sysbridge.service` (`Before=kiosk`) was `After=NetworkManager.service` | 2.35 s on the critical path | about 2 s to HOME | `stage/overlay/etc/systemd/system/systemd-user-sessions.service.d/10-eternalos-no-network-wait.conf` resets `After=` to the stock list minus `network.target`; `sysbridge.service` is `After=dbus.service` only. NetworkManager still starts (enabled), the first-boot Wi-Fi hook retries `slot_set` for up to 60 s (`Bridge._onboard_wifi_now`), and every other Wi-Fi path already retries. Tests: `tests/unit/test_boot_units.py` (8: parsed units and drop-ins, no network ordering on kiosk or anything `Before=kiosk`, the stock ordering kept, NetworkManager still enabled and wait-online masked, the retry). **The 2 s gain is not measured: needs D5.** |
| 2.9 | (was 5.7) the idle 120 s rescan ran while the link was up | an off-channel scan every 2 min while online | online-play latency, radio busy seconds | `Bridge.scan_once`: skipped while nobody reads `wifi.scan` and `NMWifi.link_up()` (`/sys/class/net/<if>/operstate == up`, no fork) is true; a `wifi.scan` read makes the loop active and it scans at once. Backends without `link_up` count as not linked. Tests: `LinkedAwareScan` (6) |
| 2.10 | (was 5.8) every status and scan forked `rfkill` | 5 ms CPU per call | under one fork per 3 s after 2.1 | `NMWifi._rfkill_sysfs` reads `/sys/class/rfkill/rfkillN/{type,soft,hard}` (the interface's own radio, else every `wlan` one); `main()` passes `rfkill_dir=RFKILL_SYS`, no directory falls back to the command. Block and unblock still run `rfkill`. Tests: `RfkillFromSysfs` (7) |
| 2.11 | (was D9) no profiler on the image | n/a | n/a | `image/packages-dev.txt` (`linux-perf`: 3.5 MB download, 11 MB installed plus libraries; `py-spy` is not in Debian 13 and a pip wheel would be an unpinned download). `DEV_TOOLS=1 image/build-system.sh` adds it and writes `system-<arch>-dev.img`; the default build never reads the file, and `tools/release check` / `check_artifact` refuse `perf`, `py-spy` and `perf-core` in any image unless `--allow-dev-tools` (only the DEV_TOOLS branch of the script passes it). For Python frames run the process with `PYTHONPERFSUPPORT=1`. Tests: `DevTools` (7). Not built: needs a `mmdebstrap` run (D9) |

Expected effect on the same HOME-idle sample: about 30% of one core less (~7% of the SoC) and the SDIO IRQ storm gone. Round 2 (2.5-2.10) takes roughly another 3-4% of a core (usbnet supervisor ~2%, jack/localplay/motion wakeups ~2%, the 3 s `wifi.status` cadence and the skipped scans a little more) and about 2 s off boot-to-HOME (2.8). Estimates from the same measurements; none confirmed on the device (checklist D1-D13).

## 3. Boot, mode switch, I/O, memory

| Area | Number | Source |
|---|---|---|
| Boot | 9.19 s: kernel 2.53 s + userspace 6.66 s (`systemd-analyze`); `kiosk.service` starts at 9.1 s of uptime | `systemd-analyze`, `journalctl -o short-monotonic` |
| Critical path | `NetworkManager.service` +2.35 s sits on it (`kiosk` waits on `systemd-user-sessions`, which waits on `network.target`); `eternalos-applets` 1.66 s, `user@1000` 1.2 s, `eternalos-music-sync` 0.73 s, `eternalos-games-sync` 0.62 s run beside it | `systemd-analyze blame`, `critical-chain` |
| First HOME frame / mode-switch time | steady-state boot (clean rc card, 2026-12-17): kernel 2.73 s + userspace 6.84 s = 9.58 s; `kiosk` starts at 9.5 s; takeover +11 s, Azahar start +16 s, HOME's first service call (`fade`) +29 s, `home-frame` written right after (needs the RG DS `splash.conf`, section 7). Mode switch (`mode.switch`, first bright frame): ds<->dsi 6.5-8.5 s, dsi->3ds 15.1 s, ->twilight 7.9 s, the first ever DS->DSi 13.1 s (NAND copy); the reply itself returns in 0.2 s | section 7 (D5, D6) |
| Python start-up | `import sysbridge` 34 ms on x86 (bare python 8 ms), `crashwatch` 14, `buttons` 16; about 5x on the A55, once per boot. Heaviest import is `urllib.request` (6 ms, via `ota.transfer`). Not worth lazy-loading | `python3 -X importtime` |
| Memory | sysbridge 31 MB RSS, usbbridge `wifi.py` 25 MB, rescue 12 MB, NetworkManager 20 MB, Azahar 1.37 GB; 1.4 GB available, swap (zram) unused | `ps`, `free` |
| SD card I/O | 79 MB written in the first 24 min (66 KB/s average, 1,109 write ops), 140 MB read; both partitions mounted `noatime` | `/proc/diskstats` |
| Logs | journal 16 MB on disk, 39 lines in 5 min at idle, 35 of them from `wpa_supplicant` scan-rejects (gone with 2.2) | `journalctl` |
| Timers | systemd: `dpkg-db-backup` daily, `systemd-tmpfiles-clean` daily. No other timers | `systemctl list-timers` |
| GPU | `simple_ondemand` at 800 MHz (max); CPU `performance` at 1.608 GHz | `/sys/class/devfreq`, cpufreq |

## 4. Every sysbridge loop and its idle cost

Thread wake rates are from `voluntary_ctxt_switches` deltas over 20 s; the hot-thread attribution came from timing `EvdevJack.read` on the device.

| Loop | Interval | Idle cost | Status |
|---|---|---|---|
| Scan loop | 6 s, now 120 s idle, skipped while linked | 3 `nmcli` + `rfkill` per scan, radio busy seconds | fixed (2.2, 2.9, 2.10) |
| Audio jack poll | 0.3 s | was 6 ms CPU per poll | fixed (2.4); event-driven now (`select` on the evdev fd, 2.7), a safety re-read every 30 s |
| Localplay UDP service | 0.25 s (4.65 wakeups/s) | 1 s wait while the setting is off (2.7), 0.25 s while on | fixed (2.7) |
| Motion DSU server | 1 s select while no subscriber (was 0.25 s; a packet wakes it) | tiny | fixed (2.7) |
| Supervisor | 3 s | tiny | leave |
| crash loop | 5 s (`ingest` + `sweep_cores`) | 0.12% of a core (106+35 ticks in 19 min) | leave |
| dev / connect / adb loops | 5 s | `ip` forks (fixed, 2.3); adb runs `systemctl is-active` per tick only while on | leave |
| Reports loop | 120 s | none | leave |
| Sleep monitor | 20 s | one sysfs read | leave |
| Request handler | 47 wakeups/s on the main thread | Azahar: `app.poll` 2/s, now `settings.rev` 1/s + `wifi.status` every 3 s, `settings.all` only on change, thread per request | fixed (2.5) |
| crashwatch, buttons, music, art, OTA check | not resident at HOME idle (`crashwatch` only wraps Azahar, 0 CPU) | | no cost to fix |

## 5. Proposals still open (risky or need a device A/B), ranked by impact x risk. 5.2, 5.3 and 5.5-5.8 are done: section 2.5-2.10

| # | Proposal | Impact | Risk | Why not done here |
|---|---|---|---|---|
| 5.1 | **HOME is 93% of one core.** Try, one at a time on the card: `cpu_clock_percentage` 100 -> 70-80 for HOME only; `frame_limit` 100 -> lower while HOME is idle; `texture_filter` and `resolution_factor` are already minimal. CPU governor `performance` is right while EmuThread is the bottleneck; `ondemand`/`schedutil` could cut heat (70 C at idle) but risks HOME hitching | high | medium (HOME animation speed, timing bugs in HLE) | needs frame-time A/B on the device |
| 5.4 | sway uses 14% (63% of it system time) to composite two panels. Check `output ... max_render_time` and whether the idle HOME scene submits a new frame every vsync; a frame-callback driven cap in Azahar (5.1) reduces this too | medium | medium | needs a `perf`/trace run on the device (a dev image with `perf` is 2.11, D9) |

## 6. Device checks for the next free window

| # | Check | Confirms |
|---|---|---|
| D1 | HOME idle 5 min after a fresh boot with this branch: sysbridge `cutime+cstime` growth over 5 min (expect under 10 s, was 66 s), nmcli forks seen from pid of sysbridge (expect under 0.3/s) | 2.1 |
| D2 | `/proc/interrupts` irq of `dw-mci` (SDIO) 1 s trace while disconnected: no 16k bursts, near 20/s; `ps` TIME growth of NetworkManager, wpa_supplicant, dbus-daemon halved or better | 2.2 |
| D3 | Open the 3DS Internet settings and run a search: the list shows the network within 1-2 s of the first press (first read after idle gets the cache, then the loop rescans); a second press shows fresh data | 2.2 behaviour |
| D4 | Plug and unplug headphones: the route flips within 0.3 s; unplug the jack node (`rmmod`) is not needed, but check the thread no longer shows 6 ms/poll (sysbridge thread ticks over 60 s under 1%) | 2.4 |
| D5 | First-frame time: `journalctl -o short-monotonic` from boot to `/run/eternalos/home-frame`; record with and without 2.8. **Needs fresh numbers**; also confirm Wi-Fi still joins after a boot where sysbridge now starts before NetworkManager (first boot with a saved network, and the first-boot hook with none) | 2.8, boot-to-HOME |
| D6 | Mode switch time between homes (`mode.switch`) before and after. **Needs fresh numbers** | mode switch |
| D7 | 5.1 A/B: HOME with `cpu_clock_percentage` 100 vs 80 and `frame_limit` 100 vs 60; EmuThread %, sway %, temperature after 10 min, and a by-eye check of scrolling smoothness | 5.1, 5.4 |
| D8 | GPU governor A/B (`simple_ondemand` vs `performance`) on HOME and in one game: `VulkanWorker` %, frame pacing | GPU governor choice |
| D9 | Build a dev image (`DEV_TOOLS=1 image/build-system.sh` -> `system-arm64-dev.img`, 2.11), boot it, `perf top -t <tid>` on a sysbridge thread with `PYTHONPERFSUPPORT=1`; confirm the default build and a release check have no `perf` | 2.11 |
| D10 | Confirm `/flash/eternalos/bench-failsafe` is absent on a release card (2.6): the unit never starts without it | 2.6 |
| D11 | Jack and polling after 2.5-2.7: plug and unplug headphones (route flips at once, no 0.3 s poll: sysbridge audio thread wakeups under 1/s idle); change volume and brightness from a hardware key and watch the 3DS HOME follow within 1 s; `strace -c -f -p <usbnet pid>` for 60 s shows no `execve` but the 12 `sleep`s | 2.5, 2.7, 2.6 |
| D12 | Linked-aware scan and rfkill (2.9, 2.10): while connected, no `--rescan yes` for 5 min and no `rfkill` execs from sysbridge; open the 3DS Internet settings, the list appears at once; switch Wi-Fi off and on in Settings: status follows | 2.9, 2.10 |
| D13 | `preflight` case R (qemu) with the new `eternalos-usbnet.sh`: the rescue listener and ssh on the USB link still answer, and `usbnet: ssh also on fe80:0:0:0:...%usb0` is in the serial log (needs the Mac, `devices/rgds/preflight.sh`) | 2.6 |

## 7. e2e device measurements (2026-12-17, RG DS; single samples)

Card built from main plus `eternalos-rgds-e2e-main` (clean pinned Azahar tree, preflight PASS 125), HOME idle after 60 s, Wi-Fi not joined.

| What | Result |
|---|---|
| D5 boot to HOME | kernel 2.73 s + userspace 6.84 s = 9.58 s (before 9.19-9.3 s: within noise, the sysbridge/NetworkManager ordering change of 2.8 is not visible in the total); `kiosk` 9.5 s, Azahar start +16 s, HOME running +29 s (Azahar's own HOME load dominates, not systemd) |
| D6 mode switch | see section 3 row; slowest is dsi->3ds 15 s (Azahar cold start), ds<->dsi 6.5-8.5 s (melonDS) |
| D7 `cpu_clock_percentage` 100 vs 80 | **no effect**: Azahar 150.2% vs 150.6%, EmuThread 94.2 vs 94.6, temperature 73.3-73.9 vs 71.1-73.3 C. The setting does not slow HOME's emulation loop; leave it at 100 |
| D7 `frame_limit` 100 vs 60 | Azahar 150.2% -> 109.0% (EmuThread 94 -> 68, VulkanWorker 26 -> 19), sway 14.0 -> 9.7%, about 4.5 C cooler. **It is an emulation speed cap**, so HOME animation runs at 60% speed: smoothness not judged by eye. Recommendation: do not ship a global cap; the lever is frame pacing (present only when HOME's scene changed, proposal 5.4), which needs an Azahar change |
| D8 GPU governor `performance` | no effect: 151.3% vs 150.2%, the GPU was already at 800 MHz under `simple_ondemand`. Leave the governor alone |
| HOME idle CPU (60 s) | Azahar 146% (EmuThread 92, VulkanWorker 25, mali-cmar 15), sysbridge 21% (own 15, children 6), sway 13%, NetworkManager 1.3%, wpa_supplicant 0.5%, dbus-daemon 1.1%, bench-mute 4.2%, bench-failsafe 1.2%, temp 68-69 C. `usbnet.sh` not in the top list now |
| sysbridge motion | the DSU stream ran at 100 Hz and found no IMU (sysbridge 30% at HOME idle before): fixed with the split accel/gyro IIO devices, cached fds, a 5 s rescan and a 60 Hz tick: 18% then (own 15%). `docs/input.md` said nothing runs outside a motion game: untrue, Azahar always subscribes. Open: gate the stream on a motion game, or use IIO buffer mode |
| `firstframe` | on a device with no `splash.conf` it probed the wrong grim output forever (24% of a core with the fade-marker fix, 1.9% before); with the RG DS `splash.conf` (DSI-2/DSI-1) it writes `home-frame` once and exits |

## 8. DSi Menu and DS/DSi games on the RG DS (2026-12-17, melonDS; single runs on the maintainer's card)

Report: the DSi Menu and DS/DSi games feel slow. Measured on the running card (HOME = DSi Menu, 4 cores `performance` at 1.992 GHz, 61-68 C, no throttling). fps is melonDS's own window-title counter (`[fps/60]`), EmuThread % from `/proc/<pid>/task/*/stat`, PCs sampled with a ptrace sampler on an unstripped cross build of the pinned melonDS (same patches) and symbolized offline.
The DSi Menu runs 57-60 fps for its first minute, then settles into a heavier scene (the same screen, the carousel idle) at **26-27 fps** with EmuThread at 100%. Everything below is that scene.

| # | Cause | Evidence | Fix | Gain |
|---|---|---|---|---|
| 1 | **JIT never enabled.** The generated `melonDS.toml` has no `JIT.Enable`; melonDS defaults it to false, and the binary has the JIT compiled in | toml had no `[JIT]`; interpreter (`ARMv5::Execute`, `CodeRead32`, `JumpTo`, ARM7 `Execute`) is ~40% of EmuThread samples | `modelib.build_config` writes `JIT.*` (`modes.json` `melonds.jit`, tests `EmulationSpeed`). **Done** | DSi Menu scene 26-27 -> **42 fps** (real launch path, bind-mounted `modelib.py`, 20 s series 41-44); ARM-bound games gain more (no game ROM on the card to measure) |
| 2 | **Software 2D renderer on the emulation thread.** With the JIT on, `SoftRenderer2D` + `GPU2D` are 40% of EmuThread (`DrawBG_Text` 17%, sprites 6%, composite, window mask); JIT code 14%, dispatch and I/O slow paths 32%, SPU 5% | PC samples, 31k per run | Needs a melonDS patch: 2D on a worker, or render lazily from a write journal (DSperate does this), or skip drawing on late frames. **Step 1 done** (patch 0009: engine B on a helper thread, `ETERNALOS_MELONDS_2D_THREAD=0` turns it off): 41.5 -> 46.5-47.8 ticks/s, EmuThread still pegged at 100%, helper 65%, A/B on the same binary, 80 s warm-up then 30 s, `melonds-status.json` ticks. **Step 2 done** (patch 0010: both engines on their own helper thread, up to 32 scanlines behind the emulation thread; per line the emulation thread snapshots registers, the engine's palette/OAM half and the 3D line and syncs the VRAM flat copies, draining the helpers only when VRAM changed; display-capture and VRAM/FIFO-display lines stay serial): 41.5 -> **56.4** ticks/s (24.1 -> 17.7 ms per frame), same method, release build; EmuThread still 100% (the rest is the emulated CPUs, JIT, timers, SPU: about 16 ms/frame), helpers 48% each. Tried and dropped: a per-line output cache (47% hit rate, no gain, the scene animates every frame). Cost: two more busy threads (the helpers spin up to 300 us between lines, then sleep), 4 cores needed. Open: the emulation thread's own work (scheduler/timer events ~11%, JIT 16%, SPU 4%) | 41.5 -> 56.4 |
| 3 | `-mcpu=cortex-a55` and ThinLTO | cross builds, JIT on, same scene: base 44.7 ticks/s, `-mcpu=cortex-a55` 45.2, ThinLTO 43.3 | none; the shipped clang `-O3` build is already there. **Not adopted** | 0 (noise) |
| 4 | Governor, thermal, GPU | `performance` at max on all cores, 61-68 C, DSi Menu draws no 3D (`GPU3D` 1%), 3D threading is on by default | none | 0 |
| 5 | Qt blit and sway | melonDS main thread 20-27% of a core, sway 14%: off the EmuThread's critical path (it is the one pegged) | none | 0 |
| 6 | Our hooks | `Mailbox::Port::Poll` 0.7%, `Wifi::USTimer` 0.7%, `RaHooks` 0.0%, sysbridge round trips not visible | none | <1.5% |
| 7 | Debug log spam | the DS Wi-Fi core logs `wifi: switching to channel`/`TRX power` 40-50 lines/s into `/storage/eternalos/log/melonds.log` while the Menu scans (17k lines in 6 min); EmuThread system time is 0.2%, so it is not a speed cause, but the file grows without a bound | patch 0011: Platform::Log lets one Debug line per message kind through every 10 s and counts the rest (melonds/eternalos/log_cap.h, host-tested). A first version (3 lines per s per kind) measured 45 -> 7 lines/s on the RG DS; the shipped 1 per 10 s is covered by the unit test only, not re-measured on the device. **Done, needs a rebuild of melonDS** | disk, not fps |

DS homebrew title (our own Settings applet, DS mode, capped): 60/60 interpreted and JIT; EmuThread 35% -> 32% of a core. A 2D-only applet is not an ARM-bound load, so this says nothing about games.

### DSperate (github.com/beebono/DSperate, GPLv3, C++, created 2026-08-20, last push 2026-12-13, 1,245 commits, 74 stars, 0 open issues)
A new DS and DSi emulator written from scratch for the RG DS (RK3566, 4x A55), not a melonDS fork: ARM-to-AArch64 and ARMv7 JITs, NEON 2D and 3D rasterizers, idle-loop skip, lazy 2D from a write journal, three 3D worker threads, optional Vulkan 3D, per-screen windows, local Wi-Fi, DSi NAND boot, rcheevos. Written with heavy AI assistance (its README says so); verified against melonDS by frame dumps. Its docs describe DraStic's techniques.
Measured here, cross-built for aarch64 (`-mcpu=cortex-a55`, 3 min in a container; only `dsperate-headless` linked: the SDL frontend was not built), run from `/tmp` on the card and removed:

| Scene | melonDS interpreter | melonDS JIT | DSperate (headless: no screen blit, no audio) |
|---|---|---|---|
| DSi Menu, idle scene (frames 3600-6000 of a NAND boot) | 37 ms/frame (27 fps, pegged) | 23.5 ms/frame (42 fps, pegged) | **7.3 ms/frame** (137 fps uncapped), p99 10.9 ms |
| DS Settings applet, direct boot | 5.8 ms/frame (35% of a core at 60) | 5.3 ms/frame | **0.75 ms/frame** |

The headless column leaves out the screen update and audio that melonDS's number includes, so the real gap is a bit smaller than 3x and 7x. Both ran the same BIOS, firmware and NAND.
Recommendation: **borrow, do not swap yet.** It is the fastest DS core for this device by a clear margin and boots our DSi NAND, but it is four months old, a largely AI-written codebase nobody here has reviewed, has no equivalent of our mailbox, Wi-Fi gate, overlay, RetroAchievements and DSi-launch hooks (patches 0001-0008 would all be rewritten). License is GPLv3 like ours, so code can be taken with attribution (its README says melonDS code is used the same way). In order: (1) ship JIT now (done here); (2) prototype the 2D change in melonDS (journal-based lazy 2D, engine B on a worker, NEON line kernels), using DSperate's `docs/techniques/03-2d-engines-and-scanline-pipeline.md` as the spec; (3) a later spike running DSperate as a third emulator behind the same mailbox if (2) stops short of 60 fps. Nothing was opened or posted upstream.

### 8.1 DSperate's real frontend as the DSi Menu on the RG DS (2026-12-18, spike; single runs, same card, same BIOS/firmware/NAND)
Built DSperate `6e87946` (`dsperate`, the SDL frontend, not the headless harness) for aarch64 in the `dsp-cross` container (`-mcpu=cortex-a55`, ~4 min). The SDL frontend did not link before because CMake's `pkg_check_modules(sdl2)` and `find_package` never saw the arm64 package under the toolchain file's find-root: `PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig` and `-DCMAKE_FIND_ROOT_PATH='/usr/aarch64-linux-gnu;/usr/lib/aarch64-linux-gnu;/usr'` fix it (the image already had `libsdl2-dev:arm64`; Wayland, Vulkan and ALSA were found). Run from `/tmp` on the card as `kiosk` inside the live sway session, melonDS stopped for the run and the DSi mode restored with `eternalos-mode dsi` afterwards; the NAND was a copy of `system/dsi/nand.bin` under `/storage/eternalos/run/`, all of it removed after. Never posted upstream.

`dsperate --dsi-mode --dual-window` with both screens drawn (Vulkan present, dma-buf scanout, one Wayland window per panel), ALSA audio open at 48 kHz (mixer at 0, so silent), recompiler on, the same BIOS/firmware/NAND as section 8.

| Scene | melonDS JIT (section 8) | DSperate headless (section 8) | **DSperate real frontend** |
|---|---|---|---|
| DSi Menu heavy scene, frames 3600-6000, uncapped | 23.5 ms/frame (pegged at 42 fps) | 7.3 ms, p99 10.9 | **6.4 ms mean, 6.5 median, p99 8.4, max 16.1**, plus present 0.26 ms; 0 of 2400 frames over the 16.7 ms budget |
| Same scene at the console's 59.83 Hz | 42 fps, EmuThread 100%, melonDS main thread 20-27%, sway 14% | n/a | **59.8 fps**, emu 3.5 ms, present 0.1 ms, pacing wait 12.8 ms. Threads over 20 s: main 47%, `2d-engine-a` 9%, `2d-engine-b` 10%, `present` 2% = **68% of one core** (cores 7/15/14/47% busy), 61 C, 1.99 GHz `performance`, RSS 156 MB. sway CPU not sampled in this run |

So the real frontend is not slower than the headless harness (screen blit and audio are in the number) and is **3.7x faster than melonDS JIT on this scene**, using about two thirds of one core instead of a pegged one. The capped run held 59.8 fps through the heavy scene (8 of 110 one-second samples under 59 fps: the start-up and the title launch below). Opening a DSi title from the menu (a tap on the shop icon) took the same session to 44-60 fps for a few seconds while the title booted; a game was not measured (no ROM on the card).

| Check | Result |
|---|---|
| Both screens under sway | Works with no sway rule: two Wayland windows (`dsperate`: "DSperate" 640x480 on DSI-2 = top, "DSperate (Bottom)" on DSI-1 = bottom), each on its own panel, full screen. The existing `for_window` rules are for melonDS's app id and are not needed |
| Touch | Works. A virtual touch device mapped to the bottom output (what `eternalos-inputs` does for the Goodix one) tapped the panel centre (320,240): `--record` logged DS touch (128,96) for 9 frames, and the menu launched the highlighted title (screenshot before/after, both panels). The real Goodix path was not tapped by hand |
| Buttons | `gpio-keys-control` found and used; DSperate notes SDL's x/y mapping is swapped on this pad and corrects it (`pad.face_fix`) |
| Sound | ALSA opened directly (`alsa direct, 48000 Hz, 2 ch, 33600-frame buffer, 2100-frame period`), queue steady at 3.2-3.7 frames, no underrun message in 110 s. Audible quality not checked (muted); opening the device directly means nothing else (our overlay sounds, another app) plays at the same time unless we route it |
| Input latency | **Not measured end to end** (no photodiode, `grim` is too coarse). By stage: input read once per frame, emulation 3.5 ms, Vulkan submit 0.3 ms, dma-buf scanout on the next vblank: about 1-2 frames (17-33 ms) to the screen, the same class as melonDS; audio sits 3.5 frames (~58 ms) behind (`audio.buffer_size` lowers it) |
| DSi Menu boot | Boots our NAND to the menu with the real BIOS/firmware (uncapped, 6000 frames incl. start-up took 31 s) |
| Saves | The NAND is opened read-only. Changes are kept as files beside it and put back on the next boot: `nand.bin.ovr` (32 KB after one session), `firmware.ovr`, title saves as `<code>.pub/.prv`, photos in `<nand>.photos/`, flushed on pause, lid and SIGTERM. Our `state/dsi/nand.bin` is written in place by melonDS, so the two homes would not share DSi settings or DSiWare saves unless the overlay is merged or one side owns the NAND |
| Sleep | Not run. DSperate has a supervisor contract ("OSperate": `OSPERATE=1`, a control socket in `OSPERATE_CONTROL` that takes `suspend` (reply `resumed` or `battery-low`), `wifi-scan/join/status`, exit 70 = power off, 72 + `$OSPERATE_RUN/next` = relaunch). Without that socket it cannot suspend; the save-state slot (F5/F7, 10 slots + an auto slot written on quit) exists for resume |
| Lid | Reads `/dev/input/event9` (`gpio-keys-hall`) itself |
| Crash/hang watchdog | **Gotcha:** sysbridge restarts the whole session when `app.beat` stops for 45 s (patched melonDS and `agent.py` send it). A run without a beat was killed at 40 s. The test sent `app.beat` from a loop; a real integration needs DSperate or a shim to beat from its frame loop |

**What it takes to wire our pieces into DSperate** :
| Piece | What exists in DSperate | Work |
|---|---|---|
| Home switch (mailbox, `eternalos-mode`, `modes.json`) | exits 70/72 and `$OSPERATE_RUN/next` under a supervisor | A third emulator in `modes.json`/`modelib` (binary, config generation to `dsperate.ini` and `games/*.ini`, BIOS/NAND paths, NAND overlay), the launch command with `crashwatch`, the origin/return flow. Our mailbox is melonDS-specific code (`melonds/eternalos/mailbox*.h`); DSperate needs a small control shim instead. **~2 runs** |
| Wi-Fi gate | A Wi-Fi page that speaks `wifi-status/scan/join` to the supervisor; its own local wireless | A shim that answers those from our network layer, plus the gate (the emulated AP answers only while the host is online; melonDS patch 0008 is ~125 lines against `DSi_NWifi`/`WifiAP`, DSperate's Wi-Fi core is its own code). **~1 run** |
| Overlay (our Qt HUD and settings rows) | Its own pause menu drawn into the picture, driven with the DS buttons; options pages; per-game ini | Our overlay is Qt inside melonDS; DSperate needs either a second pair of rows in its menu (a patch to its menu code, which we would own on every pin bump) or a separate Wayland overlay window from sysbridge. **~1-2 runs** |
| RetroAchievements | rcheevos client, **Casual only** (`README.md:139`; `config.cpp:773` "Hardcore is NOT supported!"; `cheevos_client.cpp:274` forces `rc_client_set_hardcore_enabled(c, 0)`), token from a file in PPSSPP's format (`--cheevos-token`) | Point it at our token and account rows (sysbridge `ra.*` settings to its `[cheevos]`), and show unlocks in our toast if wanted. **~1 run** |
| DSi launch hook (our DSi Menu to Games cart, TWiLight, `DsiNandCli`) | It boots the NAND itself, lists games from its loader card, installs DSiWare | Reading the NAND block hook that melonDS patch 0004 uses has no counterpart; the launch would go through DSperate's own game list or a patched `--dsi-menu` entry. **~1-2 runs** |
| Device pass | | one ~2 h session (sound, touch by hand, sleep/wake, lid, Wi-Fi, saves) |

The DSi home on DSperate with the pieces above hinges on the overlay choice and on whether the NAND is owned by one side.

**Hardcore RetroAchievements**. DSperate has none, by design: the client is hardwired to Casual, and it keeps the features RA's hardcore rules ban switched on (save states with 10 slots, cheats, fast forward/speed 25-400%, frameskip, an auto-state resume). Correction to the premise: **our patched melonDS is not a hardcore client either.** `docs/ra-hardcore.md` and `docs/retroachievements.md` already route every hardcore DS/DSi game (only from the Games list) to RetroArch with the RA-approved libretro melonDS DS core, and `ETERNALOS_RA_HARDCORE*` is always "0" for our melonDS. The DSi Menu and DS menu are never hardcore. So putting DSperate on the DSi home costs hardcore nothing: the hardcore launch path stays the same.
Making DSperate itself hardcore would need two separate things:
1. **Code in DSperate** (~2 runs): `rc_client_set_hardcore_enabled(1)`, the `rc_libretro_get_disallowed_settings`-style checks, and a hardcore session mode that refuses what RA tests (state load and auto-load, cheats, rewind/slow motion/frame advance, speeds below 1x, a game reset ends the hardcore session) and unbinds those hotkeys, on top of the work above. DSperate's own pause menu and `games/<rom>.ini` overrides would need the same refusals (each is a way to cheat unless gated). A patch we would carry against a project we do not control.
2. **Approval from RetroAchievements, which is the long pole and is not ours to give** (`docs/ra-hardcore.md` "Getting a client approved"): the emulator's author asks RA's admins (DM on the RA site) with a public download and **6 months of public availability** (betas do not count), a unique User-Agent and minimum version, a privacy policy, a feature matrix and the tests of sections A-G. DSperate was created 2026-08-20 and has 1,245 commits in four months, so the earliest it could be submitted is about **late February 2027**, and RA also treats unofficial forks and recompilations as unsupported for hardcore, so a fork of ours would not qualify. Until approval RA marks the client "Unknown Emulator" and **downgrades hardcore unlocks to casual**.
Conclusion: do not build hardcore into DSperate here. Keep hardcore on the existing RetroArch route (it stays correct whichever emulator runs the home), and revisit only if upstream DSperate adds and gets approved for it.

**Recommendation: both, by home.** Run the DSi home on DSperate behind the existing home switch (a third emulator, DSi Menu only at first), and keep melonDS for the DS home, the Games cart, the settings applets, TWiLight and every launch that needs our overlay and RA rows, until b5016e54's melonDS 2D work and a DSperate device pass say which should hold more. Why: the DSi Menu is the heavy scene and DSperate does it in 6.4 ms (68% of a core, 59.8 fps) against melonDS's 23.5 ms (pegged, 42 fps). Why not a full swap: about 6-8 runs of wiring in total (four on the critical path), a four-month-old mostly AI-written codebase nobody here has reviewed, two NAND ownership models, a supervisor-socket shim we have to write, no hardcore (RetroArch covers it), and our Wi-Fi gate, overlay and DSi launch hook are all melonDS-shaped. Decision for the maintainer: a DSperate DSi-home prototype (one agent, 2-3 runs: home switch + control shim + NAND overlay) is the cheapest way to get a 60 fps DSi Menu now.

Prototype: the DSperate DSi home behind a switch is built, see docs/dsperate-home.md.

## 9. 3DS play on the RG DS: thermal throttling (2026-12-17 22:25-22:55 CT, maintainer playing, game not recorded, single runs)

Uptime 4.5 h, mode 3ds, `mali_kbase` with devfreq (GPU `simple_ondemand`), CPU policy0 `performance`. Sampled over `ssh rgds-rocknix`, read-only except the candidate runs below. Baseline: 31 samples, 10 s apart.

**Cause of the "more freezing" (numbers).** Azahar's `EmuThread` is one thread at **93.8% of a core in every sample**, so the speed of the game is the CPU clock. The CPU sits on the first passive trip (70 C, hysteresis 2 C, governor `step_wise`): temperature 70.0-72.8 C (mean 71.1), the cooling state flaps 1..4 every 10-20 s and the clock with it, **1104-1800 MHz, mean 1610** (the 12-16 run on this card was also capped at 1.608 GHz; the 1.992 GHz seen on 12-17 was with the GPU stuck at 99 MHz, i.e. cool). Since the devfreq fix the GPU is at 800 MHz for 98% of the time (`trans_stat`: 4,987 s of 5,100 s), 69-71 C, the same package: `VulkanWorker` 24%, `mali-cmar` 16%, `kworker mali_jd` 5%, sway 16%. PSI: cpu some avg10 about 7%, memory and io 0: not memory, not contention. Memory 1.47 GB available, no swap.

**Background CPU.** Not the cause. NetworkManager, dbus-daemon and wpa_supplicant are 0.7-0.8% each over 30 s; 15 s of `busctl monitor` shows about 4 short `nmcli` clients (`wifi.status`, 3 s cache) and nothing else. The one constant loop is the sysbridge motion thread (`sysbridge/motion.py`, tid 499 of pid 402): 60 Hz, **about 10% of a core** while Azahar is subscribed (HOME and games both ask).

**Motion thread cost (on the device, per tick).** Six sysfs `pread`s (3 accel + 3 gyro, one I2C transaction each) = 105 us user + 315 us system. The tick was 1,133 us CPU, so about 60% was Python on the A55 (directory stats at every read, a matrix/rotation tuple rebuilt per sample, `struct` calls per packet). Now: **660 us (-42%)**, about 7% -> 4% of a core, packet bytes identical (`tests/unit/test_motion.py` `TickCost`: the converter equals `to_dsu` for every rotation and mount matrix, no `isdir` in steady state, a vanished sensor is noticed within `DIR_CHECK_S` = 1 s and fails the pread at once on sysfs). What is left is the six I2C reads; going below needs IIO buffer mode (trigger + FIFO) or a lower rate.

**Candidates** (5 min each, volatile sysfs writes, restored; `present` = both `VulkanPresent` threads' wakeups per second, a proxy for the frame rate, not fps; `emu` = `EmuThread` CPU):

| Run | CPU C mean (max) | GPU C | CPU MHz mean (min) | cooling state | emu | present/s |
|---|---|---|---|---|---|---|
| control, same method (GPU 800, `performance`) | 69.7 (71.1) | 68.9 | 1574 (1104) | 2.3 | 95.4% | 335 |
| A: GPU `max_freq` 600 MHz | 69.4 (70.5) | 68.1 | 1632 (1416) | 1.9 | 95.1% | 346 |
| B: GPU `max_freq` 400 MHz | 69.2 (70.0) | 66.7 | 1932 (1416) | 0.2 | **60.6%** | **255** |
| C: CPU governor `schedutil` | 69.3 (70.5) | 68.6 | 1570 (1104) | 2.1 | 95.0% | 330 |

- **C does nothing**: the load is one saturated thread, `schedutil` goes to the top clock anyway.
- **A is inside noise** (+58 MHz, +3% present): the GPU is still busy enough at 600 MHz to keep the package at the trip.
- **B stops the throttling but costs more than it gives**: `EmuThread` falls to 60% because it waits on the GPU, and the present rate drops 24%. Do not ship it.
- All three restored (`max_freq` 800000000, governor `performance`); the device ends as it started.

**Conclusion.** No setting of the three removes the freezes; the heat of CPU + GPU together is above what the passive trip allows with an emulator thread that has no headroom (95% of a core even at 1.6 GHz). Open, untested here: raise `trip_point_0_temp` (70 -> 75-78 C; the SoC's critical trip is 95 C, the cost is a warmer handheld, needs the maintainer's say); sway's 16% (5.4 above); an Azahar-side cap for the bottom screen's present rate. The 1,992 MHz of yesterday is not a goal: it needed the GPU at 99 MHz.

## 9b. Passive trip 70 C vs 75 C in 3DS play (2026-12-18, RG DS, 3DS mode, a real title played by a virtual pad, ABAB, 5 min each, 5 s samples)

The maintainer chose "test 75 C first". Device up 13 h on a pre-fulltest.25 build (`eternalos-mode 3ds`, GPU `simple_ondemand` at 700-800 MHz, CPU `performance`). The title ran from a private copy of Azahar's user dir (`XDG_DATA_HOME` on `/data`, deleted after), not the card's saves; a uinput twin of the clone pad (`eternalos-clone gpio-keys-control`: same ids and button numbers, so the same SDL profile) kept the player character running right with jumps through a level, the map and the transitions, so the scene is the same kind of play each run, not the same frames (`emu` swings 40-95% per sample in every run). The 75 C runs write `trip_point_0_temp` = 75000 on **both** thermal zones (cpu, gpu; volatile sysfs, restored to 70000 on any exit by a trap plus a dead-man timer; read back 70000 after every run). `trip_point_1` is also a passive trip at 75 C, `trip_point_2` the critical one at 95 C.

| Run | CPU C mean (max) | GPU C mean | CPU MHz mean (min) | cooling state mean | GPU MHz mean | emu | present/s |
|---|---|---|---|---|---|---|---|
| control A, trip 70 C | 70.9 (73.3) | 70.0 | 1598 (1416) | 2.0 | 747 | 80.3% | 446 |
| 75 C, B | 73.9 (75.0) | 72.4 | 1854 (1416) | 0.7 | 707 | 74.9% | 496 |
| control A2, trip 70 C | 70.4 (72.8) | 69.3 | 1568 (1104) | 2.2 | 723 | 79.3% | 445 |
| 75 C, B2 | 73.8 (75.0) | 72.4 | 1826 (1416) | 0.9 | 722 | 76.4% | 482 |

- **Result:** raising the first passive trip to 75 C gives **+16% CPU clock (mean 1,583 -> 1,840 MHz)**, the cooling state falls from about 2.1 to 0.8, `present/s` is **+8%** (446 -> 489), and the CPU runs **3.4 C hotter on average**; it never passed 75.0 C (the trip holds), 20 C under the 95 C critical trip. The two runs of each arm agree within 2%, and the order (ABAB) did not matter. `emu` is lower at 75 C because the game is frame-capped: the same work takes less of the thread at a higher clock (more headroom, fewer dropped frames), not less emulation.
- **Not measured:** the case temperature. The board has no sensor for it (`hwmon` lists only `battery`, `charger`, `cpu_thermal`, `gpu_thermal`; the battery node has no `temp`). A 75 C die is a warmer grip than a 70 C one; nobody has held it. The GPU also runs 2.4 C hotter and its clock is unchanged (the 800 MHz ceiling, not the trip, sets it).
- **Not tested:** a heavier title than a side-scrolling platformer (the HOME Menu alone holds `emu` at 94%, section 9, so a 3D title can be saturated at 70 C and gain more), and a session longer than 5 min (the soak was already warm: the device had run HOME for 10 h).
- **Recommendation: ship 75 C** (both zones, as a device-layer setting that writes `trip_point_0_temp` at boot; a tmpfiles line or the existing kiosk drop-in), because the gain is large for the cost, the margin to critical is 20 C, and the cooling still steps in at 75. Not 78 C: untested here, and the 2 C hysteresis plus the second passive trip at 75 C already limit what more would do. Open for the release decision; nothing in the image changed in this run.
