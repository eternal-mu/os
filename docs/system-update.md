# System Update: Nintendo's menu runs the ds-os OTA engine

**System Settings > Other Settings > System Update** (Nintendo's applet) and EternalOS Settings both install through
`update.start`. Sysbridge runs one update at a time. Both menus can follow it with `update.status`. EternalOS Settings also
shows the changelog and offers channel selection, automatic staging, and rollback.

```
Nintendo System Update applet --(IPC)--> Azahar nim:u HLE --(update.*)--\
                                                                         sysbridge/update_bridge.py --> ota.engine (check, stage, switch)
ds-os settings app ---------------------(eos:sb, update.*)-------------/                                   |
                                                                      reboot: update.reboot / power.reboot -> guarded systemctl reboot
```

Files: `sysbridge/update_bridge.py` (glue, error map), `azahar/patches/0007-system-update.patch` (HLE; the spec called it 0002, but main
already has 0001 sysbridge-hle, 0002 eternalos-sb-display and 0003 audio and this patch is generated on top of all three), `tests/unit/test_update_bridge.py`,
`tests/system-update.sh` (VM), `tests/guest/ota-vm-fixture.py` (VM release server and fake A/B bootloader), `tools/imgsync-mac.sh` (Mac twin of imgsync).

## What Nintendo's System Update calls

Found by running Settings in Azahar 2127.1.1 with the service log on (not from memory), in the order they happen:

1. Opening System Settings: `nim:u IsCommittableAllSystemTitles` (0x09) and background polling (`GetBackgroundProgress` 0x0A, `GetTaskInfos`,
   `GetAutoTitleDownloadTaskInfos`, `IsPendingAutoTitleDownloadTasks`, `UpdateAutoTitleDownloadTasksAsync` + `GetAsyncResult`, `am QueryAvailableTitleDatabase`,
   `CancelAsyncCall`). These stay stubbed; they say nothing about system updates.
2. The user taps System Update: "Connect to the Internet and update the system?" → OK; "Important: About System Updates" → I Accept; "Please plug in the AC adapter"
   (only shown while the battery is not charging) → OK.
3. `ac` brings the connection up (SetClientVersion, CreateDefaultConfig, GetInfraPriority, SetRequestEulaVersion, connect).
4. **`nim:u StartNetworkUpdate` (0x01)**: our HLE sends `update.start {"source":"nim"}` and starts polling `update.status` (every 250 ms).
5. **`nim:u GetProgress` (0x02)**, polled by the applet at about 60 Hz: returns a 0x28-byte `SystemUpdateProgress` (state, last result, current done/total u64,
   titles done/total u64) built from the last `update.status`.
6. The applet decides by the state it reads, then shows its dialog (below). OK on the final dialog makes the applet call NS **`RebootSystem`**
   (or `RebootSystemClean`), which the HLE turns into `power.reboot` when an update is waiting for a reboot, so the reboot is real.

`IsSystemUpdateAvailable` (0x2A) is not called by this path; it is answered from a background `update.check` (at most one a minute) for other callers.
The nim:u cancel call maps to `update.cancel`.

### State mapping (sysbridge phase → what the applet is told)

| `update.status.phase` | `SystemUpdateProgress.state` | `last_operation_result` | Applet shows (found by trying each) |
|---|---|---|---|
| `checking` | 2 (fetching) | 0 | the "checking" state |
| `downloading` | 4 (installing) with `done`/`total` of the real `ota.stage` | 0 | progress |
| `reboot_required` | 5 (complete), titles 1/1 | 0 | "The system update is complete. The system will now be restarted." |
| `up_to_date`, `idle`, `available` | 6 (system updates disabled) | 0 | "This system is up to date." |
| `error` | the state that was running (default 2) | `error.result` (non-zero) | "An error has occurred. Unable to update. The system will now be restarted." |
| sysbridge not reachable | 5 | `0xD880D386` (052-0902, `no_connection`) | the same error dialog |

After OK on the "up to date" dialog, Settings quits to HOME. The error dialog can restart the emulated system.
After OK on the completion dialog, the HLE requests a device restart into the selected slot. In EternalOS Settings, the install
confirmation includes the restart and the app requests `update.reboot` when the worker reaches `reboot_required`.

## Errors

Nintendo's System Update applet shows the **same generic text for every failure** ("An error has occurred. Unable to update.") and no code, whatever result
we return. EternalOS Settings shows the message from `update.status.error.text`. The short code is in `update.status.error.code`
and the corresponding result is logged by Azahar.

Codes are `052-NNNN`: module 52 (NIM) and a description number, so they look like a real 3DS code. The description is 10 bits in the 32-bit result,
so the numbers are 901..999 (they need to fit 10 bits; they are ds-os's own numbering and do not claim to match a real NIM code).
Result layout: description bits 0..9, module bits 10..17 (52), summary bits 21..26, level bits 27..31 (permanent).

| ota error | code | result | text |
|---|---|---|---|
| `network` | 052-0901 | `0xD880D385` | Could not reach the update server. |
| `no_connection` | 052-0902 | `0xD880D386` | No Internet connection. |
| `empty_manifest` | 052-0903 | `0xD880D387` | The update server has no release yet. |
| `clock` | 052-0904 | `0xD8A0D388` | Set the date and time, then check for updates again. |
| `bad_signature` | 052-0910 | `0xD8A0D38E` | The update is not signed by a trusted key. |
| `unsigned` | 052-0911 | `0xD8A0D38F` | The update has no signature. |
| `bad_manifest` | 052-0912 | `0xD8A0D390` | The update description is damaged. |
| `unsupported_format` | 052-0913 | `0xD8A0D391` | This update needs a newer system. |
| `wrong_channel` | 052-0914 | `0xD8A0D392` | The update is for a different channel. |
| `expired` | 052-0917 | `0xD8A0D395` | The update information is out of date. Check again later. |
| `bad_host` | 052-0915 | `0xD8A0D393` | The update is hosted on a server this system does not trust. |
| `insecure_url` | 052-0916 | `0xD8A0D394` | The update is offered over an insecure connection. |
| `hash_mismatch` | 052-0920 | `0xD8A0D398` | The downloaded update is damaged. |
| `bad_blob` | 052-0921 | `0xD8A0D399` | The downloaded update is damaged. |
| `empty_image` | 052-0922 | `0xD8A0D39A` | The downloaded update is empty. |
| `low_battery` | 052-0930 | `0xD860D3A2` | Battery too low to update. Plug in the charger. |
| `no_space` | 052-0940 | `0xD860D3AC` | Not enough free space for the update. |
| `saves_no_space` | 052-0942 | `0xD860D3AE` | Free up N MB so saves can be backed up first. |
| `saves_backup_failed` | 052-0943 | `0xD960D3AF` | Saves could not be backed up, so the update was not started. |
| `too_big` | 052-0941 | `0xD860D3AD` | The update does not fit this system. |
| `no_boot_for_device` | 052-0950 | `0xD880D3B6` | This update is not for this device. |
| `too_old` | 052-0951 | `0xD8A0D3B7` | This system is too old to update directly. |
| `slot_unavailable` | 052-0960 | `0xD8A0D3C0` | The other system slot is not available. |
| `bootctl_failed` | 052-0961 | `0xD960D3C1` | The bootloader refused the update. |
| `busy` | 052-0962 | `0xD8A0D3C2` | Another update step is running. |
| `nothing_staged` | 052-0963 | `0xD8A0D3C3` | Nothing downloaded to install. |
| `resume_pending` | 052-0964 | `0xD8A0D3C4` | Resume your saved game before updating. |
| `game_running` | 052-0965 | `0xD8A0D3C5` | Save and close your game before updating. |
| `cancelled` | 052-0970 | `0xD920D3CA` | The update was cancelled. |
| `ota_unavailable` | 052-0990 | `0xD880D3DE` | Updates are not set up on this system. |
| `bad_config` | 052-0991 | `0xD960D3DF` | The update settings are damaged. |
| `bad_keyfile` | 052-0992 | `0xD960D3E0` | The update keys are damaged. |
| `internal` | 052-0999 | `0xD960D3E7` | The update failed. |

The three engine-internal errors `nothing_to_apply`, `no_previous` and `bad_value` map to `internal`. An unknown error maps to `internal` (052-0999) too; a unit test checks that every
device-side error the engine can raise has a row. The glue itself adds the two pre-checks the engine does not do: **low battery** (below 30 % and not charging) and **not enough free space**
(under 32 MiB in the state directory) refuse before the download starts, so nothing is written.

## Saves are backed up first
After checking for an update, sysbridge checks battery, free space, the current session, and the pending resume marker.
Save and close a running game before installing. Sysbridge uses Azahar's running title and the DS, DSi, and RetroArch launch
information. When it cannot distinguish a game from a firmware or homebrew session, it refuses the install.
`UpdateBridge._backup_saves()` then snapshots the saves. The install refuses with 052-0942 if free space is below twice
the save size, or 052-0943 if another backup error occurs. See [Saves](saves.md).

Sysbridge checks the session and resume marker again after the backup, before switching, and before restarting into the
update. This also covers the `power.reboot` request from Nintendo's completion dialog.

## One update at a time

`UpdateBridge` holds one worker. A second `update.start` while it runs returns `started:false` with the owner and the running
status. The legacy sysbridge command `ota.apply` also starts this worker. `ota.apply` with `switch:false` only stages the
update. `seq` increases with each new run. `update.dismiss` clears a shown error or "up to date".

## Status

- Verified: unit tests (including `reboot_required` only after the slot is marked, and `update.status.last_result` after a rollback). In the Mac VM (real Azahar,
  all seven patches), reaching System Update by booting System Settings directly (below) and tapping, `tests/system-update.sh` passes all seven scenarios:
  1 up to date, 2 no network (error dialog, real reboot), 3 download progress, 4 a second menu joining, 5 complete dialog, real reboot into slot b, `boot_ok`
  from the boot-health step, "up to date" on 0.2.0 through the same menu, 6 a release whose slot never gets healthy (the fake bootloader runs out of tries,
  falls back to the old slot, marks the new one bad; `ota.status` and `update.status` report `rolled_back`), 7 low battery (below). In every scenario the update
  was started by Nintendo's menu (owner `nim`), never by sysbridge. The run count is in the task report, not here.
- **Low battery (7) has two layers, and Nintendo's is the stricter.** On battery the applet needs level 3 before it calls the NIM service (Azahar maps
  the percentage linearly, level = pct*4+1, so 50 % and up; probed in the VM: 55 % goes on, 40 % and 30 % stop). Below that it shows its own "Battery power is
  running low ... the update will begin automatically" dialog and starts nothing, so sysbridge sees nothing (7a). sysbridge's pre-check (below 30 % and not
  charging, error 052-0930) therefore cannot be reached through Nintendo's menu on battery; it is the backstop for the ds-os app, which has no such gate (7b, over the
  bridge). The applet's own refusal is not a generic error screen: it is that waiting dialog. Raising sysbridge's limit to meet the applet's would only duplicate it.
