# RG DS standalone card image build

Builds `rgds-card-<version>.img.xz` from public source with Docker only (colima on the Mac, docker/podman on Linux). Spec: `docs/rgds-card-boot.md`
(sections 1, 2, 4) and `docs/image.md` (7 partitions). No ROCKNIX image is ever downloaded or unpacked; only ROCKNIX's text files (patches, DTS,
kernel `.config`, panel driver) are fetched one by one from a pinned commit (`rocknix-files.txt`, sha256 each). Nothing here is Nintendo.

```
devices/rgds/card/build.sh                # all steps; --no-nonfree leaves out the Rockchip DDR blob and libmali
devices/rgds/card/build.sh kernel gpu wsi  # some steps
SYSTEM_IMG=/path/system-arm64.img devices/rgds/card/build.sh sources assemble preflight
devices/rgds/card/build.sh clean          # remove the build volume and out/rgds-card/{build,cache,ksrc}
tests/preflight/pincheck.sh               # pin check tests (host only)
tests/preflight/run.sh                    # preflight tests on a fixture image (runs in the builder image)
```

| Step | Script | What | Output (`out/rgds-card/` or the `eternalos-rgds-card-build` volume) |
|---|---|---|---|
| 1 | `Dockerfile` | Debian 13 builder, pinned by digest | image `eternalos-rgds-card` |
| 2 | `fetch.sh` + `pincheck.sh` | every URL of `pins.txt` (retries, `mirrors.txt` fallbacks) + the files of `rocknix-files.txt`, sha256 checked, mismatch = failure | `cache/` |
| 3 | `uboot.sh` | TF-A v2.15.0 bl31, U-Boot v2026.01 (`quartz64-a-rk3566_defconfig` + 2 patches), Rockchip DDR blob into `idbloader.img` | `idbloader.img`, `u-boot.itb`, `uboot-rgds.bin` (SD LBA 64..32767) |
| 4 | `kernel.sh` | kernel.org 7.3.5 + 50 ROCKNIX patches (dry run first), RG DS DTS, panel driver, pinned `.config` (no-drift check), `mali_kbase` | `Image`, `dtb/`, modules, `kernel.config.card`, `kver` |
| 5 | `gpu.sh` | libmali g29p1 from the pinned mirror (meson, ROCKNIX's two patches) + Arm EULA | `usr/lib/eternalos-gpu/`, EULA |
| 5b | `wsi.sh` | Vulkan window-system-integration layer from the pinned upstream ARM `vulkan-wsi-layer` (MIT) + pinned Khronos Vulkan-Headers; never a ROCKNIX binary | `libVkLayer_window_system_integration.so`, implicit-layer json, MIT text |
| 6 | `firmware.sh` | Realtek Wi-Fi/BT firmware, unmodified, licence + WHENCE | `usr/lib/firmware/` |
| 7-8 | `assemble.sh` + `layer.sh` | device layer (`layer.sh`: the shared `devices/rgds/layer/install.sh`, the same one the bench build installs, + modules, firmware, libmali, WSI layer, update config), boot piece (`image/boot-lib.sh`, `mkinitramfs.sh`), 7-partition GPT, loader at LBA 64/16384, xz | `rgds-card-<v>.img(.xz)`, `.sha256` |
| 9 | `sources.sh` | `SOURCES.txt` + `eternalos-rgds-card-<v>-source.tar.zst`; fails if a binary has no entry | |
| 10 | `preflight.sh` | host checks on the `.img`, one line per check, stops at the first failure | |

Licences: the image carries a `licences/` folder in three places (esp, boot_a, `/etc/eternalos/licences`), the Arm EULA next to libmali, the Realtek
licence next to the firmware, and the Rockchip DDR notice. `--no-nonfree` (`NONFREE=0`) is a build option only: the public download ships both.

The system image (`system-arm64.img`, Debian userland + Azahar) is an input (`SYSTEM_IMG`, default `out/rgds-card/input/system-arm64.img`); it is built by
`image/build-system.sh` in the build VM, not here. It must contain `fdisk` and `exfatprogs` (added to `image/packages.txt`) for the first-boot grow of `games`.

Known open items (nothing here ran on the device): which U-Boot runs from the card is answered by `devices/rgds.md` (ROCKNIX's own on-card 2026.01
starts the RG DS, so ours should); `env import -t` / `env export -t` / `fatwrite` / `booti` of `boot.scr` in the card U-Boot (A/B update list: `devices/rgds.md`); exFAT grow path of `/etc/eternalos/storage.sh` is untested on hardware.
