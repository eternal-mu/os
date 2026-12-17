# Hybrid sleep: suspend, then save a state and power off

Closing the lid or pressing Sleep suspends to RAM (instant wake). If it stays asleep long, or the battery gets low, the console wakes
quietly, saves the emulator state and powers off. The next power-on boots, loads that state and you are exactly where you were.
The user never chooses between the two.

## Policy (sysbridge/sleep.py)

| setting | default | meaning |
|---|---|---|
| `sleep.deep_after_h` | 3 | asleep this long → save + power off. 0 = never (0..72) |
| `sleep.deep_on_battery_pct` | 10 | asleep, unplugged, at or below this % → save + power off. 0 = never (0..50) |

Constants: critical battery 3 % (awake, unplugged), 10 s grace after HOME's own low-battery warning, battery looked at every 15 min
while asleep, reserved state slot 99 (the UI uses 1..10).

1. `power.sleep` → `sleep.Sleeper` sets the RTC wake alarm to the earlier of "now + 15 min" and "deep_after_h from the start of sleep", then
   `systemctl suspend`. (While suspended the kernel freezes Azahar; the 3DS clock follows the host clock on wake.)
2. Wake by a person (alarm not fired): panels on, alarm cleared, done.
3. Wake by our alarm (alarm file empty and the clock reached it): panels stay off (`bl_power`), look at the battery.
   Timer elapsed or battery ≤ threshold → **deep**; otherwise re-arm and suspend again.
4. **Deep**: `save` request to the emulator (reserved slot, 30 s) → fsync → write the `resume-pending` marker → fsync → `systemctl poweroff`.
   - save failed on a timer wake: stay up, the game is intact, retry at the next wake (no marker, no power-off).
   - save failed on a battery/critical wake: power off anyway without a marker (the battery will die regardless).
   - no emulator running: nothing to save; power off without a marker.
5. **Critical while awake** (≤ 3 %, unplugged, checked every 20 s): first sight starts a 10 s grace (HOME shows its own low-battery warning:
   battery level 1 at ≤ 5 %), then the same deep path.
6. **Power-on with a marker**: `eternalos-azahar` boots the marker's `boot_file`; sysbridge queues a `load` for slot 99; the emulator polls, loads and
   acks. **The marker is cleared only on an ok ack.** A failed load (or no ack in 3 emulator starts, so a state that crashes Azahar cannot boot-loop)
   moves the marker to `resume-failed` (with the error) and the machine stays at/returns to HOME. **The state file is never deleted**, on
   success or failure; the next deep sleep overwrites slot 99.
7. **OTA**: `Engine.guard` (set by sysbridge) makes `switch`, `apply` and `rollback` fail with `resume_pending` while a marker exists,
   because a state saved by one build must be loaded by the same build. `ota.status` consumers should show that error as "finish resuming first".

Files: `/var/lib/eternalos/resume-pending` (JSON `{v,title_id,slot,boot_file,state,ts,reason}`, mode 0644: the kiosk user's launcher reads
`boot_file`), `/var/lib/eternalos/resume-failed`. A marker that is not valid JSON is moved to `resume-pending.bad` and ignored.

## Watchdog across sleep (RG DS card)
The card arms a 60 s hardware watchdog (`devices/rgds.md`, `eternalos-watchdog-sleep`). `systemctl suspend` runs `/etc/systemd/system-sleep/eternalos-watchdog`, which closes systemd's watchdog before the suspend and reopens it after the resume (backstop: `eternalos-watchdog-ensure.timer`), so a quiet-wake cycle or a long sleep cannot reset the card. A failed hook never blocks the sleep.

## Sleep API additions (docs/sysbridge-api.md)
`power.sleep {deep_after_s?}` (override, tests and device measurements) · `sleep.status` · `sleep.deep_now` (diagnostic: save + power off without
suspending) · emulator → sysbridge: `app.poll {session,title_id,boot_file}` → `{want?}`, `app.ack {seq,ok,title_id?,boot_file?,state?,error?,dirty?}`. The same channel carries local play's `room_host`/`room_join`/`room_leave` ops for Azahar (`docs/local-play.md` 3b); Azahar's poll then also reports `room:{mode,members}`.

## Azahar side (azahar/patches/0006-sleep-resume.patch; the ETERNALOS_SB export key lives in azahar/overlay/src/core/hle/service/eternalos/eternalos_sb.h)
A detached thread in `ac_net.cpp`, started from the AC module: every 500 ms `app.poll`; the emulation thread does the work through
`System::SendSignal(Save|Load, slot)` and `System::eternalos_state_done/_fail` (counters bumped where core.cpp logs "Save/Load completed" or the
error) say how each attempt ended.
- `save` -> ack ok when the counter says done and the `.cst` file exists (20 s limit: `save_timeout`; thrown: `save_failed`).
- `load` -> checked before touching anything: `wrong_title` (the booted title is not the saved one), `state_missing`, `state_invalid` (header),
  `state_build_mismatch` (nothing is touched, no restart needed). Then signal, then the ack is ok **only if the load finished AND the machine is
  alive**: same title id and the game frame counter advanced by 3 within 8 s. Otherwise `load_failed` (threw), `load_dead` (loaded but frozen
  or another title), `load_timeout`, each with `dirty:true`: the load had started, the running machine is in an unknown state, so sysbridge
  restarts the emulator (to HOME) even when it booted HOME. The state file is kept in every case.
