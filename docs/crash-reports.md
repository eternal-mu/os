# Crash and error reports

EternalOS records crashes, boot failures and install/management errors on the device, asks the user once what to do with them, and sends them through the
existing problem-report pipeline (`docs/bug-reports.md`): the same report-v2 ZIP, scrubbing, install id, offline queue and our hosted `diag-report` service (`dev/problem-reports.md` in the CE repo).
There is no second pipeline. Code: `sysbridge/crashwatch.py` (stdlib only, notices), `sysbridge/crashes.py` (records, consent, limits), `sysbridge/report.py`
(the ZIP and upload).

## What is captured, per source

| Source (`process`) | How it is noticed | Recorded |
|---|---|---|
| Azahar (`azahar`) | `eternalos-azahar` runs it as `crashwatch.py run --name azahar -- ...` | signal or exit code |
| melonDS (`melonds`) | `modes/common/runtime.py` wraps the launch the same way | signal or exit code |
| sysbridge, buttons, eternalos-usbd (`usbd`), kiosk | systemd `ExecStopPost=-... crashwatch.py unit <name>` reads `$SERVICE_RESULT`, `$EXIT_CODE`, `$EXIT_STATUS` | signal / exit code / `oom-kill` / `watchdog` |
| kiosk hang | the supervisor restarts a hung kiosk and calls `on_restart` | `hang` |
| first-boot app (`firstboot`) | wrapped like Azahar; its install failures: `firstboot.install` | crash, or error `install` + code |
| transition overlay (`transition`) | the overlay's own death, when not asked to close | signal or exit code |
| OTA (`ota`) | verify / apply / rollback failures | error, step + code |
| USB bridge | file copy failures (games, music, saves) over the bridge: `IO` and `VERIFY` replies only | error `bridge`, code |
| Kernel panic, watchdog reset, failed boot | next boot reads pstore (ramoops), the watchdog's boot status and `last-boot.log` | kind `boot` |

