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

## 2. Fixed in this branch (each tests-first, `tests/unit/test_perf_polling.py`, red 11/12 then green 12/12)

| # | Finding | Measured | Cost | Fix |
|---|---|---|---|---|
| 2.1 | Every `wifi.status` forked 3-4 times (`nmcli device` to find the interface twice, `nmcli device show`, `rfkill`, plus `nmcli wifi list` when linked) and Azahar's `NetBridge` asks `wifi.status` + `settings.all` every second (`azahar/patches/0001-sysbridge-hle.patch`). `nmcli` costs 78 ms CPU per call on this SoC (`rfkill` 5, `ip` 8, `true` 3 ms) | 2.5 nmcli forks/s seen from sysbridge (49 in 20 s); 253 s of child CPU in 19 min | 22% of one core | `NMWifi`: the interface name is found once and kept; `status()` is cached for 3 s (`STATUS_TTL`) and dropped by connect, disconnect, enable, slot set/delete. A one-second poll is now about 0.7 forks/s |
| 2.2 | The background rescan ran `nmcli ... --rescan yes` every 6 s whether anyone read the list or not. With the card disconnected the SDIO radio (`rtw88_8821cs`) was busy about 85% of the time: IRQ bursts every 7 s, wpa_supplicant 1,164 wakeups/s, NetworkManager and dbus churn ("Reject scan trigger since one is already pending" in the journal). A rescan also takes the link off-channel, which hurts online play | IRQ trace `5111 3663 3241 2389 54 16632 8916 4557 3663 3260 1850 18 16597 ...` per second | NM+wpa+dbus ~10% of a core, CPU0 IRQ load, Wi-Fi latency spikes | `Bridge`: the loop rescans every 120 s (`SCAN_IDLE_S`) until a `wifi.scan` read arrives, then every 6 s for 60 s (`SCAN_ACTIVE_FOR`). The first read after idle wakes the loop at once and gets the cache as it is; reads while active do not hurry it |
| 2.3 | `dev.loop`, `connect.loop` (5 s) and usbbridge `wifi.py` (3 s, two interfaces) forked `ip -4 -o addr show` for the interface address | `ip` 8 ms CPU, about 1.2 forks/s | ~1% of a core | `iface_addr` uses `SIOCGIFADDR` (no fork) when no runner is injected |
| 2.4 | `EvdevJack.read` (audio thread, every 0.3 s) opened and closed the evdev node on every poll | 1,000 reads = 6.4 s CPU, 44.6 ms wall each (open of an evdev node is the cost) | 2.2% of a core, 3.3 wakeups/s | The descriptor is kept open between polls and reopened after an `OSError` |

Expected effect on the same HOME-idle sample: about 30% of one core less (~7% of the SoC) and the SDIO IRQ storm gone. Not yet confirmed on the device (checklist D1-D3).

## 3. Boot, mode switch, I/O, memory

| Area | Number | Source |
|---|---|---|
| Boot | 9.19 s: kernel 2.53 s + userspace 6.66 s (`systemd-analyze`); `kiosk.service` starts at 9.1 s of uptime | `systemd-analyze`, `journalctl -o short-monotonic` |
| Critical path | `NetworkManager.service` +2.35 s sits on it (`kiosk` waits on `systemd-user-sessions`, which waits on `network.target`); `eternalos-applets` 1.66 s, `user@1000` 1.2 s, `eternalos-music-sync` 0.73 s, `eternalos-games-sync` 0.62 s run beside it | `systemd-analyze blame`, `critical-chain` |
| First HOME frame / mode-switch time | not measured (device handed over); D5, D6 | |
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
| Scan loop | 6 s, now 120 s idle | 3 `nmcli` + `rfkill` per scan, radio busy seconds | fixed (2.2) |
| Audio jack poll | 0.3 s | was 6 ms CPU per poll | fixed (2.4); event-driven (`select` on the evdev fd) would be zero, proposal 5.5 |
| Localplay UDP service | 0.25 s (4.65 wakeups/s) | tiny (0.4% of a core) while the setting is off, but a wake per quarter second | proposal 5.5 |
| Motion DSU server | 0.25 s select while no subscriber | tiny | leave |
| Supervisor | 3 s | tiny | leave |
| crash loop | 5 s (`ingest` + `sweep_cores`) | 0.12% of a core (106+35 ticks in 19 min) | leave |
| dev / connect / adb loops | 5 s | `ip` forks (fixed, 2.3); adb runs `systemctl is-active` per tick only while on | leave |
| Reports loop | 120 s | none | leave |
| Sleep monitor | 20 s | one sysfs read | leave |
| Request handler | 47 wakeups/s on the main thread | Azahar: `app.poll` 2/s, `wifi.status` + `settings.all` 1/s, thread per request | proposal 5.2 |
| crashwatch, buttons, music, art, OTA check | not resident at HOME idle (`crashwatch` only wraps Azahar, 0 CPU) | | no cost to fix |

