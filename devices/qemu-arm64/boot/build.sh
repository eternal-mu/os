#!/bin/bash
# Boot piece for the arm64 test device: QEMU "virt" machine with UEFI (edk2). Test stand-in for the real devices:
# UEFI + GRUB plays the part of OpenABL/U-Boot (reads the slot flag, picks boot_a/boot_b). Debian's own kernel, no device tree
# (the firmware passes one). Output: $OUT/boot-qemu-arm64.img (FAT, written to boot_a/boot_b), $OUT/esp-qemu-arm64.img (FAT, the ESP).
set -euo pipefail
HERE=${HERE:-$(cd "$(dirname "$0")/../../.." && pwd)}; . "$HERE/image/boot-lib.sh"
D=$HERE/devices/qemu-arm64/boot; P=$T/boot-qemu-arm64; [ -d "$P" ] && find "${P:?}" -mindepth 1 -delete; L=$P/layer; mkdir -p "$P/piece" "$P/esp" "$L/etc"
kernel_fetch
# /etc layer: screens map for this device + the serial console name the image's scripts expect (ttyS0 -> ttyAMA0)
python3 "$HERE/tools/screens_conf.py" "$HERE/devices/qemu.screens.toml" "$L"
mkdir -p "$L/etc/tmpfiles.d" "$L/etc/eternalos"; echo "L+ /dev/ttyS0 - - - - ttyAMA0" > "$L/etc/tmpfiles.d/eternalos-console.conf"; echo qemu-arm64 > "$L/etc/eternalos/device"
# the storage service (mounts `games` at /storage/eternalos, grows it once): the same files the RG DS card's devpack carries
cp -a "$HERE/devices/rgds/card/overlay/etc/." "$L/etc/"
make_devpack "$P/piece/devpack.sqfs" "$L"
"$HERE/image/mkinitramfs.sh" "$K" "$KVER" "$D/modules.txt" "$P/piece/initrd.img"
cp "$K/usr/lib/modules/$KVER/vmlinuz" "$P/piece/Image"; echo "$KVER" > "$P/piece/kver"
cp "$D/eternalos-boot.conf" "$P/piece/"
make_fat "$OUT/boot-qemu-arm64.img" "${BOOT_MIB:-256}" ETERNALOSBOOT "$P/piece"
# ESP: GRUB (arm64-efi, standalone) + slot flag (grubenv). The slot flag lives here, outside both slots.
mkdir -p "$P/esp/EFI/BOOT" "$P/esp/grub" "$P/esp/eternalos"
grub-mkimage -O arm64-efi -o "$P/esp/EFI/BOOT/BOOTAA64.EFI" -p /grub -c "$D/early.cfg" \
  part_gpt fat ext2 normal configfile linux search search_fs_file regexp echo test loadenv gzio boot reboot halt serial
cp "$D/grub.cfg" "$P/esp/grub/grub.cfg"; echo eternalos-esp > "$P/esp/eternalos/esp.id"
grub-editenv "$P/esp/eternalos/grubenv" create; grub-editenv "$P/esp/eternalos/grubenv" set boot_slot=a boot_try=3 boot_ok=1
make_fat "$OUT/esp-qemu-arm64.img" 64 ETERNALOSESP "$P/esp"
find "${P:?}" -mindepth 1 -delete; ls -l "$OUT"/boot-qemu-arm64.img "$OUT"/esp-qemu-arm64.img
