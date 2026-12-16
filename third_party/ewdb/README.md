# ewdb (ewdbd)

`ewdbd` is a drop-in `adbd` replacement for Linux handhelds, used by EternalOS for **Settings > Developer > USB debugging (adb)** (`docs/dev.md`).

- Upstream: https://github.com/BrandonKowalski/ewdb, Apache-2.0 (`LICENSE`, `NOTICE` copied here unchanged).
- Pinned commit: `d093294b176ad017a7ba5c80c083cffb27cb39b9` (`PIN`, "Merge pull request #1 from ryanmsartor/main").
- Built static (`CGO_ENABLED=0`) for arm64 (devices) and amd64 (the VM) by `build.sh`; `install.sh` puts it in a rootfs.
- Not forked: no changes upstream. One local patch is applied at build time:

| Patch | What | Why |
|---|---|---|
| `patches/0001-ffs-ms-os-winusb.patch` | Adds an MS OS 1.0 compat ID (`WINUSB`) and `DeviceInterfaceGUID` (adb's GUID) to the FunctionFS descriptors, only when the environment has `EWDB_MSOS=1` (+1 file, 3 lines in `ffs_linux.go`, with a unit test; the existing byte-exact tests are untouched) | Windows binds WinUSB to the adb interface without the Google USB driver. `eternalos-adb.service` sets the variable |

The patch is ours; the licence of the patched files stays Apache-2.0. Updating the pin: change `PIN`, rebuild, re-run `go test ./internal/usb` with the patch applied.
