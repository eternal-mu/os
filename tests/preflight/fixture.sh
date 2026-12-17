#!/bin/bash
# Tiny fixture card image for devices/rgds/card/preflight.sh: fixture.sh <out.img> (variants by env: RELV RELB OTABC SCR=0|1|bad MODVER LOADER FIT SCR DATA_LABEL GAMES_LABEL GAMES_FS KCFG_DROP NOFB=1: no first-start client in the system image)
# Built with sfdisk/mkfs/mtools only (no root). Sparse: the 4 GiB data partition costs nothing.
set -euo pipefail; export PATH=$PATH:/usr/sbin:/sbin
REPO=$(cd "$(dirname "$0")/../.." && pwd); OUTIMG=${1:?out.img}; OTABC=${OTABC:-uboot}; MODVER=${MODVER:-7.3.5}; LOADER=${LOADER:-rkns}; FIT=${FIT:-1}; SCR=${SCR:-1}; DATA_LABEL=${DATA_LABEL:-eternalos-data}
GAMES_LABEL=${GAMES_LABEL:-ETERNALOS}; GAMES_FS=${GAMES_FS:-exfat}; KCFG_DROP=${KCFG_DROP:-}; KVER=7.3.5
T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT; cd "$T"
mib() { echo $(( $1 * 2048 )); }
# boot.scr, env, licences
mkdir -p esp/eternalos esp/licences; cp "$REPO/devices/rgds/boot/boot.cmd" cmd; [ "$SCR" = bad ] && sed -i 's/setexpr boot_try ${boot_try} - 1/setexpr boot_try ${boot_try} - 0/' cmd; [ "$SCR" = nowdt ] && sed -i 's/ eternalos.wdt=1//' cmd; [ "$SCR" != 0 ] && mkimage -A arm64 -O linux -T script -C none -n eternalos-boot -d cmd esp/boot.scr >/dev/null
printf 'boot_slot=a\nboot_try=3\nboot_ok=1\n' > esp/eternalos/env.txt; echo licences > esp/licences/README.txt
truncate -s 40M esp.img; mkfs.vfat -F 32 -n ETERNALESP esp.img >/dev/null; mcopy -i esp.img -s esp/* ::/
# kernel Image: ARM64 magic + embedded gzip config
cfg='CONFIG_BLK_DEV_INITRD=y\nCONFIG_RD_ZSTD=y\nCONFIG_DEVTMPFS=y\nCONFIG_BLK_DEV_LOOP=y\nCONFIG_SQUASHFS=y\nCONFIG_SQUASHFS_ZSTD=y\nCONFIG_OVERLAY_FS=y\nCONFIG_VFAT_FS=y\nCONFIG_EXFAT_FS=y\nCONFIG_EXT4_FS=y\nCONFIG_MMC_BLOCK=y\nCONFIG_MMC_DW_ROCKCHIP=y\nCONFIG_DRM_ROCKCHIP=y\nCONFIG_ROCKCHIP_VOP2=y\nCONFIG_DRM_MIPI_DSI=y\nCONFIG_DRM_DW_MIPI_DSI=y\nCONFIG_TOUCHSCREEN_GOODIX=y\nCONFIG_RTW88_8821CS=m\n'
printf "$cfg" | { [ -n "$KCFG_DROP" ] && grep -v "$KCFG_DROP" || cat; } | gzip -9 > cfg.gz
{ head -c 56 /dev/zero; printf 'ARMd'; head -c 4 /dev/zero; printf 'IKCFG_ST'; cat cfg.gz; printf 'IKCFG_ED'; } > Image
# dtb
cat > rg.dts <<'D'
/dts-v1/; / { compatible = "anbernic,rg-ds", "rockchip,rk3568"; #address-cells=<1>; #size-cells=<1>;
 p0 { compatible = "rocknix,generic-dsi"; }; p1 { compatible = "rocknix,generic-dsi"; };
 t0 { compatible = "goodix,gt911"; }; t1 { compatible = "goodix,gt911"; }; };
D
dtc -I dts -O dtb -o rg.dtb rg.dts 2>/dev/null
# initrd (zstd cpio with /init and busybox)
mkdir -p ird/bin; echo '#!/bin/sh' > ird/init; chmod 755 ird/init; echo bb > ird/bin/busybox; (cd ird && find . | cpio -o -H newc --quiet | zstd -q -o ../initrd.img)
printf 'DEFAULT eternalos\nLABEL eternalos\n  LINUX /Image\n  INITRD /initrd.img\n  FDT /dtb/rk3568-anbernic-rg-ds.dtb\n  APPEND eternalos.slot=${boot_slot} quiet\n' > extlinux.conf
# devpack with a fake out-of-tree module whose vermagic is $MODVER
echo 'static int x;' > m.c; gcc -c -o m.o m.c
mkdir -p dp/usr/lib/modules/$KVER/extra dp/etc/eternalos/licences dp/etc/systemd/system dp/etc/eternalos dp/usr/lib/firmware/rtw88 dp/usr/lib/firmware/rtl_bt dp/usr/lib/eternalos-gpu
printf "vermagic=$MODVER SMP preempt mod_unload aarch64\0name=mali_kbase\0" > mi.bin; objcopy --add-section .modinfo=mi.bin --set-section-flags .modinfo=alloc,readonly m.o dp/usr/lib/modules/$KVER/extra/mali_kbase.ko
python3 "$REPO/devices/rgds/card/ota-config.py" "$REPO/devices/rgds/ota.json" "$REPO/devices/rgds/card/bootctl.json" dp/etc/eternalos/ota.json; [ "$OTABC" = none ] && sed -i 's/"type": "uboot"/"type": "none"/' dp/etc/eternalos/ota.json; printf '{"version":"%s","build":%s}\n' "${RELV:-0.1.0}" "${RELB:-1}" > dp/etc/eternalos/ota-release.json
touch dp/usr/lib/modules/$KVER/modules.dep dp/etc/eternalos/storage.sh dp/etc/systemd/system/eternalos-storage.service dp/etc/eternalos/screens.json dp/usr/lib/firmware/rtw88/rtw8821c_fw.bin dp/usr/lib/firmware/rtl_bt/rtl8821cs_fw.bin dp/usr/lib/firmware/LICENCE.rtlwifi-firmware.txt dp/usr/lib/eternalos-gpu/libMaliVulkan.so.1 dp/usr/lib/eternalos-gpu/libmali.so.1 dp/usr/lib/eternalos-gpu/LES-PRE-20769.txt
# the RG DS device layer: the real shared installer (devices/rgds/layer/install.sh), then the card's Vulkan WSI layer; NOLAYER=1 leaves both out
if [ "${NOLAYER:-0}" != 1 ]; then
  "$REPO/devices/rgds/layer/install.sh" dp >/dev/null; [ "${NOHOOK:-0}" = 1 ] && rm -f dp/etc/systemd/system-sleep/eternalos-watchdog; touch dp/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so; mkdir -p dp/etc/vulkan/implicit_layer.d
  echo '{"layer":{"library_path": "/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so"}}' > dp/etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json; echo x > dp/etc/eternalos/licences/Vulkan-WSI-layer-MIT.txt
fi
echo rgds > dp/etc/eternalos/device; for f in README.txt Arm-Mali-EULA-LES-PRE-20769.txt Rockchip-DDR-blob.txt U-Boot-GPL-2.0.txt TF-A-BSD-3-Clause.rst Linux-COPYING.txt Realtek-firmware-LICENCE.rtlwifi-firmware.txt; do echo x > dp/etc/eternalos/licences/$f; done
mksquashfs dp devpack.sqfs -noappend -quiet -all-root >/dev/null
mkdir -p boot/dtb boot/extlinux boot/licences; cp Image initrd.img devpack.sqfs boot/; cp rg.dtb boot/dtb/rk3568-anbernic-rg-ds.dtb; cp extlinux.conf boot/extlinux/; echo $KVER > boot/kver; echo l > boot/licences/README.txt
truncate -s 40M boot.img; mkfs.vfat -F 32 -n ETERNALBOOT boot.img >/dev/null; mcopy -i boot.img -s boot/* ::/
# system, data, games
mkdir -p sys/opt/azahar/usr/bin sys/etc/eternalos; echo x > sys/opt/azahar/usr/bin/azahar; [ "${NOFB:-0}" = 1 ] || echo x > sys/opt/azahar/usr/bin/eternalos-firstboot; echo 00 > sys/etc/eternalos/ota-pubkeys; mksquashfs sys system.sqfs -noappend -quiet >/dev/null
truncate -s 4M data.img; mkfs.ext4 -q -F -L "$DATA_LABEL" data.img
truncate -s 16M games.img; if [ "$GAMES_FS" = exfat ]; then mkfs.exfat -L "$GAMES_LABEL" games.img >/dev/null; else mkfs.vfat -n "$GAMES_LABEL" games.img >/dev/null; fi
# disk: esp 40M, boot_a 40M, boot_b 1M, system_a 4M, system_b 1M, data 4 GiB, games 16M
S0=$(mib 16); E=$(mib 40); B=$(mib 1); SA=$(mib 4); D=$(mib 4096); G=$(mib 16)
P2=$((S0+E)); P3=$((P2+E)); P4=$((P3+B)); P5=$((P4+SA)); P6=$((P5+B)); P7=$((P6+D)); END=$((P7+G))
rm -f "$OUTIMG"; truncate -s $(( (END+2048)*512 )) "$OUTIMG"
sfdisk -q "$OUTIMG" <<S
label: gpt
first-lba: 34
start=$S0, size=$E, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="esp"
start=$P2, size=$E, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="boot_a"
start=$P3, size=$B, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="boot_b"
start=$P4, size=$SA, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="system_a"
start=$P5, size=$B, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="system_b"
start=$P6, size=$D, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="data"
start=$P7, size=$G, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="games"
S
put() { dd if="$1" of="$OUTIMG" bs=512 seek="$2" conv=notrunc,sparse status=none; }
put esp.img $S0; put boot.img $P2; put system.sqfs $P4; put data.img $P6; put games.img $P7
# loader
case $LOADER in rkns) printf 'RKNS' | dd of="$OUTIMG" bs=1 seek=$((64*512)) conv=notrunc status=none;; fcdc) printf '\x3b\x8c\xdc\xfc' | dd of="$OUTIMG" bs=1 seek=$((64*512)) conv=notrunc status=none;; none) ;; esac
[ "$FIT" = 1 ] && printf '\xd0\x0d\xfe\xed' | dd of="$OUTIMG" bs=1 seek=$((16384*512)) conv=notrunc status=none
true
