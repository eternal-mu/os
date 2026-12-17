# EternalOS USB bridge (running OS)

One WebUSB protocol for install and day-to-day: the installer loader and the running OS speak `installer/PROTOCOL.md`
(version 2). Plugged into a computer, a running device shows up in Chrome/Edge as a WebUSB device; the page at the
landing URL can list, copy on and off, and delete the user's own files in named roots (`art` included). macOS has no MTP, so this is
the easy path there. No game, BIOS, firmware or key ships or is hosted by any of this: the page only moves what the user picks.

## Parts
- `usbbridge/files.py` file service (roots, path refusal, staged uploads, delete). Tests: `tests/unit/test_usbbridge_files.py` (written before the code).
- `HOMES` verb (0x1A, read-only, request `{}`): `{ready, homes:[{id, label, enabled, missing:[role...]}]}`, the same JSON as sysbridge `homes.status` (docs/sysbridge-api.md), recomputed on every request. Copy a missing file with PUT into the `system` root (`/storage/eternalos/system`, paths from `modes/modes.json` `files`, e.g. `ds/bios9.bin`), then ask again: a home whose files are complete is on with no reboot. Tested in `tests/unit/test_homes.py`.
- `CLASSIC` verb (0x23, read-only, request `{}`): `{consoles:[{system, name, dir, games, files, all_needed, present}], missing:[...]}`, sysbridge's `classic.bios` for older consoles whose games need a BIOS file on the card (`system/bios/<dir>/`); INFO has `classic: true`, else `UNSUPPORTED`. Connect uses `missing` to ask for the files when the user has such games (docs/classic-consoles.md, BIOS).
- `MUSIC` verb (0x1B, read-only, request `{"cmd":"music.status"}`): `{tracks, bytes, free_bytes, per_app:{"3ds":{visible, skipped}, "dsi":{visible, pending, skipped}}}`; INFO has `music: true`, else `UNSUPPORTED`. Copy tracks with PUT into the `music` root (`.mp3 .m4a .mp4 .3gp`, refused with a `GAME_REFUSED` reason otherwise). Design in `docs/music.md`; tested in `tests/unit/test_music.py`.
- `ART` verb (0x24, read-only, request `{offset?, limit? (1..500, default 200), all?: bool}`): `{games:[{id, system, title, missing:["icon","banner"]}], total, slots:{icon:{file, max_w, max_h}, banner:{file, w, h}}}` for Connect's art fill (Manage). `id` is the device's content-hash game id (`games/index.py`). A DS or 3DS game with an icon of its own misses nothing (its own art always wins); every other game (older consoles, homebrew without an icon) misses the slots the art root has no usable file for. By default only games that miss something, sorted by title; `all:true` lists every game. INFO has `art: true`, else `UNSUPPORTED`; `BAD_REQUEST` for a bad field; `IO` when the index can't be read. Put the art with PUT into the `art` root (`/storage/eternalos/art`, created at first boot): path exactly `<game id>/icon.png` (PNG up to 48x48) or `<game id>/banner.png` (PNG 256x128), 8-bit RGB or RGBA, not interlaced, at most 1 MiB, else `GAME_REFUSED` (`bad_name`, `too_big`, `mismatch`) and nothing is left behind; replacing a file needs `overwrite`, DELETE removes one. A copy into the root syncs the index (the tile of a game with no icon of its own is rebuilt with the art). `games/art.py` (the rules), `usbbridge/artcheck.py`; tests `tests/unit/test_art_root.py`.
- `CRASHES` verb (0x1C, read-only, request `{}`): `{records:[{code, title, kind, signature, created, count, state, auto}]}`, the newest 20 crash/error/boot records on the device (`crashes.list` of sysbridge); no logs. `state` is `sent`, `queued`, `refused` or absent (waiting).
- `LOGS` verb (0x1D, read-only, request `{max_bytes?}` up to 220000): `{files:{name:text}, release:{version, build}}`, the scrubbed log bundle (last 300 lines of sysbridge and kiosk journals, Azahar and melonDS logs; the `logs.bundle` command). **Connect asks only after the user agreed**; the bridge itself does not know. Both are `UNSUPPORTED` on an older device.
- `CRASH_SEND` verb (0x1E, the one write verb here): request `{id, include_logs}` (both required; `id` matches `KR-XXXX-XXXX`), reply `{state, code, message}` with `state` `sent` / `queued` / `refused` / `none`. It is the applet's Send for that record (`crashes.send_one` of sysbridge), so an explicit send works under any `reports.auto` choice, **never** included. Offline gives `queued`; an already-sent record returns its state without uploading; `include_logs:false` strips the `logs/` files. Errors: `BAD_REQUEST` (bad id or field), `NOT_FOUND`, `IO`. 0x1B is MUSIC (branch `eternalos-music`). `usbd` records a bridge error (IO/VERIFY) as an error report; set `ETERNALOS_NO_CRASH_EVENTS=1` to turn that off.
- `THEMES` verb (0x1F): `service.py` hands `themes.*` to `themes/api.py` (`docs/themes.md`: custom 3DS HOME themes; the package is PUT into `transfer` first). INFO has `themes: true` when the profile has a `themes` block; tested in `tests/unit/test_themes_*.py`.
- `SAVES` verb (0x19): `service.py` hands `saves.*` to `saves/api.py` (`docs/saves.md`); tested in `tests/unit/test_saves_api.py` and, through the JS client, `installer/test/saves.test.mjs`.
- `usbbridge/wire.py`, `service.py` framing and command dispatch (bytes in, bytes out; no USB inside). `rig.py` is the same service on a pipe for tests.
- `usbbridge/gadget.py` configfs composite gadget + FunctionFS descriptors; `usbd.py` the daemon (`stage/overlay/etc/systemd/system/eternalos-usbd.service`, only where `/sys/class/udc` exists).
- `installer/site/lib/protocol.mjs` `BridgeClient` (host side), `transport-webusb.mjs` (`RUNNING_IDS`, `DEVICE_FILTERS`).
- Profile: `usb_bridge` in `device.json` (`stage/overlay/etc/eternalos/device.json`; RG DS block in `devices/rgds/usb-bridge.json`): `model`, `roots` (`games`, `saves`, `states`, `screenshots`, `reports`, `transfer`, `art` -> directory, optional `readonly`; `transfer` carries save exports/imports, `docs/saves.md`), `gadget` (`ncm`, `adopt`, `max_speed`, `serial`, `landing_url`).
  Version and channel in `INFO` come from the OTA release file and state (`/etc/eternalos/ota.json`).

