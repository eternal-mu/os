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
unsquashfs -ll "$W/SYSTEM" | awk '{print $NF}' | sed 's|^squashfs-root/||' | grep -E '^usr/lib/(libmali|libMali)|^usr/lib/kernel-overlays/base/lib/(modules|firmware)(/|$)' > "$W/want.txt"
unsquashfs -q -f -d "$W/sys" -e "$W/want.txt" "$W/SYSTEM" >/dev/null; find "$W/SYSTEM" -delete
OV=$W/sys/usr/lib/kernel-overlays/base/lib; KVER=$(ls "$OV/modules")
mkdir -p "$L/usr/lib/modules"; cp -a "$OV/modules/$KVER" "$L/usr/lib/modules/$KVER"; cp -a "$OV/firmware" "$L/usr/lib/firmware"
cp -a "$W"/sys/usr/lib/libmali* "$W"/sys/usr/lib/libMali* "$L/usr/lib/eternalos-gpu/"
# the extract keeps only the versioned files: make the sonames the loader asks for (libmali-hook.so.1, libmali.so.1)
for f in "$L"/usr/lib/eternalos-gpu/*.so.*.*; do b=$(basename "$f"); so=${b%.*.*}; [ -e "$L/usr/lib/eternalos-gpu/$so" ] || ln -s "$b" "$L/usr/lib/eternalos-gpu/$so"; done
find "${W:?}/sys" -mindepth 1 -delete; rmdir "$W/sys"
# 4. device layer: screens map (matches touch by I2C path), libmali ICD + library path for the kiosk session, console name
python3 "$HERE/tools/screens_conf.py" "$HERE/devices/rgds.screens.toml" "$L"
printf '{"file_format_version":"1.0.0","ICD":{"library_path":"/usr/lib/eternalos-gpu/libMaliVulkan.so.1","api_version":"1.3.276"}}\n' > "$L/etc/vulkan/icd.d/mali.json"
printf '[Service]\nEnvironment=LD_LIBRARY_PATH=/usr/lib/eternalos-gpu\nEnvironment=VK_ICD_FILENAMES=/etc/vulkan/icd.d/mali.json\n' > "$L/etc/systemd/system/kiosk.service.d/gpu.conf"
echo 'L+ /dev/ttyS0 - - - - ttyS2' > "$L/etc/tmpfiles.d/eternalos-console.conf"; echo rgds > "$L/etc/eternalos/device"
mkdir -p "$L/etc/systemd/system.conf.d"; printf '[Manager]\nRuntimeWatchdogSec=30\nRebootWatchdogSec=2min\n' > "$L/etc/systemd/system.conf.d/eternalos-watchdog.conf"   # systemd takes over the dw_wdt the initramfs armed
# USB network + ssh + boot_ok for file mode (same gadget as ROCKNIX's /usr/bin/usbgadget: NCM, 1d6b:0104, 169.254.170.2/16 + fe80::2, udhcpd for the host),
# so the bench lease and `ssh rgds-rocknix` reach our image the same way. Root login by key only; keys = ROCKNIX's /storage/.ssh/authorized_keys.
mkdir -p "$L/etc/eternalos" "$L/etc/systemd/system/multi-user.target.wants"
cp "$D/eternalos-usbnet.sh" "$L/etc/eternalos/usbnet.sh"; chmod 755 "$L/etc/eternalos/usbnet.sh"
printf '[Unit]\nDescription=eternalos USB network gadget, ssh, boot_ok mark\nAfter=local-fs.target\n[Service]\nType=simple\nExecStart=/etc/eternalos/usbnet.sh\nRestart=no\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-usbnet.service"
cp "$D/eternalos-state.sh" "$L/etc/eternalos/state.sh"; cp "$D/eternalos-selftest.sh" "$L/etc/eternalos/selftest.sh"; chmod 755 "$L/etc/eternalos/state.sh" "$L/etc/eternalos/selftest.sh"
printf '[Unit]\nDescription=eternalos: ROCKNIX Azahar state under the kiosk user (uid-mapped binds, nothing copied)\nAfter=local-fs.target\nBefore=kiosk.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/etc/eternalos/state.sh\n[Install]\nWantedBy=multi-user.target\n' > "$L/etc/systemd/system/eternalos-state.service"
ln -sf /etc/systemd/system/eternalos-state.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-state.service"
ln -sf /dev/null "$L/etc/systemd/system/eternalos-splash.service"   # the shared image build never compiles stage/splash (only host/mac/build.sh did): no binary, no assets
ln -sf /etc/systemd/system/eternalos-usbnet.service "$L/etc/systemd/system/multi-user.target.wants/eternalos-usbnet.service"
mkdir -p "$L/etc/modprobe.d"; printf "blacklist panfrost\ninstall panfrost /bin/false\n" > "$L/etc/modprobe.d/eternalos-gpu.conf"   # libmali needs mali_kbase, not panfrost (ROCKNIX swaps them with gpudriver)
mkdir -p "$L/etc/modules-load.d"; echo mali_kbase > "$L/etc/modules-load.d/eternalos-gpu.conf"   # libmali needs this kernel module (ROCKNIX loads it from its `gpudriver` script)
make_devpack "$P/piece/devpack.sqfs" "$L"
# 5. initramfs (modules not built into ROCKNIX's kernel, if any; see modules.txt) and the boot files
mkdir -p "$P/kroot/usr/lib"; cp -a "$L/usr/lib/modules" "$P/kroot/usr/lib/"
INITRD_COMP=none "$HERE/image/mkinitramfs.sh" "$P/kroot" "$KVER" "$D/modules.txt" "$P/piece/initrd.img"
mkdir -p "$P/piece/extlinux"; cp "$D/extlinux.conf" "$P/piece/extlinux/extlinux.conf"; cp "$D/eternalos-boot.conf" "$P/piece/"; echo "$KVER" > "$P/piece/kver"
BOOT_MIB=${BOOT_MIB:-256}; make_fat "$OUT/boot-rgds.img" "$BOOT_MIB" ETERNALOSBOOT "$P/piece"
# 6. partition 1: boot.scr (slot logic) + the slot env file
mkimage -A arm64 -O linux -T script -C none -n eternalos-boot -d "$D/boot.cmd" "$P/esp/boot.scr" >/dev/null
printf 'boot_slot=a\nboot_try=3\nboot_ok=1\n' > "$P/esp/eternalos/env.txt"; make_fat "$OUT/esp-rgds.img" 64 ETERNALOSESP "$P/esp"
# 7. file layout for a card that already runs ROCKNIX (devices/rgds.md "Own image next to ROCKNIX"): $OUT/rgds-card/flash/eternalos/ goes into the
#    FAT partition (label ROCKNIX, /flash), $OUT/rgds-card/storage/eternalos/ into /storage (system-arm64.img is copied there by tools/rgds-card.sh).
#    eternalos/boot.scr + eternalos/tryboot.sh: the one-shot (devices/rgds.md). Nothing here changes ROCKNIX's own files; tryboot.sh does, on the device, later.
C=$OUT/rgds-card; [ -d "$C" ] && find "${C:?}" -mindepth 1 -delete; mkdir -p "$C/flash/eternalos" "$C/storage/eternalos"
cp -a "$P/piece/Image" "$P/piece/initrd.img" "$P/piece/devpack.sqfs" "$P/piece/dtb" "$P/piece/kver" "$P/piece/eternalos-boot.conf" "$C/flash/eternalos/"
mkimage -A arm64 -O linux -T script -C none -n eternalos-rocknix -d "$D/boot-rocknix.cmd" "$C/flash/eternalos/boot.scr" >/dev/null; cp "$D/tryboot.sh" "$C/flash/eternalos/"
find "${P:?}" -mindepth 1 -delete; ls -l "$OUT"/boot-rgds.img "$OUT"/esp-rgds.img "$OUT"/uboot-rgds.bin
