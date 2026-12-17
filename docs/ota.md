# OTA updates: design (2026-12-15)

Engine in `ota/`, API in `docs/sysbridge-api.md` (`ota.*`), release tools `tools/release` (real releases, `docs/release.md`) and `tools/ota-make-release` (tests), tests `tests/unit/test_ota*.py`.
Product behaviour (what the user sees) is in `docs/features.md` "OTA updates". This file is how it works underneath.

## Scope and rules
- One updater, inside sysbridge's process family. It replaces **only the ds-os system**. It never downloads, carries,
  reads or touches 3DS firmware, keys or the user's 3DS files. Nothing Nintendo is hosted or fetched, ever.
- Hosting is static files on our own server (any web server or object store; no server code, no database).
- The device ships only the **public** key. The signing key stays offline. The repo holds a **test key only**
  (`ota/testkey.py`, a fixed seed that the device image never trusts).
- Never write the active slot. Refuse an empty, unsigned, wrong-channel, wrong-device or mismatched manifest.

## Image layout: what is updated
| Piece | What | Shipped | Slots |
|---|---|---|---|
| **system** | Debian userland, Azahar, sysbridge, apps; one read-only image, identical for every device | every release | `system_a` / `system_b` |
| **boot** | kernel, device tree, boot files, the `devices/<dev>` file; one per device | only when its sha256 changed | `boot_a` / `boot_b` |
| **data** | sysbridge store (`/var/lib/eternalos`), Azahar user data, `private/` and the user's 3DS files | never | one, never replaced |

**One slot flag per device, system and boot switch together.** An update writes the inactive slot's system and boot, then
flips the flag once. If the device's boot piece did not change, the engine copies the active slot's boot piece to the
inactive slot locally (no download), so both slots always hold a matching pair and the flag stays a single bit. The
manifest therefore only has to carry a boot piece when it changed; the device decides by comparing sha256 with what
it has installed.

Everything mutable lives on **data**. The system image is read-only. The engine's own state is `/var/lib/eternalos/ota/`.
The update touches nothing else on data. Roll-forward/back safety for the store: sysbridge refuses to overwrite a
settings file with a newer `schema`; before switching, the engine copies `settings.json` to `ota/backup/` and
`reconcile()` restores the copy when, after a rollback, the live file is newer than the running sysbridge understands.