- **Over Wi-Fi** the same service answers a WebSocket (`usbbridge/wifi.py`, `docs/connect-wifi.md`): `Bridge(transport="wifi")` adds HELLO caps bit 2 and refuses install verbs with `USB_ONLY`.

Uploads stay under a reserved staging name until verification succeeds. Connect keeps progress when the host reconnects
to the same running bridge. A restarted bridge begins at zero and leaves staging files whose ownership it can no longer
verify in place. Existing user files ending in `.part` stay available through Connect.

## Descriptors, with sources
- **Composite, NCM first.** `gadget.py` creates `ncm.usb0` (the SSH link) before `ffs.eternalos` in the one configuration, so NCM keeps interfaces 0/1 and
  the vendor interface is 2. On the RG DS, ROCKNIX already builds the network gadget: set `gadget.adopt` to its name and the daemon unbinds the UDC,
  adds the function to its first configuration, and rebinds (teardown restores). Proven in the VM with a created gadget and, in a unit test, with an adopted one against a fake configfs.
- **WebUSB landing page** `https://eternal.mu/os/connect/` (`gadget.LANDING_URL`, profile `gadget.landing_url`). configfs `webusb/{use,bVendorCode,landingPage}`; the kernel adds
  the WebUSB platform capability (UUID 3408b638-09a9-47a0-8bfd-a0768815b665) to the BOS and answers the URL request
  (`drivers/usb/gadget/composite.c`: `bos_desc()` and the `WEBUSB_GET_URL` branch; configfs.c `webusb_group`). The VM test reads both back.
