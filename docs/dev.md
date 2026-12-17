# Developer access (SSH and adb)

The OS ships with developer access. It is controlled from **Settings > Developer** (`docs/settings-app.md`), backed by
`sysbridge/dev.py` and the unit `eternalos-ssh.service` (dropbear).

## Defaults and why
| Setting | Default | Why |
|---|---|---|
| Developer page | visible | no tap trick: a developer device should not have to be unlocked first |
| `dev.ssh.usb` (SSH over USB) | **on** | listens only on the USB gadget network's address (the NCM link, `169.254.170.2`), so it needs the cable and physical access |
| `dev.ssh.wifi` (SSH over Wi-Fi) | **off** | one toggle on the page; the Wi-Fi address is on a network the owner may not control |
| Password | random per device | generated on first boot, 12 characters; **no shared default password**. Show / New password on the page |
| Keys | accepted | `/storage/.ssh/authorized_keys` and `<data>/eternalos/dev/authorized_keys` (merged; no restart needed beyond the next rebind) |
| Host key | generated on first boot | ed25519 in `/var/lib/eternalos/dev/host_ed25519` on the data partition, so it survives reboots and OTA updates |

The user is `root`. Password login uses the system root password that sysbridge sets (chpasswd, from stdin) on every start from the stored
password; empty passwords are refused. The password is revealed (`dev.password`), made new, and SSH or USB debugging turned on, only after the person holds L + R for 2 seconds on the device (SR-06, docs/sysbridge-api.md "On-device confirmation"): a local process cannot do it alone. Turning them off needs nothing. The password is not in `settings.json`, any log, or a report bundle.

## Connecting
**USB.** Plug the device in with a data cable. The host gets a link-local address from the device's DHCP; the device is `169.254.170.2`.
```
ssh root@169.254.170.2          # password: Settings > Developer > Show Password
ssh-copy-id root@169.254.170.2  # optional: use keys from then on
```
**Wi-Fi.** Join a network, turn on **SSH over Wi-Fi**, read the address on the **Addresses** row (USB first, Wi-Fi second), then
`ssh root@<wifi address>`. Turning it off closes the Wi-Fi listener within five seconds. DHCP address changes are followed automatically.

First connection: compare the fingerprint ssh shows with the **Host Key** row (tap it for the whole value). After **New Password** the old
password stops working at once; existing sessions stay open.