- **VM disk:** the test image is built without a journal (flash wear, `build.sh`). In the VM that corrupted the root after a reboot within about 30 s of boot (the
  broken-slot loop reboots at ~24 s, and an error screen's restart can come that early): stale block bitmaps (`e2fsck`: blocks claimed by two files, unattached
  inode), fsck at the next boot failed and the guest sat in systemd emergency mode with no root password. A pristine image did the same (2 reboots were enough, with or
  without a `sync` first); with a 32 MiB journal 6 of 6 were clean. `tools/imgsync-mac.sh` now adds the journal to the test image. Why the journal-less root loses
  writes at a VM reboot is not found (the guest runs `systemctl reboot` normally); whether the RG DS root, also journal-less, can lose writes the same way at a reboot
  right after boot is **not checked** and is worth a test on the device. The earlier "freeing already freed block" and the one scenario-2 hang were this or the
  QEMU/HVF idle state below, not `debugfs`.
- **The scenario 2 hang** (serial silent, QEMU 0 % CPU, black screen) happened once in the first run of this branch and once before it, on journal-less images, right
  after the OK tap on "up to date" (Settings quitting to HOME). QMP said `running`, vCPU 0 alternated between idle and timer-interrupt code, a keypress and a tap did
  nothing, and the memory dump had no oops, lockup or hung-task line. Not root-caused and not seen since the journal was added (about ten runs), so the journal may be
  the cause (a hung root fs would look like this: userspace blocked, kernel idle) or it may still be there. `host/mac/run.sh` now writes everything the guest says on the
  serial console to `$R/serial.log`, and `TRACE=1 tests/system-update.sh` makes the guest add kernel messages at loglevel 7, the journal of the units that matter and a 3 s
  heartbeat (load, memory, D-state tasks, Azahar's state) to it, so a recurrence leaves its last words.
- **Harness timing:** right after Settings quits to HOME the guest is busy for a minute or more (HOME loads on llvmpipe) and the serial shell does not answer; the old
  screenshot-after-tap retries hid that. Taps that quit or reboot now skip the screenshot (`NOSHOT=1`, it raced the reboot and sat at a login prompt) and the script
  waits for the shell (`guest_ready`) instead.
- **UI route:** System Settings is booted directly, not through HOME: `eternalos-azahar` boots the file named in `/run/eternalos-test/boot-file` instead of HOME
  (tmpfs, so never present on a device and gone after a reboot). The script writes the Settings `.app` there and restarts Azahar; Other Settings > page 5 >
  System Update are then taps on that one screen. There is no fallback that starts the update through sysbridge: if the update does not start, the run stops.
  (A hook that opens Settings from inside HOME was tried first: HOME keeps the screens and Settings never shows.)
- **Log lines:** `eternalos: system update phase ...` and the other `eternalos:` lines were always written, at Warning and Info, which the default `*:Info` filter keeps.
  Azahar's file log only flushes for Error and up, so they sat in the stdio buffer until Azahar exited. 0007 now flushes after each Info-or-higher `eternalos:` line
  (`src/common/logging/backend.cpp`); scenario 3 checks that the phase lines are in the log while Azahar runs.
- Image sync: do it once on a fresh clone of the pristine image (`cp -c`); `imgsync-mac.sh` also now creates directories only when missing (debugfs `mkdir` on an
  existing one leaked an unlinked inode) and ends with a read-only `e2fsck`.
- `fx` in the test script lost the quoting of `--notes "Faster HOME launch."`, so the publish of 0.2.0 failed and scenarios 3-5 had no update to find; fixed.
- The patch applies on base + 0001..0006 (checked by building it).

## Test

- `python3 -m unittest tests.unit.test_update_bridge` (host, no VM). Note: with `-I` the repo root is not on `sys.path` and `tests.*` does not import; run it without `-I`.
- `tests/system-update.sh` (Mac arm64 VM, `docs/mac.md`; needs `tools/imgsync-mac.sh IMG AZAHAR` first). Against a local server (`tests/guest/ota-vm-fixture.py serve`,
  127.0.0.1:8099) that serves releases signed with `ota/testkey.py` (never a real key); the VM has no A/B bootloader, so the fixture plays one with `FakeBootControl`:
  up to date → no network (error + real reboot) → publish 0.2.0 → download progress → second menu joins → reboot → new slot boots → `boot_ok`
  → up to date on 0.2.0 → publish a broken 0.3.0 → reboots until the tries run out → fallback to the previous slot → low battery (7a applet, 7b sysbridge). Screenshots of each step go to `$R/shots/su-*.png`; they show Nintendo's UI and are not committed.
- Goldens: none changed by this work.