- **Windows, no driver install: MS OS 1.0, not 2.0.** `composite.c` `bos_desc()` builds only the USB 2.0 extension, SuperSpeed, SuperSpeedPlus and WebUSB capabilities;
  `include/uapi/linux/usb/functionfs.h` has flags for FS/HS/SS/MS_OS descriptors only (OS 1.0 compat ID and extended properties) and no BOS hook. So an
  MS OS 2.0 descriptor set (platform capability + vendor request, wIndex 7) cannot be served from configfs/FunctionFS without a kernel patch. What is served:
  string `0xEE` = `MSFT100` with vendor code `0xCD`, and the extended compat ID `WINUSB` for the vendor interface only (the NCM section is empty). Microsoft's docs
  say Windows queries `0xEE` before any driver loads and uses a `WINUSB` compat ID to bind the inbox WinUSB
  (learn.microsoft.com, "WinUSB device" / "Microsoft-defined USB descriptors"). **Not run on a Windows machine:** the VM proves the bytes on the wire, not Windows' binding.
  Windows keys its "device answered 0xEE" cache by VID/PID/bcdDevice (`HKLM\SYSTEM\CurrentControlSet\Control\UsbFlags`): a fresh PID (`0x0002`) keeps the loader's entry out of the way,
  and any descriptor change during development needs a new `bcdDevice` or that key deleted.
- **bcdUSB cutoff: 0x0201.** The MS OS 2.0 spec: "The BOS descriptor is a standard descriptor defined by the standard USB specification for USB versions 2.1 and
  greater" (MS_OS_2_0_desc.docx, "Use Standard BOS Descriptor"), so a device must report >= 0x0201 for hosts (Windows, Chrome) to read a BOS at all, which
  WebUSB needs. The kernel decides the value served, not configfs: for a non-SuperSpeed UDC, `composite.c` answers GET_DESCRIPTOR(DEVICE) with 0x0201 when WebUSB is on (0x0200
  otherwise), 0x0210 at lower speed on an SS-capable UDC, 0x0320 at SuperSpeed; the configfs `bcdUSB` value is not what is sent. The VM test reads 0x0201 off the wire (dummy_hcd).
  The "0x0210" in older notes is the SS-UDC-at-high-speed value; both are >= the cutoff.
- VID:PID `1209:0002` (running OS) and `1209:0001` (loader) are pid.codes test values; both must be replaced before release. Product and manufacturer strings: `EternalOS`.

## What the VM test proves (`GUEST_TEST=bridge-guest.mjs bash installer/test/run-vm.sh`)
A QEMU/KVM guest with a Debian kernel and a virtual USB device controller (`dummy_hcd`); the real `usbd.py` brings up the NCM + FunctionFS gadget, the host side of
dummy_hcd enumerates it, and the site's `BridgeClient` over `WebUsbTransport` (the `usb` npm package's WebUSB API, same transport code the page uses) drives it. 22 checks:
descriptors (bcdUSB, product, interface order, WebUSB URL, MSFT100 + compat ID on the vendor interface only, no OS 2.0 capability, `usb0` exists), `INFO`, a 3 MB put
(byte-exact, no staging file left, second put refused `EXISTS`), a save copied off, delete refused for `..`, absolute, nested-`..` and symlink-escape paths with the outside file intact,
delete inside the root, a client killed mid-put and a second one resuming from the staging file, gadget removed on stop. Not run in a real browser (no Chrome with a USB
controller in the VM); the same transport code runs from Node's `usb` package, which is the WebUSB API surface Chrome exposes.

## Not covered (needs the device or a Windows PC)
The DWC3 gadget on the RG DS, adopting ROCKNIX's real gadget name, Windows' actual WinUSB binding, Chrome showing the landing-page notification, sleep/wake with the cable in,
the RG DS paths for `states` and `reports` (assumed, see `devices/rgds/usb-bridge.json`).
