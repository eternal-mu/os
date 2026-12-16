# ds-os web installer (prototype)

A static site plus a RAM-only loader. Design and research: `docs/installer.md`. Wire protocol: `PROTOCOL.md`.

```
site/      the page (no build step): index.html, app.js, lib/ (protocol, file checks, WebUSB transport), vendor/ (fastboot.js)
loader/    eternalos-loader.c (device side), image/ (recipe for the RG DS boot image: kernel fragment, packer, build.sh)
test/      unit tests (host) and the no-device VM test
serve.mjs  static server with Range support
```

## Serve the site
`node installer/serve.mjs 8080` then open `http://localhost:8080` in Chrome or Edge (localhost is a secure context;
a real host must be https). The OS and loader images are listed in `site/images/manifest.json`; the RG DS entry is
`"available": false` until the release pipeline publishes them. Linux needs a udev rule for the device to be openable
by the browser (`SUBSYSTEM=="usb", ATTR{idVendor}=="18d1|1209", MODE="0666"`).

## Build the loader
- Host test build (x86_64, static): `gcc -O2 -static -o build/eternalos-loader-x86_64 installer/loader/eternalos-loader.c -lpthread`
- RG DS boot image: `bash installer/loader/image/build.sh` (needs clang+lld, the Android NDK, curl, xz,
  bison, flex, bc; downloads the mainline 7.0 kernel into `$WORK`, default `/mnt/build/eternalos-installer-test`). Output
  `installer/build/rgds-loader.img` (+ `.config`): built 2026-12-15, **2,570,240 bytes** (kernel 2.50 MB gz, dtb 70 KB, loader 263 KB static arm64; under the 4 MB proven size).
  Built, not booted: nothing here has run on an RG DS. Kernel options: `loader/image/kernel.fragment`. It fails over 8 MiB, the
  budget under the RG DS download stall (`devices/rgds.md`).

## Tests
- `cd installer/test && npm ci && node --test unit.test.mjs bridge.test.mjs`: protocol framing, CRC, file checks (7 tests, no USB) and the v2 file-service client against the real device-side service over a pipe (`usbbridge/rig.py`: chunking, resume, overwrite refusal, path refusal, delete; 10 tests). Device side: `python3 -m unittest tests.unit.test_usbbridge_wire tests.unit.test_usbbridge_files tests.unit.test_usbbridge_gadget` from the repo root (50 tests).
- `GUEST_TEST=bridge-guest.mjs bash installer/test/run-vm.sh`: the same VM, but running the running-OS daemon (`usbbridge/usbd.py`, NCM + vendor function) and driving it with `BridgeClient`: `docs/usb-bridge.md`. Needs `usb_f_ncm` in the kernel cache (`prep-kernel.sh` fetches it; use a fresh `WORK` if yours predates it).
- `bash installer/test/run-vm.sh`: the no-device test. Boots a throwaway QEMU/KVM guest with a Debian kernel that has a
  virtual USB device controller (`dummy_hcd`), runs the real loader on it and drives it with the page's own modules
  through the `usb` npm package's WebUSB API (`test/guest-test.mjs`, `test/client.mjs`). First run fetches the Debian
  kernel through Docker (`test/prep-kernel.sh`, cached in `$WORK`). No kernel module is loaded on the host; the guest
  mounts the host filesystem read-only over 9p to reuse Node. It checks: WinUSB descriptors, a byte-exact install
  (image at an offset + file tree), a corrupted chunk retried, five kinds of bad input refused before any write, an
  interrupted transfer resumed, a wrong end-of-entry checksum caught by readback, an image too big for the target
  refused. Fixtures are made up (`test/fixtures.mjs`); no real console file is read.

## Not covered (needs the device)
`fastboot boot` on the locked RG DS U-Boot, the DWC3 gadget on real silicon, a real SD card, the data-partition mount
path (`--mount`, only the `--files-root` path is tested), Windows driver binding, and the page in a real browser
against a real device.
