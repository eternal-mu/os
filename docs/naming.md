# Naming

The product is **EternalOS**, part of (eternal.mu). Users never see `ds-os`, `eternalos`, `eternalos` or `duo 3ds`.

**Guard:** `tools/check_user_strings.py` lists the user-visible sources (screens, SMDH/banner titles, USB descriptors, logs,
bug-report names, installer page, labels, hostname, os-release, release asset names) and fails on the old names; it runs in
`python3 -m unittest discover tests/unit` (`test_user_strings.py`). Exceptions: `tools/user_strings_allow.txt`
(glob, regex, reason), kept tiny. To add a user-visible source, add it to `WHOLE` or `LITERALS` in the script.

## Internal, renamed later

One sweep later renames these together; they are internal ids, so each was kept to avoid churn on every branch.

| id | where | why kept |
|---|---|---|
| `eternalos-*` units, scripts, binaries (`eternalos-zram`, `eternalos-splash`, `eternalos-session`, `eternalos-ctl`), `eternalos-*.service` | `stage/overlay`, `devices/rgds` | unit and file names; shown in no UI |
| `/opt/eternalos`, `/etc/eternalos`, `/var/lib/eternalos`, `/run/eternalos`, `/run/eternalos-*`, `/usr/lib/eternalos-gpu`, `/etc/eternalos` | image, sysbridge, splash | paths; every script and test uses them |
| `ETERNALOS_*`, `ETERNALOS_*` env vars | sysbridge, azahar, melonds, firstboot, tests | env names |
| `eos:sb` service, `eternalos.*` kernel args (`eternalos.slot`, `eternalos.debug`, `eternalos.flash`) | azahar overlay, settings app, initramfs, bootloader configs | protocol and boot ABI with deployed cards |
| `ETOSMBX1` | `melonds/eternalos`, `settings-app/nds` | mailbox wire magic |
| `EternalOS` namespace, `eternalos_*` C symbols, `melonds/eternalos`, `azahar/overlay/src/core/eternalos`, `mockups/eternalos-shared` | source trees | identifiers and repo paths |
| `eternalos-firstboot` app_id | `firstboot/src/app.cpp`, `tools/screens_conf.py` | Wayland app_id matched by sway rules |
| `eternalos-slotN` NetworkManager profile ids | `sysbridge/backends.py` | the user sees the SSID; renaming would orphan saved slots |
| `eternalos-system`, `eternalos-clone` input devices | `sysbridge/buttons.py` | evdev names, shown in no UI |
| `eternalos` configfs gadget and FunctionFS instance | `usbbridge/gadget.py`, `sysbridge/adb.py` | not a USB descriptor (those say EternalOS) |
| `eternalos-boot` U-Boot script name, `@DEVICENAME@=eternalos` | `devices/rgds` | build-internal |
| `ETERNALOS-SELFTEST`, `ETERNALOS-WDT-TEST` serial markers | `devices/rgds/boot/eternalos-selftest*.sh`, `devices/rgds/preflight.sh` | dev-only self-test |
| `eternalos-test-jack` | `profiles/qemu-vm.json` | uinput device of the QEMU audio test |
| `~/.config/eternalos-release`, `r2:eternalos-ota` | `ota/publish.py`, `tools/release` | release-machine key dir and bucket id |
| `eternalos-3ds-sdk`, `eternalos-melonds-builder`, `eternalos-rootfs-arm64`, `eternalos-nds-run` | docker image names in build scripts | build tooling |
| `eternalos-settings.cia`, `eternalos-settings.manifest.json`, `/data/.eternalos-games-grown` | `settings-app/3ds/build.sh`, `image/` | build artefact and marker names; no user sees them (HOME shows the SMDH title) |
| git repo `eternalos-os`, `NOTES.md` | repo | repo name |
| `eternalos-*` file, unit, directory and env names (`eternalos-mode`, `ETERNALOS_*`, `/storage/eternalos`, `eternalos-source-<v>.tar.xz`, the `eternalos-rgds-<rc>` release tag), the private source repo `eternal-mu/os` | image, modes, tools, CI | renamed in the post-launch sweep with the ids above; the product name, the public repo (`eternal-mu/os`), the `ETERNALOS` drive label and the site URLs (`/os/...`) are already EternalOS |

## Renamed in this pass (user-visible)

Settings app strings and 3DS SMDH title/publisher, exheader title and product code; overlay title; `EternalOS version` row;
bug-report bundle name `eternalos-report-*.tar.gz`; installer page, file picker id, image name `eternalos.img`; installer loader USB
strings; log prefixes (`eternalos-usbd`, `eternalos-zram`, `eternalos-init`, `eternalos-state`, `eternalos-storage`, `eternalos-loader`);
partition and filesystem labels (`eternalos-data`, `ETERNALESP`, `ETERNALBOOT`, `eternalos-root`); hostname `eternalos`; `/usr/lib/os-release`
(`NAME`, `PRETTY_NAME`, `ID=eternalos`), `/etc/motd`, `/etc/issue`; Azahar and melonDS log lines `EternalOS: ...`.