## Boot families
| | Android-style A/B (Qualcomm: Retroid Pocket Duo, AYN Thor) | U-Boot (Rockchip: RG DS, Anbernic DDS) |
|---|---|---|
| Slot flag | GPT slot attributes via the boot-control HAL / `abctl` / `fastboot set_active`: per slot `active`, `successful`, `unbootable`, `retry_count` | one text file on the esp, `eternalos/env.txt`, read and written by our `boot.scr` (the card has no saved U-Boot env): `boot_slot` (a/b), `boot_try` (tries left), `boot_ok`, per slot `ok_<s>`, `bad_<s>` |
| Switch | `set_active(slot)`: sets priority, `successful=0`, `retry_count=3` | `boot_slot=<new> boot_try=3 boot_ok=0 ok_<new>=0 bad_<new>=0`, one atomic rewrite of the file (temp + fsync + rename) |
| Boot-success mark | `mark_boot_successful` | `boot_ok=1 boot_try=3 ok_<s>=1` (sysbridge `BootHealth` calls `ota mark_good` once HOME draws) |
| Automatic rollback | **bootloader**: each boot of an unverified slot decrements `retry_count`; at 0 the slot is `unbootable` and the other slot boots. Nothing of ours needs to run | **boot script** (`devices/rgds/boot/boot.cmd`): `boot_ok=0` costs a try per boot (`boot_try` 3 to 0); at 0 the slot gets `bad_<s>=1` and the other slot, unless it is bad too, becomes `boot_slot` with `boot_ok=1`. The new slot therefore boots 3 times and the 4th boot is the old slot. A hung or panicked kernel or PID 1 no longer waits for the user to hold power: the card's kernel arguments carry `eternalos.wdt=1 watchdog.handle_boot_enabled=0 panic=5`, the initramfs arms the hardware watchdog (60 s timer), systemd takes it over (`RuntimeWatchdogSec=60`, `etc/systemd/system.conf.d/eternalos-watchdog.conf` in the release devpack) and a panic reboots after 5 s. The try was already spent before `booti`, so **a hang or panic costs a try by itself**: a bad new slot is left after 3 resets (about 1-2 minutes each) with nobody touching it. Not covered: a hang before the initramfs opens the watchdog (U-Boot does not arm it on the card; a few seconds of kernel start), and a hang while `boot_ok=1` (a confirmed slot is not counted). A slot whose boot piece will not load (empty, half written) is marked bad at once and the other one boots in the same power-on. State is saved *before* the kernel starts. A missing or corrupt env boots a |
| System slot | `system_a/b` partitions on UFS | `system_a/b` partitions on the microSD (GPT names; the standalone card, `devices/rgds/card`) |
| Boot slot | `boot_a/b` (+ `dtbo`, `vendor_boot` as needed), raw image | `boot_a/b` FAT partitions (`Image`, `initrd.img`, `dtb/`, `devpack.sqfs`): boot.scr loads them itself and passes `eternalos.slot=<s>` |
| Backend class | `AndroidAB` | `UBootEnv` (file backend; `ota.json` `bootctl` block `devices/rgds/card/bootctl.json`) |
| Status | slot layout on the Duo is unconfirmed (installer.md: "unproven") | Host-tested end to end against the real `boot.cmd` (`tests/unit/test_rgds_ab_update.py`); **not run on the device** (list: `devices/rgds.md` "A/B update: what the device must confirm"). The one-shot try next to ROCKNIX (`devices/rgds/boot/build.sh`) has no slots: bootctl `none` |

`BootControl` (see `ota/bootctl.py`) is the only thing the engine knows about boot: `booted()`, `active()`,
`set_active(slot)` (unverified, N tries), `mark_successful(slot)`, `is_successful(slot)`, `mark_unbootable(slot)`,
`tries_left(slot)`, and `target(kind, slot)` (the block device or file to write). `FakeBootControl` is a file-backed
simulation of the bootloader, including the retry countdown, so the whole lifecycle runs in tests. `AndroidAB` and
`UBootEnv` is not an external tool: it mounts the esp (`esp` in the config, read-only for a read, `rw,sync` for a write) for the one
operation, rewrites `eternalos/env.txt` whole (temp file in the same directory, fsync, rename, directory fsync; flock against our own other
processes), unmounts. It refuses to write where there is no `eternalos/` directory (not our esp), never marks the running slot unbootable,
confirms only the running slot and only while U-Boot's `boot_slot` is that slot, and keeps unknown keys. `booted()` is `/run/eternalos/slot`
(written by the initramfs) or `eternalos.slot=` on the kernel line. `AndroidAB` runs `qbootctl` through an injectable runner and is tested
against a fake runner; neither has run on hardware.

## Manifest (one signed `manifest.json` per channel)
**Frozen by shipped cards:** the manifest `format` stays `1`, and the channels stay `stable`/`beta` at the same URLs (release tags `ch-stable`, `ch-beta`), until a bridge release has moved every device off the old reader. The Wi-Fi tag `eternalos-connect-wifi-v1` is a protocol constant and is never renamed. Cards link to `https://eternal.mu/os/` and `https://eternal.mu/os/connect/`: both pages must stay alive.

