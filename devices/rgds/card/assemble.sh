#!/bin/bash
# Step 8: assemble the card image (docs/image.md layout, 7 GPT partitions) from the outputs of uboot.sh kernel.sh gpu.sh firmware.sh and the shared system image.
#   assemble.sh [--no-nonfree]     NONFREE=0 does the same: leaves out the Rockchip DDR blob (so no loader) and libmali, prints what is missing
# Inputs: $BUILD/{uboot-out,kernel-out,gpu-out,fw-out}, SYSTEM_IMG (default $OUT/input/system-arm64.img: the squashfs of image/build-system.sh, not built here).
# Output: $OUT/rgds-card-<version>.img (kept for preflight.sh), .img.xz, .img.xz.sha256.
. "$(dirname "$0")/lib.sh"
[ "${1:-}" = --no-nonfree ] && NONFREE=0
SYSTEM_IMG=${SYSTEM_IMG:-$OUT/input/system-arm64.img}; [ -f "$SYSTEM_IMG" ] || die "no system image at $SYSTEM_IMG (SYSTEM_IMG=...; built by image/build-system.sh)"
TAG=$VERSION; [ "$NONFREE" = 1 ] || TAG=$VERSION-no-nonfree
IMG=$OUT/rgds-card-$TAG.img; A=$BUILD/asm; clean_dir "$A"
U=$BUILD/uboot-out; K=$BUILD/kernel-out; G=$BUILD/gpu-out; F=$BUILD/fw-out
[ -f "$K/Image" ] || die "no kernel (run kernel.sh)"; [ -d "$F" ] || die "no firmware (run firmware.sh)"
if [ "$NONFREE" = 1 ]; then [ -f "$U/uboot-rgds.bin" ] || die "no loader (run uboot.sh)"; [ -d "$G/usr/lib/eternalos-gpu" ] || die "no libmali (run gpu.sh)"
else log "NO-NONFREE: the image will lack (1) the Rockchip DDR blob, so uboot-rgds.bin / idbloader.img (the card does not boot without a loader), (2) libmali: usr/lib/eternalos-gpu/* and the Arm EULA. Supply them or build with NONFREE=1."; fi
KVER=$(cat "$K/kver"); BOOT_D=$REPO/devices/rgds/boot
# ---- sizes (MiB): docs/image.md. gap+loader 16, esp 64, boot 256 x2, system = image+64 rounded to 16, data 2048 fixed, games 128 shipped (first boot grows it)
mib() { echo $(( ($(stat -c %s "$1") + 1048575) / 1048576 )); }
ESP_M=64; BOOT_M=256; SYS_M=$(( ($(mib "$SYSTEM_IMG") + 64 + 15) / 16 * 16 )); DATA_M=2048; GAMES_M=${GAMES_M:-128}
# ---- licences: one tree, three places (esp/licences for a card reader, boot_a/licences, devpack /etc/eternalos/licences) + notices beside the blobs
LIC=$A/licences; mkdir -p "$LIC"
cp "$K"/licences/* "$LIC/"; cp "$F/usr/share/licenses/linux-firmware-realtek/LICENCE.rtlwifi-firmware.txt" "$LIC/Realtek-firmware-LICENCE.rtlwifi-firmware.txt"; cp "$F/usr/share/licenses/linux-firmware-realtek/WHENCE" "$LIC/linux-firmware-WHENCE.txt"
if [ "$NONFREE" = 1 ]; then cp "$U"/licences/* "$LIC/"; cp "$G/usr/share/licenses/libmali/LES-PRE-20769.txt" "$LIC/Arm-Mali-EULA-LES-PRE-20769.txt"; fi
cat > "$LIC/README.txt" <<N
EternalOS RG DS card $TAG: licences and notices of the components in this image.
Source for every GPL/LGPL component: the SOURCES.txt published next to this image (kernel, U-Boot, TF-A, patches, config, mali_kbase, Azahar, melonDS).
$(ls "$LIC" | grep -v README | sed 's/^/  /')
Non-free components: $( [ "$NONFREE" = 1 ] && echo "Rockchip DRAM-init blob rk3568_ddr_1560MHz_v1.26.bin (inside idbloader.img, notice: Rockchip-DDR-blob.txt) and Arm Mali userspace driver libmali g29p1 (Arm End User Licence Agreement LES-PRE-20769, text: Arm-Mali-EULA-LES-PRE-20769.txt; used only on Mali-based devices)." || echo "none (built with --no-nonfree: no Rockchip DDR blob, no libmali).")
Realtek Wi-Fi/Bluetooth firmware is redistributed unmodified under the Realtek licence (Realtek-firmware-LICENCE.rtlwifi-firmware.txt).
N
# ---- device layer (devpack): modules + firmware + libmali + etc
L=$A/layer; mkdir -p "$L/etc/vulkan/icd.d" "$L/etc/systemd/system/kiosk.service.d" "$L/etc/tmpfiles.d" "$L/etc/eternalos/licences" "$L/etc/modules-load.d" "$L/usr/lib/modules"
cp -a "$K/modroot/lib/modules/$KVER" "$L/usr/lib/modules/$KVER"; rm -f "$L/usr/lib/modules/$KVER/build" "$L/usr/lib/modules/$KVER/source"
cp -a "$F/usr/lib/firmware" "$L/usr/lib/firmware"; cp "$F/usr/share/licenses/linux-firmware-realtek/LICENCE.rtlwifi-firmware.txt" "$F/usr/share/licenses/linux-firmware-realtek/WHENCE" "$L/usr/lib/firmware/"
cp -a "$REPO/devices/rgds/card/overlay/etc/." "$L/etc/"; cp "$LIC"/* "$L/etc/eternalos/licences/"
if [ "$NONFREE" = 1 ]; then
  cp -a "$G/usr/lib/eternalos-gpu" "$L/usr/lib/eternalos-gpu"; cp "$G/usr/share/licenses/libmali/LES-PRE-20769.txt" "$L/usr/lib/eternalos-gpu/LES-PRE-20769.txt"
  printf '{"file_format_version":"1.0.0","ICD":{"library_path":"/usr/lib/eternalos-gpu/libMaliVulkan.so.1","api_version":"1.3.276"}}\n' > "$L/etc/vulkan/icd.d/mali.json"
  printf '[Service]\nEnvironment=LD_LIBRARY_PATH=/usr/lib/eternalos-gpu\nEnvironment=VK_ICD_FILENAMES=/etc/vulkan/icd.d/mali.json\n' > "$L/etc/systemd/system/kiosk.service.d/gpu.conf"
fi
# Updates: the shared RG DS ota.json (channels, keys, release file) with the card's A/B block (uboot: system_a/b, boot_a/b, eternalos/env.txt on the esp)
mkdir -p "$L/etc/eternalos"; python3 "$REPO/devices/rgds/card/ota-config.py" "$REPO/devices/rgds/ota.json" "$REPO/devices/rgds/card/bootctl.json" "$L/etc/eternalos/ota.json"; cp "$REPO/devices/rgds/ota-release.json" "$L/etc/eternalos/ota-release.json"
echo mali_kbase > "$L/etc/modules-load.d/eternalos-gpu.conf"; echo 'L+ /dev/ttyS0 - - - - ttyS2' > "$L/etc/tmpfiles.d/eternalos-console.conf"; echo rgds > "$L/etc/eternalos/device"
python3 "$REPO/tools/screens_conf.py" "$REPO/devices/rgds.screens.toml" "$L"
# ---- boot piece (boot_a): shared helpers from image/ (make_devpack, make_fat, mkinitramfs)
FINAL_OUT=$OUT; export HERE=$REPO OUT=$A/out T=$A/tmp; mkdir -p "$OUT" "$T"; . "$REPO/image/boot-lib.sh"; OUT=$FINAL_OUT   # boot-lib.sh wants its own OUT/T
P=$A/piece; mkdir -p "$P/dtb" "$P/extlinux" "$P/licences"
make_devpack "$P/devpack.sqfs" "$L"
mkdir -p "$A/kroot/usr/lib"; cp -a "$K/modroot/lib/modules" "$A/kroot/usr/lib/"
"$REPO/image/mkinitramfs.sh" "$A/kroot" "$KVER" "$BOOT_D/modules.txt" "$P/initrd.img" | sed 's/^/[assemble.sh] /'
cp "$K/Image" "$P/Image"; cp "$K/dtb/rk3568-anbernic-rg-ds.dtb" "$P/dtb/"; cp "$BOOT_D/extlinux.conf" "$P/extlinux/"; cp "$LIC"/* "$P/licences/"; echo "$KVER" > "$P/kver"
printf 'device=rgds\nformat=fat\nbootloader=u-boot 2026.01 built from source (quartz64-a-rk3566 + ROCKNIX boot-order patches), idbloader at LBA 64, u-boot.itb at LBA 16384\nkernel=%s built from kernel.org + ROCKNIX RK3566 patch set\n' "$KVER" > "$P/eternalos-boot.conf"
make_fat "$A/boot.img" "$BOOT_M" ETERNALBOOT "$P"
# ---- esp (partition 1): boot.scr + slot env + licences (readable in a card reader)
E=$A/esp; mkdir -p "$E/eternalos"; mkimage -A arm64 -O linux -T script -C none -n eternalos-boot -d "$BOOT_D/boot.cmd" "$E/boot.scr" >/dev/null
printf 'boot_slot=a\nboot_try=3\nboot_ok=1\n' > "$E/eternalos/env.txt"; cp -a "$LIC" "$E/licences"; make_fat "$A/esp.img" "$ESP_M" ETERNALESP "$E"
# ---- data (2 GiB ext4 eternalos-data, fixed) and games (exFAT ETERNALOS, empty: the first boot grows it and creates the folders; exFAT cannot be filled without root)
truncate -s ${DATA_M}M "$A/data.img"; mkfs.ext4 -q -F -L eternalos-data -E lazy_itable_init=1,lazy_journal_init=1 "$A/data.img"
truncate -s ${GAMES_M}M "$A/games.img"; mkfs.exfat -L ETERNALOS "$A/games.img" >/dev/null
# ---- the disk
S0=32768; ES=$((ESP_M*2048)); BS=$((BOOT_M*2048)); SS=$((SYS_M*2048)); DS=$((DATA_M*2048)); GS=$((GAMES_M*2048))
P1=$S0; P2=$((P1+ES)); P3=$((P2+BS)); P4=$((P3+BS)); P5=$((P4+SS)); P6=$((P5+SS)); P7=$((P6+DS)); END=$((P7+GS)); TOTAL=$((END+2048))   # 1 MiB spare for the backup GPT
rm -f "$IMG"; truncate -s $((TOTAL*512)) "$IMG"
sfdisk -q "$IMG" <<S
label: gpt
first-lba: 34
start=$P1, size=$ES, type=C12A7328-F81F-11D2-BA4B-00A0C93EC93B, name="esp", attrs="LegacyBIOSBootable"
start=$P2, size=$BS, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="boot_a"
start=$P3, size=$BS, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="boot_b"
start=$P4, size=$SS, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="system_a"
start=$P5, size=$SS, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="system_b"
start=$P6, size=$DS, type=0FC63DAF-8483-4772-8E79-3D69D8477DE4, name="data"
start=$P7, size=$GS, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="games"
S
put() { dd if="$1" of="$IMG" bs=512 seek="$2" conv=notrunc,sparse status=none; }
[ "$NONFREE" = 1 ] && put "$U/uboot-rgds.bin" 64      # LBA 64..32767: idbloader at 64, u-boot.itb at 16384 (after sfdisk: never re-run sgdisk -Z / sfdisk on the loader area)
put "$A/esp.img" $P1; put "$A/boot.img" $P2; put "$SYSTEM_IMG" $P4; put "$A/data.img" $P6; put "$A/games.img" $P7   # boot_b and system_b stay empty: the OTA copies/streams into them
log "partitions (sectors): esp $P1 boot_a $P2 boot_b $P3 system_a $P4 system_b $P5 data $P6 games $P7; image $((TOTAL/2048)) MiB"
find "${A:?}" -mindepth 1 -delete
log "xz -9 with ${XZ_THREADS:-3} threads (about 700 MB RAM each; a bigger count was OOM-killed in the 12 GB colima VM)"
rm -f "$IMG.xz"; xz -T"${XZ_THREADS:-3}" -9 -k -f "$IMG"; (cd "$OUT" && sha256sum "rgds-card-$TAG.img.xz" > "rgds-card-$TAG.img.xz.sha256")
ls -l "$IMG" "$IMG.xz" | awk '{print "[assemble.sh] " $5, $NF}'