## How it works
- sysbridge computes the bind list: the USB address if `dev.ssh.usb`, the Wi-Fi address if `dev.ssh.wifi` (interfaces `usb0` / `wlan0`, or the
  profile's `dev.usb.iface` / `dev.wifi.iface`). It never listens on `0.0.0.0`. It writes `/run/eternalos-ssh/env` (`ETERNALOS_SSH_BIND`, `ETERNALOS_SSH_KEY`),
  merges authorized keys into `/run/eternalos-ssh/keys/authorized_keys` and restarts `eternalos-ssh.service` when the list changes. A 5 s poll follows
  link and DHCP changes; nothing is listening while no wanted address exists.
- Profile `dev.dir` moves the state directory (default `<settings dir>/dev`, i.e. `/var/lib/eternalos/dev`).
- Package: `dropbear-bin` (`image/packages.txt`, `host/mac/Dockerfile.rootfs.tail`, `tools/imgsync.sh`).

## RG DS file mode
`devices/rgds/boot/eternalos-usbnet.sh` (branch `eternalos-rgds-own-image`) sets up the NCM gadget and starts its own key-only dropbear on port 22.
When that branch lands, its final `exec dropbear ...` line should go (the gadget and `udhcpd` parts stay), otherwise it and `eternalos-ssh.service` fight
for the port; sysbridge then owns the listener, and its host key lives in `/var/lib/eternalos/dev` (set profile `dev.dir` to `/data/ssh`-style storage to
keep the key that script already generated). Its `authorized_keys` copy from ROCKNIX's `/storage/.ssh` is covered by the merge above.

## Tests
`tests/unit/test_dev.py` (defaults, binds follow settings and addresses, rotate, host key kept, password never in logs / argv / settings /
report bundle), `tests/settings-app/run.sh` (the page, no overflow in both themes), `mockups/settings/test.mjs`, and `tests/ssh.sh` (VM: login over
dummy USB and Wi-Fi links, refused until enabled, rotate, host key across a reboot).

## USB debugging (adb)
**Settings > Developer > USB debugging (adb)** (`dev.adb.usb`, **off by default**) lets stock platform-tools `adb` use the device over the cable:
`adb shell` (real exit codes), `push` / `pull`, `exec-out screencap -p`, `shell input tap|swipe|keyevent`, `logcat`, `forward` / `reverse`, `reboot`.
Served by **ewdbd** (https://github.com/BrandonKowalski/ewdb, Apache-2.0, Go, no cgo; pinned in `third_party/ewdb/`), USB only: it has no Wi-Fi mode.

| | |
|---|---|
| Setting | `dev.adb.usb`, bool, default **false**; `dev.adb` returns `enabled`, `running`, `state` (`off`, `on, no sign-in`, `waiting for the USB gadget`, `failed: ...`), `auth`, `warning` |
| Unit | `eternalos-adb.service` (`ewdbd -c /run/eternalos-adb/ewdbd.conf`, `EWDB_MSOS=1`), started and stopped by sysbridge (`sysbridge/adb.py`); no `[Install]` |
| Gadget | adds / removes the FunctionFS function `ffs.adb` (class FF/42/01, instance `adb` mounted at `/dev/usb-ffs/adb`) in the composite gadget `usbbridge/gadget.py` builds. configfs only changes functions while the UDC is unbound, so the toggle unbinds, edits, and rebinds once: the host re-enumerates the same device (NCM and the bridge function stay linked), it does not drop them |
| State | `/var/lib/eternalos/adb` (serial); generated config `/run/eternalos-adb/ewdbd.conf` |

**ewdbd config** (generated each enable): product name `eternalos`; model and device id from the device profile (`name`, `device`); serial from the
gadget's; `getprop` / `logcat` / `input` / `screencap` / `bugreportz` map to the bundled tools; `reboot` (and `.bootloader` / `.recovery`) to
`systemctl reboot`; `root` says it already is. `input keyevent` names (`HOME`, `POWER`, `VOLUME_UP`, `VOLUME_DOWN`) come from
`devices/<id>/buttons.toml` (`eternalos-sys-buttons`; not on main, read when present, profile `dev.adb.devices_dir`, default `/opt/eternalos/devices`).
Those key files are unverified on hardware.

### Auth: NOT enforced (finding)
ewdbd does **not** implement the adb `AUTH` exchange. The constant exists (`internal/wire/wire.go:19`) but `internal/session/session.go:105-113`
answers every `CNXN` with a `CNXN` and never sends or checks `AUTH`; `docs/design.md:305-306` says it on purpose ("USB connections are trusted ...
physical access"). So with the toggle on, **anyone who plugs in a cable gets a root shell** (`adb shell`, `push`, `pull`). Consequences here:
- the toggle is **off by default**, the Developer page shows `adb` state as "on, no sign-in", and the setting's help says "No sign-in";
- SSH over USB (key or password) is the authenticated way in; adb is for a computer you trust. There is no "Allow this computer" prompt yet;
- turning the toggle off removes the function immediately (the host sees the adb interface disappear).

Proposed patch (not applied: about 150 lines in the vendored code, more than a build config): in `session.go`, after `CNXN`, send `AUTH` type 1 (TOKEN, 20
random bytes); verify the host's `AUTH` type 2 (SIGNATURE: RSASSA-PKCS1-v1_5 / SHA-1 over the token, Go `crypto/rsa`) against keys parsed from the adb
public-key format (`adb_keys`: base64 of the `RSAPublicKey` struct, little-endian words and Montgomery constants) in `/var/lib/eternalos/adb/adb_keys` (and
`/storage/.android/adb_keys`); on no match send TOKEN again, and on the host's `AUTH` type 3 (RSAPUBLICKEY) ask sysbridge to show "Allow this computer" with the
fingerprint, store the key on Allow, and reply `CNXN`. A simpler first cut is the same without the prompt: accept only keys already listed in `adb_keys`, added
over SSH. Do this in a PR to ewdb rather than a fork if it is wanted.

### Windows
The adb interface needs WinUSB bound under the standard adb class (FF/42/01) and adb's interface GUID `{F72FE0D4-CBCB-407D-8814-9ED673D0DD6B}`.
Upstream's FunctionFS descriptors carry no MS OS descriptors, so `third_party/ewdb/patches/0001-ffs-ms-os-winusb.patch` adds an MS OS 1.0 compat ID
(`WINUSB`) and the `DeviceInterfaceGUID` extended property, enabled by `EWDB_MSOS=1` (set by the unit). Our gadget already serves MS OS 1.0
(`os_desc`, `qw_sign MSFT100`, vendor code `0xCD`); each FunctionFS function brings its own function-relative compat ID, so the bridge function
(FF/44/53, WebUSB) and adb both bind WinUSB, and NCM keeps its own driver. **Untested on Windows**; MS OS 2.0 is not available (kernel).

### Tests
`tests/unit/test_adb.py` (setting default off, function add/remove on a fake configfs, UDC unbound during the change, service start/stop/restart,
rollback on failure, waiting for the gadget, ewdbd config and `[keys]`), `tests/adb.sh` (Linux with dummy_hcd + stock `adb`: `adb devices`,
`shell 'echo hi; exit 3'` exits 3, 1 MB push / pull, `exec-out screencap -p` PNG, off removes the device while NCM stays; needs root, exits 77 when a
prerequisite is missing; **not run on macOS**), `tests/settings-app/run.sh`, `mockups/settings/test.mjs`.

## Rescue listener (`eternalos-rescue.service`)

When ssh (above) is not up, `sysbridge/rescue.py serve` still answers on the USB gadget interface (`usb0`) only, port 2222 (`SO_BINDTODEVICE`, v4 and v6; never Wi-Fi).
Each connection is a `dropbear -i`; the keys are the plain public keys of `/storage/.ssh/authorized_keys` (and the data dir's), each rewritten with
`command="rescue.py cmd",no-pty,no-*-forwarding`, so a key can run exactly `status`, `logs [N] [unit ...]`, `reboot`, `reboot-rocknix`. `logs` goes through the bug-report scrubber
(`report.scrub`, with the game library and Wi-Fi names) and is refused if the scrubber cannot be imported. Host side: `tools/rescue.sh`. The unit has no dependency on sysbridge, the kiosk or
the data partition (`Before=` both, `Restart=always`, `KillMode=process` so a reboot's forced-reboot timer outlives the unit's stop). Tests: `tests/unit/test_rescue*.py`, `devices/rgds/preflight.sh` case R.
