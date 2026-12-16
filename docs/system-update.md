# System Update: Nintendo's menu runs the ds-os OTA engine

Both menus update the same way. **System Settings > Other Settings > System Update** (Nintendo's applet) and the ds-os settings app
call the same sysbridge commands (`update.*`, `docs/sysbridge-api.md`), which drive the OTA engine (`ota.*`, `docs/ota.md`). Exactly
one update runs at a time, whichever menu started it; the other menu sees the first one's progress. The ds-os app adds what Nintendo's
screen has no room for (changelog, channel, auto-update, rollback).

```
Nintendo System Update applet --(IPC)--> Azahar nim:u HLE --(update.*)--\
                                                                         sysbridge/update_bridge.py --> ota.engine (check, stage, switch)
ds-os settings app ---------------------(eos:sb, update.*)-------------/                                   |
                                                                                    reboot: apt RebootSystem -> power.reboot -> systemctl reboot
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

After OK on the "up to date" dialog, Settings quits to HOME. After OK on the error or complete dialog, the guest reboots: after an error that is a restart
into the same slot; after a staged update it boots the new slot.

## Errors

Nintendo's System Update applet shows the **same generic text for every failure** ("An error has occurred. Unable to update.") and no code, whatever result
we return; it does not call the error applet itself. The short code is therefore exposed in `update.status.error.code` (the ds-os app shows it with the text) and in
the Azahar log. Showing it on Nintendo's own dialog would need the HLE to start the error applet; not done.

Codes are `052-NNNN`: module 52 (NIM) and a description number, so they look like a real 3DS code. The description is 10 bits in the 32-bit result,
so the numbers are 901..999 (they need to fit 10 bits; they are ds-os's own numbering and do not claim to match a real NIM code).
Result layout: description bits 0..9, module bits 10..17 (52), summary bits 21..26, level bits 27..31 (permanent).

| ota error | code | result | text |
|---|---|---|---|
| `network` | 052-0901 | `0xD880D385` | Could not reach the update server. |
| `no_connection` | 052-0902 | `0xD880D386` | No Internet connection. |
| `empty_manifest` | 052-0903 | `0xD880D387` | The update server has no release yet. |
| `bad_signature` | 052-0910 | `0xD8A0D38E` | The update is not signed by a trusted key. |
| `unsigned` | 052-0911 | `0xD8A0D38F` | The update has no signature. |
| `bad_manifest` | 052-0912 | `0xD8A0D390` | The update description is damaged. |
| `unsupported_format` | 052-0913 | `0xD8A0D391` | This update needs a newer system. |
| `wrong_channel` | 052-0914 | `0xD8A0D392` | The update is for a different channel. |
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
| `cancelled` | 052-0970 | `0xD920D3CA` | The update was cancelled. |
| `ota_unavailable` | 052-0990 | `0xD880D3DE` | Updates are not set up on this system. |
| `bad_config` | 052-0991 | `0xD960D3DF` | The update settings are damaged. |
| `bad_keyfile` | 052-0992 | `0xD960D3E0` | The update keys are damaged. |
| `internal` | 052-0999 | `0xD960D3E7` | The update failed. |

The three engine-internal errors `nothing_to_apply`, `no_previous` and `bad_value` map to `internal`. An unknown error maps to `internal` (052-0999) too; a unit test checks that every
device-side error the engine can raise has a row. The glue itself adds the two pre-checks the engine does not do: **low battery** (below 30 % and not charging) and **not enough free space**
(under 32 MiB in the state directory) refuse before the download starts, so nothing is written.

## Saves are backed up first
`UpdateBridge._backup_saves()` (one call site in `_run`, after the pre-checks, before `ota.apply`) snapshots the saves (`docs/saves.md`). Not enough room
(free < 2x the saves) refuses the update: `052-0942` "Free up N MB so saves can be backed up first."; any other backup failure is `052-0943`.

## One update at a time

`UpdateBridge` holds one worker. `update.start` (from either menu) starts it; a second `update.start` while it runs returns `started:false` with the owner and the running status, so
the second menu simply shows the same progress. An update started directly through `ota.apply` (the engine's own API) is also seen: `status` reads the engine, not only the glue's own state.
`seq` increases on every phase change so a client can tell a new run from the old one. `update.dismiss` clears a shown error or "up to date".

## Status

- Verified: unit tests (including `reboot_required` only after the slot is marked). In the Mac VM (real Azahar, all seven patches, binary rebuilt), reaching
  System Update by booting System Settings directly (below) and tapping, one full run passed: 1 up to date, 2 no network (error dialog, real reboot),
  3 download progress (0 < pct < 100 mid-download), 4 a second menu joining the running update, and the first half of 5 (the "update is complete" dialog,
  sysbridge `reboot_required`, staged slot marked active=b). In every one of those the update was started by Nintendo's menu (owner `nim`), never by sysbridge.
- NOT verified: the reboot into the new slot with `boot_ok`, up to date on 0.2.0, the rollback walkthrough (6), and low battery through the UI (7). **No run has
  passed the whole script, so the three-green-runs bar is not met.** The reboot after the install dropped the guest into systemd emergency mode on an image
  synced with `debugfs` (`EXT4-fs error ... freeing already freed block`, although `e2fsck -fn` called the image clean; a pristine image survived the same
  writes and reboot). `tools/imgsync-mac.sh` now writes with a loop mount in the colima VM instead; the one run after that change hung the guest in scenario 2
  (serial silent, QEMU idle) and was not repeated. Open: run it again on the loop-mount image and find out which of the two it was.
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
  up to date → no network (error + real reboot) → low battery (error + real reboot) → publish 0.2.0 → download progress → second menu joins → reboot → new slot boots → `boot_ok`
  → up to date on 0.2.0 → publish a broken 0.3.0 → reboots until the tries run out → fallback to the previous slot. Screenshots of each step go to `$R/shots/su-*.png`; they show Nintendo's UI and are not committed.
- Goldens: none changed by this work.