## 5. Proposals (not implemented: risky or need a device A/B), ranked by impact x risk

| # | Proposal | Impact | Risk | Why not done here |
|---|---|---|---|---|
| 5.1 | **HOME is 93% of one core.** Try, one at a time on the card: `cpu_clock_percentage` 100 -> 70-80 for HOME only; `frame_limit` 100 -> lower while HOME is idle; `texture_filter` and `resolution_factor` are already minimal. CPU governor `performance` is right while EmuThread is the bottleneck; `ondemand`/`schedutil` could cut heat (70 C at idle) but risks HOME hitching | high | medium (HOME animation speed, timing bugs in HLE) | needs frame-time A/B on the device |
| 5.2 | Azahar `NetBridge` asks `wifi.status` and `settings.all` every 1000 ms (`cv.wait_for(1000ms)` in the patch). 3000 ms is enough for the status bar; volume/brightness following Linux would lag up to 3 s, so split the two (status 3 s, settings on change). With 2.1 the fork cost is already small | low-medium | low | Azahar rebuild + HOME check |
| 5.3 | `usbnet.sh` supervisor forks `ip`, `ss`, `awk`, `grep` every 5 s (22 s child CPU in 19 min); rewrite the checks as reads of `/proc/net/tcp` and `/sys/class/net`, or lengthen the interval to 15 s. `bench-failsafe.sh` (2 s `sleep` loop, 14 s child CPU) must not run on a release card: it exits at once when `/flash/eternalos/bench-failsafe` is absent, but the device sample had it running, so confirm the flag is only written by `tryboot.sh` | ~2% + 1.2% of a core | low | shell, bench path; wants a failsafe-timing check |
| 5.4 | sway uses 14% (63% of it system time) to composite two panels. Check `output ... max_render_time` and whether the idle HOME scene submits a new frame every vsync; a frame-callback driven cap in Azahar (5.1) reduces this too | medium | medium | needs a `perf`/trace run on the device (none installed) |
| 5.5 | Event-driven jack: `select` on the evdev fd for `EV_SW` instead of a 0.3 s poll; localplay and motion idle waits 0.25 s -> 1 s while their setting is off | ~2% of a core | low | the keep-open fix already took most of it |
| 5.6 | Shorten boot: the `NetworkManager.service` 2.35 s on the critical path of `kiosk.service`; start the kiosk without waiting for `network.target` (HOME does not need the network to draw) | about 2 s to HOME | medium (ordering, first-boot Wi-Fi) | boot test on the device |
| 5.7 | Linked-aware scan: skip the idle 120 s rescan while the link is up (an off-channel scan costs online-play latency) | small | low | needs a cheap linked check (`/sys/class/net/wlan0/operstate`) |
| 5.8 | `rfkill` fork per status/scan: read `/sys/class/rfkill/rfkillN/{soft,hard}` instead | 5 ms per call | low | after 2.1 it is under one fork per 3 s |

## 6. Device checks for the next free window

| # | Check | Confirms |
|---|---|---|
| D1 | HOME idle 5 min after a fresh boot with this branch: sysbridge `cutime+cstime` growth over 5 min (expect under 10 s, was 66 s), nmcli forks seen from pid of sysbridge (expect under 0.3/s) | 2.1 |
| D2 | `/proc/interrupts` irq of `dw-mci` (SDIO) 1 s trace while disconnected: no 16k bursts, near 20/s; `ps` TIME growth of NetworkManager, wpa_supplicant, dbus-daemon halved or better | 2.2 |
| D3 | Open the 3DS Internet settings and run a search: the list shows the network within 1-2 s of the first press (first read after idle gets the cache, then the loop rescans); a second press shows fresh data | 2.2 behaviour |
| D4 | Plug and unplug headphones: the route flips within 0.3 s; unplug the jack node (`rmmod`) is not needed, but check the thread no longer shows 6 ms/poll (sysbridge thread ticks over 60 s under 1%) | 2.4 |
| D5 | First-frame time: `journalctl -o short-monotonic` from boot to `/run/eternalos/home-frame`; record with and without 5.6 | boot-to-HOME |
| D6 | Mode switch time between homes (`mode.switch`) before and after | mode switch |
| D7 | 5.1 A/B: HOME with `cpu_clock_percentage` 100 vs 80 and `frame_limit` 100 vs 60; EmuThread %, sway %, temperature after 10 min, and a by-eye check of scrolling smoothness | 5.1, 5.4 |
| D8 | GPU governor A/B (`simple_ondemand` vs `performance`) on HOME and in one game: `VulkanWorker` %, frame pacing | GPU governor choice |
| D9 | Install `py-spy` or `perf` in the devpack so a thread can be tied to its loop (here the attribution came from timing and syscall sampling) | tooling |
| D10 | Confirm `/flash/eternalos/bench-failsafe` is absent on a release card (5.3) | 5.3 |