```json
{"format": 1, "channel": "stable", "version": "0.3.0", "build": 30, "released": "2026-12-20T10:00:00Z", "expires": "2027-03-20T10:00:00Z",
 "min_build": 20, "notes": "Faster HOME launch.",
 "system": {"url": "blobs/<sha256>.img", "size": 123456789, "sha256": "<hex>", "kind": "raw"},
 "boot": {"rgds":  {"rev": 4, "url": "blobs/<sha256>.boot", "size": 2570240, "sha256": "<hex>", "kind": "raw"},
          "rpduo": {"rev": 7, "url": "...", "size": 0, "sha256": "...", "kind": "raw"}}}
```
- `build` is a monotonic integer and orders releases. `version` is for display. The on-disk OTA state records a release
  high-water mark shared by all channels. Checks, staging, and slot switches require a build above that mark. The floor
  starts with the running release and advances when the bootloader accepts a new slot, including builds that later fail
  to boot. Downloading or verifying a release leaves the floor as it was. Existing state initializes the floor from
  the running build, known-good slots, and recorded boot failures. Manual rollback and undo can still select a
  previously good slot and preserve the floor. A slot with a pre-fix updater enforces its own release checks until
  the device boots a slot with the high-water check again.
- `expires` (SR-13): UTC `YYYY-MM-DDTHH:MM:SSZ`, covered by the signature. `build_release` (so `tools/release build`, `tools/ci-release` and `tools/rc-build.sh publish`) sets it 90 days ahead (`release.EXPIRES_DAYS`); `ci-release sign` refuses a manifest without one. The device checks it against its clock (a working clock is already needed for TLS): at or past `expires` the check fails with `expired` ("The update information is out of date", 052-0917), so a hostile server replaying an old signed manifest cannot hide newer releases forever. A channel with no new release must be re-published (same release, fresh manifest) inside the window, or every device's check reports `expired`. A malformed `expires` is `bad_manifest`.
  **Compatibility:** manifests without `expires` are already in the field (beta.1 and the rc builds on ch-beta, and beta.1 devices ignore the unknown key), so this release still accepts them. Once a device has accepted one manifest with `expires` it records that and refuses any later manifest without it (`expired`), so the replay window for legacy manifests closes per device on its first update check. A later release can make `expires` mandatory outright.
- `components` versions are monotonic per component: the OTA state keeps the highest version a verified manifest has offered (`component_floor`); an entry below it is dropped for that check and listed in the check result as `components_refused`, so an older validly-signed manifest cannot roll `hbmenu` back. The OS update in the same manifest is unaffected. Versions that are not plain dotted numbers are not ordered (they never raise the floor).
- `min_build`: the lowest installed build that may apply this directly. A device below it is told `too_old` (the release
  tool is then asked to publish a bridge release; the engine does not chain updates).
- `boot` has one entry per supported device name (`device.json` `name`). No entry for this device means **refuse** (never
  install a system whose boot piece is missing).
- `url` is either a path relative to the manifest's URL or an **absolute http(s) URL**. The publisher writes the bare file name (`<sha256>.img`), so a blob sits next to
  its manifest and follows it wherever the manifest is fetched from (the update host below); no github.com URL is baked into a signed manifest. The host must be the manifest's own host or one
  listed in `ota.json` `hosts`, else `bad_host` (052-0915) before any request; the scheme must be HTTPS (`insecure_url`, 052-0916; plain http only with
  the test-only `allow_http`). Blobs are named by sha256, so a re-uploaded release cannot change a blob under a signed manifest, and
  every blob is hash-checked: the host is untrusted, the signature and the hashes are the security.
- `components` (optional): independently updated pieces that are not part of the system image. Today one: `"hbmenu": {"version": "v2.4.5", "url": ..., "size": N, "sha256": "<64 hex>"}`, upstream's release `boot.3dsx` of the Homebrew Launcher. `url` follows the same host rules as blobs; the file is the raw `boot.3dsx` (not upstream's zip). A malformed entry is dropped, never fatal. Only a release that passed `tests/homebrew/verify-hbmenu.sh` is added (`tools/ota-make-release build --components FILE`). The device side is `sysbridge/hbmenu.py` (docs/homebrew.md section 2.1): hash and 3DSX-magic check, no downgrade, previous copy kept, atomic swap, never while the 3DS apps home runs.
- `kind`: `raw` (written byte for byte to the slot target) or `tar` (extracted into the slot's boot directory, for a
  device whose boot slots are directories rather than partitions; extraction rejects absolute and `..` paths).