Every record has: process, signal / exit code (or step + error code), mode (`3ds`/`ds`/`dsi`), EternalOS version and build, uptime, the **last 300 scrubbed log
lines** (the process's own log and the sysbridge/kiosk journals), and a backtrace when it is cheap: `coredumpctl info` if present; otherwise the kernel's fault
line (`comm[pid] ... in module[...]`), which gives the module names. The RG DS image has no `coredumpctl` and no gdb; its `/etc/eternalos/corehook.sh` core_pattern pipe
saves `<time>-<comm>-<pid>-sig<N>.{core.gz,maps,status}` in `/data/crash`. **Cores are never uploaded and are deleted right after the summary is made** (also
orphan ones, by `sweep_cores`). A file named `KEEP` in the folder means a developer is collecting cores there: nothing in it is touched.

Errors are only recorded when the failure is not the user's doing: `step_failed`, `io`, `verify`, `hash_mismatch`, `bad_signature`, `bootctl_failed`, `damaged`,
`internal`... Busy, cancelled, network, files-missing and refusals (a wrong card, a bad password) are not reported.

**Signature**, the stable key for dedupe and the backend (the manifest's `crash.signature`): `process:signal:frame>frame>frame` (top three frames' symbols or modules, no addresses),
`process:step:error`, `boot:<found,...>`, `process:exitN`. A SIGKILL is only a crash when the kernel log shows the OOM killer.

## Consent

First boot asks once, **Crash Reports**: "Send crash reports automatically?" **Yes** / **Ask each time** / **Never**, focus on **Ask each time**
(`firstboot/src/model.h`, setting `reports.auto` = `automatic` / `ask` / `never`, default `ask`). The 3DS settings applet has it on the **Crash reports** page
(schema page `crashes`, last page of the 3DS list so existing page numbers do not move, also in the DS/DSi list), which is also the **Reports page**: waiting count, the next title, **View**, **Send**, **Delete**,
**Send all**, **Delete all**.

| Setting | Behaviour |
|---|---|
| Automatically | record, then upload in the background (queue when offline). Limits below |
| Ask each time | record is kept (newest 20, 30 days) and shown on the Reports page; the user views the summary text and sends or deletes it |
| Never | nothing is sent; only the newest 5 are kept to look at, older ones are removed |

Limits on automatic uploads (state in `<reports dir>/crash-state.json`): one upload per signature per 24 h, at most 10 per day. A suppressed one adds to
`count` of the next upload of that signature. The hosted function has no separate allowance for automatic reports: its per-install limits (100 MiB a day, one report per 60 s) apply, and a 429 or 413 keeps the report queued.

## Files on the device

`<reports dir>/crashes/KR-XXXX-XXXX.zip` (the kdreport), `.json` (the record, exact below) and `.txt` (the summary the Reports page shows). `crashes/` is
cleaned by `Crashes._prune`: only regular files named like a record are touched, orphans of a deleted ZIP go, unexpected files stay. Events arrive through the
spool `/var/lib/eternalos/crash-spool` (mode 1733, so a game's user can drop an event but not read or delete others; at most 50 small JSON files, handled by the sysbridge loop).

Record JSON (`KR-XXXX-XXXX.json`):

```json
{"app_version": "eternalos 1.2.3", "auto": true, "build_type": "beta", "category": "crash", "code": "KR-CWDV-YPTA", "consent_version": 2, "count": 1, "created": 1797435161,
 "device_model": "RG DS", "kind": "crash", "mode": "3ds", "note": "", "sections": ["logs", "crash", "system", "settings"],
 "signature": "azahar:SIGSEGV:GetPixel>Draw>main", "source": "device", "title": "Azahar stopped (SIGSEGV)"}
```

The ZIP is report v2 (`docs/bug-reports.md` "What a report contains"): sections `logs`, `crash` (`crash/summary.txt`, `backtrace.txt`, `record.json`), `system`, `settings`; manifest
`crash` = `{kind, process, signal, signature, count}`; the upload's `begin` has `note: "auto:<kind>"` and `consent.textVersion` 2 (this Consent question's text). No pictures, no note, no game.

Connect (USB bridge verb `CRASH_SEND` 0x1E, `crashes.send_one{code, include_logs}`) sends one named record the same way as the applet's **Send**,
also when the choice is **Never** (the user asked); `include_logs` false uploads it without the `logs/` files.

Once sent, `state` (`sent` / `queued` / `refused`) is added; a waiting record has none.

## Kernel panics and hangs (RG DS)

- Kernel config deltas (`devices/rgds/card/kernel.sh`): `CONFIG_PSTORE`, `CONFIG_PSTORE_CONSOLE`, `CONFIG_PSTORE_RAM`, checked after `olddefconfig`. The pinned
  ROCKNIX config's PSTORE state was not inspectable here, so the delta is explicit.
- Device tree (`devices/rgds/boot/boot-rocknix.cmd`): U-Boot adds a `ramoops@7ff00000` node (1 MiB at 0x7ff00000, `no-map`, 128 KiB per record, 512 KiB console) to the DTB
  before `booti`. `preflight-static.sh` checks that `boot.scr` has it. **Not yet tried on a device**: the address was chosen to be above the kernel, initrd and DTB load
  addresses and in RAM on both RK3568 sizes; if a boot fails or `/sys/fs/pstore` stays empty after a panic, this is the place to look.
- Next boot, `Crashes.boot_event` reads `/sys/fs/pstore/*` (then removes them), the watchdog's boot status (WDIOF_CARDRESET) and FATAL / FAILED / panic lines in
  `/flash/eternalos/last-boot.log`, and makes one record of kind `boot`, signature `boot:<what was found>`.

## Tests

`tests/unit/test_crashes.py` (event classification, spool bounds, signatures, consent policy, rate limits, core deletion with symlinks / foreign names / `KEEP`,
record prune leaving unexpected files, scrubbing of game names, paths, Wi-Fi names and addresses in the summary, logs and bridge bundle, boot records, failure filter,
USB verbs, unit wiring), `firstboot/test/model_test.cpp` (the question), `tests/unit/test_ds_applet.py` / `test_settings_keys.py` (page, key).
`tests/crash-reports-vm.sh` is the VM scenario (kill Azahar with SIGSEGV; Automatically uploads to a fake server, Ask each time shows on the Reports page); written, not run on the Mac host.
