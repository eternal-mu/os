#!/bin/bash
# Boot piece for the Anbernic RG DS (RK3568, U-Boot + extlinux). NOT FLASHED: tester holding the device is another one; built here, untested on hardware.
# Kernel, modules, firmware, device tree, U-Boot and libmali all come from ROCKNIX's RK3566 "Specific" image (RG DS is in it): libmali
# (the only working Vulkan on the RG DS, docs/gpu.md) needs ROCKNIX's out-of-tree mali_kbase.ko, which is built for ROCKNIX's own kernel
# (7.3.5), so the kernel comes from there too, not from Debian (Debian's 7.3.4 has the DTB but not that module).
# Outputs in $OUT: boot-rgds.img (FAT, boot_a/boot_b), esp-rgds.img (FAT, partition 1: boot.scr + slot env), uboot-rgds.bin (raw, SD LBA 64..32767).
# Licences: kernel GPL-2.0; U-Boot GPL-2.0+; idbloader holds Rockchip's proprietary rkbin DDR init (redistributable by Rockchip's terms, not reviewed here);
# libmali is Arm proprietary (EULA LES-PRE-20769): this recipe fetches it at build time and it must not go into a public download.
set -euo pipefail
HERE=${HERE:-$(cd "$(dirname "$0")/../../.." && pwd)}; . "$HERE/image/boot-lib.sh"
D=$HERE/devices/rgds/boot; W=$T/rk; P=$T/boot-rgds; L=$P/layer
REL=${ROCKNIX_REL:-20261202}; IMG=${ROCKNIX_IMG:-ROCKNIX-RK3566.aarch64-20261201-Specific.img.gz}
URL=https://github.com/ROCKNIX/distribution/releases/download/$REL/$IMG
[ -d "$P" ] && find "${P:?}" -mindepth 1 -delete; mkdir -p "$W" "$P/piece" "$P/esp/eternalos" "$L/etc/vulkan/icd.d" "$L/etc/systemd/system/kiosk.service.d" "$L/etc/tmpfiles.d" "$L/etc/eternalos" "$L/usr/lib/eternalos-gpu"
# 1. the ROCKNIX image (about 1.4 GB download, 2.2 GB unpacked, kept in $W; sha256 from the release)
if [ ! -f "$W/rocknix.img" ]; then
  curl -fsSL "$URL.sha256" > "$W/img.sha256" || true
  curl -fsSL "$URL" | tee >(sha256sum | cut -d' ' -f1 > "$W/got.sha256") | zcat > "$W/rocknix.img"; sleep 1
  grep -q "$(cut -d' ' -f1 "$W/got.sha256")" "$W/img.sha256" && echo "ROCKNIX image sha256 ok" || echo "WARNING: could not match the .sha256 of the compressed image (check $W/img.sha256 vs $W/got.sha256)"