- Detached signature `manifest.json.sig`: base64 of the 64-byte ed25519 signature over the **exact bytes** of
  `manifest.json` (no canonical-JSON step to get wrong). The device's key file holds one or more hex public keys, one per
  line; any match verifies (rotation: ship the next key in an update, then sign with it).
- ed25519 is implemented in pure Python (`ota/ed25519.py`, RFC 8032, checked against the RFC vectors): the device image has
  no extra Python packages to carry, and verification of a few KB takes milliseconds.

## Flow
1. **check**: fetch the channel's `manifest_url` and `<manifest_url>.sig`; verify signature, then structure; compare `build`.
   Result `available` with version, notes, sizes (system size only if the system differs; boot size only if changed).
   An HTTPS certificate date failure reports `clock` (052-0904) and asks the user to set the date and time. TLS certificate
   verification stays enabled.
   EternalOS Settings in the DS menu, DSi Menu and 3DS HOME Menu offers **Install update** after **Check for updates** finds a release.
   Confirmation starts `update.start`, the same path as System Update. Settings polls `update.status` and requests `update.reboot` only at `reboot_required`. Sysbridge checks battery and disk space, refuses while a game is open, and
   backs up saves before starting the install. See [System Update](system-update.md).
2. **download + write** (resumable): the inactive slot is marked unbootable/invalid first. Raw blobs stream **straight into
   the inactive slot** (no staging space needed on a small data partition). State records the byte offset; a resume
   re-hashes what is already written, then continues with an HTTP `Range` request (server answers 206; a 200 restarts
   from 0). `tar` blobs stage to a file in `ota/` then extract. Size must equal the manifest, sha256 must match.
3. **verify before switch**: read the slot back and check sha256 again. Sysbridge rechecks for a game or pending resume
   before selecting the verified slot.
4. **switch + reboot**: state records `pending` (from-slot, to-slot, build). The caller reboots (the engine never
   reboots by itself). Sysbridge checks again for an open game or pending resume before restarting into an update.
5. **boot-success mark**: after boot, sysbridge calls `mark_good` once the health check passes (HOME menu process alive
   60 s, `ota good` run by a systemd timer after `kiosk.service`). That marks the slot successful and makes the previous
   slot the rollback target.
6. **automatic rollback**: if the new slot never gets marked (crash loop, no HOME), the bootloader falls back after N=3
   failed boots (table above). On the old slot `reconcile()` sees `pending` but booted != pending target, records
   `rolled_back: true, failed_build`, marks the failed slot invalid, and the settings app can show "the update failed".
   The failed build is not retried automatically.
7. **user rollback**: `rollback` is allowed when the other slot holds a valid, previously-good image: it sets the other
   slot active and returns `reboot_required`. Rolling back marks the slot we leave as the new rollback target (symmetric,
   so "undo the rollback" works while the slot is intact). The next update overwrites it.

Auto-update (setting): when on, `maintenance()` (called by sysbridge on a timer and after Wi-Fi connects) does check +
download + write + verify and leaves the slot ready (`state: ready`). The switch waits for the user to install the update
from either menu.

## Guard: a saved game waiting to resume (docs/sleep.md)
A hybrid-sleep savestate is valid for the build that wrote it. Sysbridge checks the `resume-pending` marker before and after
the save backup, again before switching the slot, and again before rebooting into the update. The engine also checks the
marker before switching or rolling back. Background staging can proceed with a pending resume. Resume the game successfully
or discard the saved state before installing. OTA leaves the saved state in place.

## What survives an update
sysbridge store and the engine state (`/var/lib/eternalos`), Azahar user data, the user's 3DS files under `private/` and
`sdmc`, Wi-Fi profiles: all on **data**, never written by an update. The engine never opens anything under
those paths except its own `ota/` directory and the one-file store backup above.

