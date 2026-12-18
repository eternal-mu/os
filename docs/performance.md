# Performance review: EternalOS on the RG DS

Measured 2026-12-16 on Kyle's rc0 card over `ssh rgds-rocknix`, read-only, HOME idle (the Azahar HOME Menu, no game), 14-25 min after boot,
4 cores (policy0 `performance`, max 1.608 GHz), 70 C, 1.4 GB available, no swap use. Plus code reading and the host unit tests. The device was handed
to the teammate mid-review: boot/HOME/mode-switch numbers below the boot row are single samples, and the teammate may add its own rows here.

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

## 7. e2e device measurements (2026-12-17, RG DS, teammate; single samples)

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

## 8. DSi Menu and DS/DSi games on the RG DS (2026-12-17, melonDS; single runs on Kyle's card)

Kyle: the DSi Menu and DS/DSi games feel slow. Measured on the running card (HOME = DSi Menu, 4 cores `performance` at 1.992 GHz, 61-68 C, no throttling). fps is melonDS's own window-title counter (`[fps/60]`), EmuThread % from `/proc/<pid>/task/*/stat`, PCs sampled with a ptrace sampler on an unstripped cross build of the pinned melonDS (same patches) and symbolized offline.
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
A new DS and DSi emulator written from scratch for the RG DS (RK3566, 4x A55), not a melonDS fork: ARM-to-AArch64 and ARMv7 JITs, NEON 2D and 3D rasterizers, idle-loop skip, lazy 2D from a write journal, three 3D worker threads, optional Vulkan 3D, per-screen windows, local Wi-Fi, DSi NAND boot, rcheevos. Written with heavy AI assistance (its README says so); verified against melonDS by frame dumps. Its docs describe DraStic's techniques, independent.
Measured here, cross-built for aarch64 (`-mcpu=cortex-a55`, 3 min in a container; only `dsperate-headless` linked: the SDL frontend was not built), run from `/tmp` on the card and removed:

| Scene | melonDS interpreter | melonDS JIT | DSperate (headless: no screen blit, no audio) |
|---|---|---|---|
| DSi Menu, idle scene (frames 3600-6000 of a NAND boot) | 37 ms/frame (27 fps, pegged) | 23.5 ms/frame (42 fps, pegged) | **7.3 ms/frame** (137 fps uncapped), p99 10.9 ms |
| DS Settings applet, direct boot | 5.8 ms/frame (35% of a core at 60) | 5.3 ms/frame | **0.75 ms/frame** |

The headless column leaves out the screen update and audio that melonDS's number includes, so the real gap is a bit smaller than 3x and 7x. Both ran the same BIOS, firmware and NAND.
Recommendation: **borrow, do not swap yet.** It is the fastest DS core for this device by a clear margin and boots our DSi NAND, but it is four months old, a largely AI-written codebase nobody here has reviewed, has no equivalent of our mailbox, Wi-Fi gate, overlay, RetroAchievements and DSi-launch hooks (patches 0001-0008 would all be rewritten). License is GPLv3 like ours, so code can be taken with attribution (its README says melonDS code is used the same way). In order: (1) ship JIT now (done here); (2) prototype the 2D change in melonDS (journal-based lazy 2D, engine B on a worker, NEON line kernels), using DSperate's `docs/techniques/03-2d-engines-and-scanline-pipeline.md` as the spec; (3) a later spike running DSperate as a third emulator behind the same mailbox if (2) stops short of 60 fps. Nothing was opened or posted upstream.