fi
P1=$(fdisk -l "$W/rocknix.img" | awk '/rocknix.img1/{print $2}'); O=$((P1*512))
# 2. U-Boot: everything between the GPT and the first partition: idbloader at LBA 64, u-boot.itb at LBA 16384
dd if="$W/rocknix.img" of="$OUT/uboot-rgds.bin" bs=512 skip=64 count=$((P1-64)) status=none
# 3. kernel, device tree, and the squashfs that holds modules, firmware, libmali
mcopy -i "$W/rocknix.img@@$O" -n ::KERNEL "$P/piece/Image"; mcopy -i "$W/rocknix.img@@$O" -n ::SYSTEM "$W/SYSTEM"
mkdir -p "$P/piece/dtb"; mcopy -i "$W/rocknix.img@@$O" -n ::device_trees/rk3568-anbernic-rg-ds.dtb "$P/piece/dtb/rk3568-anbernic-rg-ds.dtb"
find "$W/rocknix.img" -delete
unsquashfs -ll "$W/SYSTEM" | awk '{print $NF}' | sed 's|^squashfs-root/||' | grep -E '^usr/lib/(libmali|libMali|libVkLayer_window_system_integration)|^usr/share/vulkan/implicit_layer.d/VkLayer_window_system_integration.json|^usr/lib/kernel-overlays/base/lib/(modules|firmware)(/|$)' > "$W/want.txt"
unsquashfs -q -f -d "$W/sys" -e "$W/want.txt" "$W/SYSTEM" >/dev/null; find "$W/SYSTEM" -delete
OV=$W/sys/usr/lib/kernel-overlays/base/lib; KVER=$(ls "$OV/modules")
mkdir -p "$L/usr/lib/modules"; cp -a "$OV/modules/$KVER" "$L/usr/lib/modules/$KVER"; cp -a "$OV/firmware" "$L/usr/lib/firmware"
cp -a "$W"/sys/usr/lib/libmali* "$W"/sys/usr/lib/libMali* "$W"/sys/usr/lib/libVkLayer_window_system_integration.so "$L/usr/lib/eternalos-gpu/"
# Arm's window-system-integration layer gives the Mali Vulkan driver VK_KHR_wayland_surface (libmali itself has no Wayland WSI); ROCKNIX ships it as an implicit layer
mkdir -p "$L/etc/vulkan/implicit_layer.d"; cp "$W/sys/usr/share/vulkan/implicit_layer.d/VkLayer_window_system_integration.json" "$L/etc/vulkan/implicit_layer.d/"
# the extract keeps only the versioned files: make the sonames the loader asks for (libmali-hook.so.1, libmali.so.1)
for f in "$L"/usr/lib/eternalos-gpu/*.so.*.*; do b=$(basename "$f"); so=${b%.*.*}; [ -e "$L/usr/lib/eternalos-gpu/$so" ] || ln -s "$b" "$L/usr/lib/eternalos-gpu/$so"; done
find "${W:?}/sys" -mindepth 1 -delete; rmdir "$W/sys"
# 4. device layer: the SAME one the release card installs (devices/rgds/layer/install.sh; its header lists every piece)
# plus --bench: USB gadget + ssh, rescue listener, ROCKNIX Azahar state copy, selftests, bench mute / host key / failsafe / report, watchdog drop-in, core hook. Never in the release card.
HERE=$HERE "$HERE/devices/rgds/layer/install.sh" "$L" --bench
# Updates page: the check works against the test host (devices/rgds/ota.json, no slots yet); without this file every ota.* answered ota_unavailable (device check 2)
cp "$HERE/devices/rgds/ota.json" "$L/etc/eternalos/ota.json"; cp "$HERE/devices/rgds/ota-release.json" "$L/etc/eternalos/ota-release.json"
make_devpack "$P/piece/devpack.sqfs" "$L"
# 5. initramfs (modules not built into ROCKNIX's kernel, if any; see modules.txt) and the boot files
mkdir -p "$P/kroot/usr/lib"; cp -a "$L/usr/lib/modules" "$P/kroot/usr/lib/"
INITRD_COMP=none "$HERE/image/mkinitramfs.sh" "$P/kroot" "$KVER" "$D/modules.txt" "$P/piece/initrd.img"
mkdir -p "$P/piece/extlinux"; cp "$D/extlinux.conf" "$P/piece/extlinux/extlinux.conf"; cp "$D/eternalos-boot.conf" "$P/piece/"; echo "$KVER" > "$P/piece/kver"
BOOT_MIB=${BOOT_MIB:-256}; make_fat "$OUT/boot-rgds.img" "$BOOT_MIB" ETERNALBOOT "$P/piece"
# 6. partition 1: boot.scr (slot logic) + the slot env file
mkimage -A arm64 -O linux -T script -C none -n eternalos-boot -d "$D/boot.cmd" "$P/esp/boot.scr" >/dev/null
printf 'boot_slot=a\nboot_try=3\nboot_ok=1\n' > "$P/esp/eternalos/env.txt"; make_fat "$OUT/esp-rgds.img" 64 ETERNALESP "$P/esp"
# 7. file layout for a card that already runs ROCKNIX (devices/rgds.md "Own image next to ROCKNIX"): $OUT/rgds-card/flash/eternalos/ goes into the
#    FAT partition (label ROCKNIX, /flash), $OUT/rgds-card/storage/eternalos/ into /storage (system-arm64.img is copied there by tools/rgds-card.sh).
#    eternalos/boot.scr + eternalos/tryboot.sh: the one-shot (devices/rgds.md). Nothing here changes ROCKNIX's own files; tryboot.sh does, on the device, later.
C=$OUT/rgds-card; [ -d "$C" ] && find "${C:?}" -mindepth 1 -delete; mkdir -p "$C/flash/eternalos" "$C/storage/eternalos"
cp -a "$P/piece/Image" "$P/piece/initrd.img" "$P/piece/devpack.sqfs" "$P/piece/dtb" "$P/piece/kver" "$P/piece/eternalos-boot.conf" "$C/flash/eternalos/"
mkimage -A arm64 -O linux -T script -C none -n eternalos-rocknix -d "$D/boot-rocknix.cmd" "$C/flash/eternalos/boot.scr" >/dev/null; cp "$D/tryboot.sh" "$C/flash/eternalos/"
find "${P:?}" -mindepth 1 -delete; ls -l "$OUT"/boot-rgds.img "$OUT"/esp-rgds.img "$OUT"/uboot-rgds.bin