- `eternalos_quiet` stops the Qt "Save/load Error" modal box (no input on a kiosk would park the emulator behind it).
- The state path is rebuilt in the patch (Core's `GetSaveStatePath` is file-static): `<StatesDir><TID>.<slot:02>.cst`.
- Also fixed here: `ETERNALOS_SB` lacked `BOOST_CLASS_EXPORT_KEY`, so **no savestate could be written at all** ("unregistered class").
There is no explicit pause: the kernel freezer stops Azahar during S3.

## PSP home side (ppsspp/patches/0005, ppsspp/eternalos/sleep.h)
PPSSPP answers `app.poll`/`app.ack` with no change to this module: `save` writes `PSP/PPSSPP_STATE/<id>_99.ppst` through a temp name, fsync and one rename, and acks with `title_id`, `boot_file` (the title's path in the games folder) and `state`; `load` boots `boot_file` from the XMB, checks the id and the state's own disc id, loads, and acks ok only when the title's clock moves again. It polls only while a title from the games folder runs, and for 90 s after the home starts (the boot-time load); at an idle XMB it stays quiet, so a deep sleep there powers off without a marker. Refusals (`bad_slot`, `xmb`, `not_resumable`, `bad_boot_file`, `wrong_title`, `state_missing`, `state_invalid`, `boot_timeout`, `load_*`) never delete a state. Detail and the headless proof: docs/spikes/psp-home.md "Run 4 results".

## Tests
- `python3 -m unittest discover -s sysbridge/tests` (35: thresholds, alarm arming, quiet-wake loops, save failures, marker lifecycle, corrupt
  marker, state file kept on failure, boot load/ack/redelivery/give-up, OTA refusal through a real Engine).
- `tests/sleep.sh` (VM, Linux with the image; uses a copy of the image): sleep → RTC wake → saved + powered off → reboot → the HOME power-menu
  screen is still up with no input, marker cleared, state file present; then a failed load keeps the file and lands on HOME.
  `tests/power.sh` still covers plain suspend and QMP `system_wakeup`. QEMU's RTC wake from S3 is assumed to work (it does with ACPI RTC wake
  on q35); if it does not, `sleep.deep_now` exercises everything after the wake.

## Device (RG DS) — not run yet; numbers to measure
Use `power.sleep {"deep_after_s": N}` for short deep-sleep cycles. On the device shell:

| measure | command |
|---|---|
| suspend drain %/h | `cat /sys/class/power_supply/*/capacity` → set both settings to 0 (`settings.set`), then `echo '{"cmd":"power.sleep"}' \| socat - UNIX:/run/sysbridge.sock` (no alarm: it sleeps until a button); restore 3 and 10 afterwards → wait 1 h untouched → wake → read capacity again. Repeat for 3 h. Compare `cat /sys/power/suspend_stats/success` (+1 per cycle) and `/sys/kernel/debug/suspend_stats`. |
| wake time | button press → first lit frame; film at 240 fps or log `dmesg \| grep -E 'PM: suspend exit'` vs the first `app.poll` after it in the journal (`journalctl -u sysbridge`) |
| deep-sleep save time | `time (echo '{"cmd":"sleep.deep_now"}' \| socat - UNIX:/run/sysbridge.sock)` until power-off; state size: `ls -l /home/kiosk/.local/share/azahar-emu/states/*.99.cst` |
| resume time | power button → first frame of the restored game (film) and `journalctl -u sysbridge \| grep -i load` |
| RTC wake works | `echo $(( $(date +%s) + 60 )) > /sys/class/rtc/rtc0/wakealarm; systemctl suspend` — it must come back after 60 s with the panels dark |
| battery cutoff | unplugged at ~12 % set `sleep.deep_on_battery_pct` 10, sleep, confirm it saves and powers off by itself near 10 % (polls every 15 min, so up to 15 min late) |
| 3DS low-battery behaviour | awake at 5 %: HOME's red battery warning; at 3 % + 10 s: save + power off, next boot resumes |

If the suspend drain is small (< 1 %/h), `deep_after_h` could grow; if the device cannot RTC-wake from S3, the policy degrades to "plain
suspend" and `deep_after_h` needs an alternative (a timer on a still-running MCU).