## Hosting
**Where a card looks (Kyle 12-17): `https://updates.eternal.mu/os/<channel>/<file>`**, one stable address that names no repo (the Worker `upstream-updates`, `site/updates/`
in the CL repo, table `projects.json`; later projects are more entries). It answers 302 to the file in GitHub release `ch-<channel>` of `eternal-mu/os`
(`os-staging` does the same for `eternal-mu/docs`, for tests); anything else is 404, GET/HEAD only, nothing logged. Beta.1 is the first public image and
already carries these URLs, so where the files live can change without touching a card. Today `eternal-mu/os` is private and has no `ch-beta` release (it appears with the first release cut there, after the 17:00 move), so
the redirect ends in a GitHub 404 (or 401/403). The engine reads a **404/401/403** as plain "no update right now": `check` returns `available: false`, no error, nothing cached. **No connection,
DNS or timeout failures, a dropped transfer and 5xx** return `available: false, unreachable: true` (also no stored error): a **manual** check (the Settings Updates page in the 3DS,
DS and DSi apps through `ota.check`; `update.check` and `update.start` as a `check_failed` error) then says "Couldn't check for updates. Check Wi-Fi and try again.", never
"Up to date"; the **automatic** check (`maintenance`) stays silent. Either way the next check asks again. A manifest that is there but wrong (signature, channel, device, size) is
still an error. **Staging (`eternal-mu/docs`, public)** only builds and tags beta.1 (`docs/ci.md`); no card follows it, and the engine is host-agnostic (any HTTPS host that serves `Range`, any redirect chain of at most 5 hops).
```
release ch-stable           assets <sha256>.img, <sha256>.boot (content-addressed, accumulate), manifest.json, manifest.json.sig (replaced on each publish, --clobber)
release ch-beta             same, for the beta channel
release <tag>               CI only: the card image and the source parts (the manifest does not name them)
```
Device config, `/etc/eternalos/ota.json`:
```json
{"manifest_url": {"stable": "https://updates.eternal.mu/os/stable/manifest.json",
                  "beta":   "https://updates.eternal.mu/os/beta/manifest.json"},
 "pubkeys": "/etc/eternalos/ota-pubkeys", "channel_default": "stable", "hosts": [], "allow_http": false, "...": "release, state_dir, bootctl"}
```
The signature is fetched from `<manifest_url>.sig`; blob URLs in the manifest resolve against `manifest_url`. `hosts` (extra `host[:port]`
a manifest may name) and `allow_http` (a local test server) are off on a device.

**Redirects.** `updates.eternal.mu/...` answers 302 to `releases/download/...`, which answers 302 again and the bytes come from a CDN host (`objects.githubusercontent.com` and relatives).
`HttpFetcher` follows at most **5** redirects (`transfer.MAX_REDIRECTS`), every hop must be HTTPS (`RedirectPolicy`, same check as the first
URL), and the target host is not restricted: whatever it serves must match the signed sha256. **Resume** re-requests the *original*
asset URL with `Range: bytes=<offset>-` each time (the CDN URL is short-lived and never remembered); urllib carries `Range` across the
hops, the engine re-hashes what is already on the slot and checks the 206's `Content-Range` start. A host that answers 200 restarts from 0.

Publishing: `tools/ota-make-release build ... --out DIR` then
`tools/ota-make-release github --dir DIR --channel beta --repo eternal-mu/docs (--test-key | --key SEED) [--dry-run]` (`ota/github.py`):
the manifest is rewritten with bare blob file names, re-signed, and blobs then manifest are uploaded to `ch-<channel>`
(created if missing, `gh release upload --clobber`), manifest last. With `--tag` extras (the CI card and source parts) go to that release; with the same tag for both everything is one release. It refuses forbidden content and assets over 2 GiB before any `gh` call.
`--dry-run` prints the gh commands. `tools/ota-make-release serve` is a local range-capable server for tests (`/rN/<path>` redirects N
times, standing in for GitHub). The `tools/release` R2/rclone upload (`docs/release.md`) is the older static-host path and not a device default.
The image's trust store is `stage/overlay/etc/eternalos/ota-pubkeys` in the repo (public keys only).

