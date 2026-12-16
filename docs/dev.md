# Developer access (SSH)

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
password; empty passwords are refused. Anyone who can reach sysbridge's local socket can read the password with `dev.password`, as any local
process can change any other setting; the password is not in `settings.json`, any log, or a report bundle.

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