## Key rotation
The device accepts a manifest signed by **any** key in `/etc/eternalos/ota-pubkeys`. To rotate without stranding devices:
1. `tools/release keygen --key ~/.config/eternalos-release/release2.seed` makes the new seed (build with `--key` to use it). Put the new public key **below** the old one in `ota-pubkeys`.
2. Cut a release signed with the **old** key that ships the two-key `ota-pubkeys`. Devices that install it now trust both.
3. Wait until the stable channel's installs have moved (a device that skipped it can only reach the new key through a `min_build` bridge
   release signed by the old key).
4. Sign later releases with the new key; once nothing old is out there, drop the old public key in a further release.
A leaked key cannot be revoked remotely: sign a release with the **old** key that carries only the new public key, and tell users to
update at once; a device that never installs it keeps trusting the leaked key.

## Compared tools
| | RAUC | SWUpdate | Mender | OSTree | systemd-sysupdate | **ours (`ota/`)** |
|---|---|---|---|---|---|---|
| Model | A/B slot images in a signed bundle | A/B or any handler, `.swu` | A/B + hosted server | content-addressed file trees, deploys | versioned partitions or files, picks the newest | A/B slot images, signed manifest |
| Boot families | U-Boot, GRUB, EFI, barebox **and a custom backend** | U-Boot env, GRUB, custom | U-Boot, GRUB (Android A/B: no) | needs a bootloader integration (GRUB, U-Boot) | EFI/BLS (systemd-boot); no U-Boot | Android A/B **and** U-Boot env behind one interface |
| Android A/B (Qualcomm) | no (custom backend only) | no | no | no | no | yes (`AndroidAB`) |
| Delivery | whole bundle (squashfs + manifest), streaming install | whole `.swu`, streaming | whole artifact | per-file deltas (fits many small updates) | per-image files over HTTP | per-blob over HTTP, boot piece only if changed |
| Signing | X.509/CMS (OpenSSL) | CMS or RSA | server-side keys | GPG / ed25519 | none by itself (dm-verity/GPG on the file) | ed25519, 64-byte sig, no libs |
| Size on a small device | C + glib, dbus, OpenSSL | C, Lua, many libs | Go client (~10 MB) + hosted server | C, glib, libostree + a repo | part of systemd, small | stdlib Python, ~1k lines |
| Fits our two needs | partly: U-Boot yes, Qualcomm no | partly: same | no: Android A/B missing, needs a server | no: our updates are whole images, and it does not solve boot slots | no: no U-Boot, no rollback counters | yes |

**Pick: our own, small engine.** RAUC is the nearest fit and would be adopted for the Rockchip family alone, but nothing on
the list drives Android-style A/B on Qualcomm (the first device), none of them does "one shared system image, one boot
piece per device, boot piece only when changed" without a custom layer, and each adds a native dependency and a
bundle format we would still have to wrap to run in the sysbridge process and answer `ota.status` for a settings app.
The unavoidable part of any choice is the same either way: a per-family boot-control shim of ~50 lines (`AndroidAB`,
`UBootEnv`). Everything else here is ~1k lines of stdlib Python that runs unchanged on the dev Mac and in CI. If the
Rockchip U-Boot path turns out to want RAUC's installer features, `UBootEnv` can be replaced by RAUC's `rauc status
mark-good` / `mark-active` without touching the API above.

## Not done yet (honest list)
- The GitHub loop (check, HTTPS download with redirects, verify, stage into slot b) has run against the real host from Linux (2026-12-17); inside the arm64 VM guest the same fetch still returned HTTP 404 (cause not found).
- `AndroidAB` / `UBootEnv` have not run on a device (they need the standalone card, not the ROCKNIX one-shot, which has no slots); slot layouts are as described, not measured.
- No delta updates, no bridge-release chaining, `expires` relies on the device clock (a wrong-but-recent clock can only shorten or extend the window; TLS already needs it correct).
- The health check that calls `mark_good` is specified here, not yet wired into systemd.
