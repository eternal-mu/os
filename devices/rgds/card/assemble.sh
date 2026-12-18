#!/bin/bash
# Step 8: assemble the card image (docs/image.md layout, 7 GPT partitions) from the outputs of uboot.sh kernel.sh gpu.sh firmware.sh and the shared system image.
#   assemble.sh [--no-nonfree]     NONFREE=0 does the same: leaves out the Rockchip DDR blob (so no loader) and libmali, prints what is missing
#   ONE_CARD=1 assemble.sh         (off by default) the combined RG DS + RP5 card of docs/one-card.md: adds partition 8 `rp5boot` (before `games`) and the output name rgds-rp5-card-*. Needs RP5_OUT (below).
# Inputs: $BUILD/{uboot-out,kernel-out,gpu-out,fw-out}, SYSTEM_IMG (default $OUT/input/system-arm64.img: the squashfs of image/build-system.sh, not built here).
# Output: $OUT/rgds-card-<version>.img (kept for preflight.sh), .img.xz, .img.xz.sha256.
. "$(dirname "$0")/lib.sh"
[ "${1:-}" = --no-nonfree ] && NONFREE=0
SYSTEM_IMG=${SYSTEM_IMG:-$OUT/input/system-arm64.img}; [ -f "$SYSTEM_IMG" ] || die "no system image at $SYSTEM_IMG (SYSTEM_IMG=...; built by image/build-system.sh)"
ONE_CARD=${ONE_CARD:-0}; CARDNAME=rgds-card; [ "$ONE_CARD" = 1 ] && CARDNAME=rgds-rp5-card
TAG=$VERSION; [ "$NONFREE" = 1 ] || TAG=$VERSION-no-nonfree
IMG=$OUT/$CARDNAME-$TAG.img; A=$BUILD/asm; clean_dir "$A"
U=$BUILD/uboot-out; K=$BUILD/kernel-out; G=$BUILD/gpu-out; F=$BUILD/fw-out; WSI=$BUILD/wsi-out
[ -f "$K/Image" ] || die "no kernel (run kernel.sh)"; [ -d "$F" ] || die "no firmware (run firmware.sh)"; [ -f "$WSI/usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so" ] || die "no Vulkan WSI layer (run wsi.sh)"
if [ "$NONFREE" = 1 ]; then [ -f "$U/uboot-rgds.bin" ] || die "no loader (run uboot.sh)"; [ -d "$G/usr/lib/eternalos-gpu" ] || die "no libmali (run gpu.sh)"
else log "NO-NONFREE: the image will lack (1) the Rockchip DDR blob, so uboot-rgds.bin / idbloader.img (the card does not boot without a loader), (2) libmali: usr/lib/eternalos-gpu/* and the Arm EULA. Supply them or build with NONFREE=1."; fi
KVER=$(cat "$K/kver"); BOOT_D=$REPO/devices/rgds/boot
# ---- sizes (MiB): docs/image.md. gap+loader 16, esp 64, boot 256 x2, system = image+512 rounded to 16 (room for a bigger image in an OTA: the partitions never move), data 4096 fixed (Azahar's installed titles live on it), games 1024 shipped (first boot grows it, keeping any files the user copied on first)
mib() { echo $(( ($(stat -c %s "$1") + 1048575) / 1048576 )); }
ESP_M=64; BOOT_M=256; SYS_M=$(( ($(mib "$SYSTEM_IMG") + 512 + 15) / 16 * 16 )); DATA_M=4096; GAMES_M=${GAMES_M:-1024}
# ---- licences: one tree, three places (esp/licences for a card reader, boot_a/licences, devpack /etc/eternalos/licences) + notices beside the blobs
LIC=$A/licences; mkdir -p "$LIC"
cp "$K"/licences/* "$LIC/"; cp "$WSI"/licences/* "$LIC/"; cp "$F/usr/share/licenses/linux-firmware-realtek/LICENCE.rtlwifi-firmware.txt" "$LIC/Realtek-firmware-LICENCE.rtlwifi-firmware.txt"; cp "$F/usr/share/licenses/linux-firmware-realtek/WHENCE" "$LIC/linux-firmware-WHENCE.txt"
if [ "$NONFREE" = 1 ]; then cp "$U"/licences/* "$LIC/"; cp "$G/usr/share/licenses/libmali/LES-PRE-20769.txt" "$LIC/Arm-Mali-EULA-LES-PRE-20769.txt"; fi
cat > "$LIC/README.txt" <<N
EternalOS RG DS card $TAG: licences and notices of the components in this image.
Vulkan window-system-integration layer: ARM vulkan-wsi-layer (MIT), built from the pinned source (Vulkan-WSI-layer-MIT.txt).
Source for every GPL/LGPL component: the SOURCES.txt published next to this image (kernel, U-Boot, TF-A, patches, config, mali_kbase, Azahar, melonDS).
$(ls "$LIC" | grep -v README | sed 's/^/  /')
Non-free components: $( [ "$NONFREE" = 1 ] && echo "Rockchip DRAM-init blob rk3568_ddr_1560MHz_v1.26.bin (inside idbloader.img, notice: Rockchip-DDR-blob.txt) and Arm Mali userspace driver libmali g29p1 (Arm End User Licence Agreement LES-PRE-20769, text: Arm-Mali-EULA-LES-PRE-20769.txt; used only on Mali-based devices)." || echo "none (built with --no-nonfree: no Rockchip DDR blob, no libmali).")
Realtek Wi-Fi/Bluetooth firmware is redistributed unmodified under the Realtek licence (Realtek-firmware-LICENCE.rtlwifi-firmware.txt).
N
# ---- device layer (devpack): the shared RG DS layer (devices/rgds/layer/install.sh, also what the ROCKNIX-hosted dev build installs) + modules + firmware + libmali + Vulkan WSI layer + licences + update config: card/layer.sh
L=$A/layer; K=$K F=$F G=$G WSI=$WSI LIC=$LIC KVER=$KVER NONFREE=$NONFREE "$CARD_DIR/layer.sh" "$L"
# ---- boot piece (boot_a): shared helpers from image/ (make_devpack, make_fat, mkinitramfs)
FINAL_OUT=$OUT; export HERE=$REPO OUT=$A/out T=$A/tmp; mkdir -p "$OUT" "$T"; . "$REPO/image/boot-lib.sh"; OUT=$FINAL_OUT   # boot-lib.sh wants its own OUT/T
P=$A/piece; mkdir -p "$P/dtb" "$P/extlinux" "$P/licences"
make_devpack "$P/devpack.sqfs" "$L"
mkdir -p "$A/kroot/usr/lib"; cp -a "$K/modroot/lib/modules" "$A/kroot/usr/lib/"
"$REPO/image/mkinitramfs.sh" "$A/kroot" "$KVER" "$BOOT_D/modules.txt" "$P/initrd.img" | sed 's/^/[assemble.sh] /'
cp "$K/Image" "$P/Image"; cp "$K/dtb/rk3568-anbernic-rg-ds.dtb" "$P/dtb/"; cp "$BOOT_D/extlinux.conf" "$P/extlinux/"; cp "$LIC"/* "$P/licences/"; echo "$KVER" > "$P/kver"
printf 'device=rgds\nformat=fat\nbootloader=u-boot 2026.01 built from source (quartz64-a-rk3566 + ROCKNIX boot-order patches), idbloader at LBA 64, u-boot.itb at LBA 16384\nkernel=%s built from kernel.org + ROCKNIX RK3566 patch set\n' "$KVER" > "$P/eternalos-boot.conf"
make_fat "$A/boot.img" "$BOOT_M" ETERNALBOOT "$P"
# ---- ONE_CARD=1: the RP5's boot piece (partition `rp5boot`, FAT, ONE copy: its boot loader reads /KERNEL, /dtbs, /loader/entries from a FAT partition and cannot pick a slot).
# RP5_OUT (built by a step that does not exist yet: the RP5 kernel from ROCKNIX's SM8250 tree): KERNEL, dtbs/, kver, modroot/lib/modules/<kver>, fw/usr/lib/firmware (optional)
if [ "$ONE_CARD" = 1 ]; then
  RP5_OUT=${RP5_OUT:-$BUILD/rp5-out}; RP5_M=$(python3 -c 'import sys; sys.path.insert(0,sys.argv[1]); import onecard; print(onecard.RP5_M)' "$CARD_DIR")
  for f in KERNEL kver; do [ -f "$RP5_OUT/$f" ] || die "ONE_CARD=1: no $RP5_OUT/$f (the RP5 kernel build; docs/one-card.md section 5)"; done; [ -d "$RP5_OUT/dtbs" ] || die "ONE_CARD=1: no $RP5_OUT/dtbs"
  R5=$A/rp5piece; mkdir -p "$R5/dtbs" "$R5/loader/entries"; RKVER=$(cat "$RP5_OUT/kver")
  K=$RP5_OUT F=$RP5_OUT/fw KVER=$RKVER "$REPO/devices/rp5/card/layer.sh" "$A/rp5layer"
  mkdir -p "$A/rp5kroot/usr/lib"; cp -a "$RP5_OUT/modroot/lib/modules" "$A/rp5kroot/usr/lib/"
  ( K=$RP5_OUT KVER=$RKVER; make_devpack "$R5/devpack-rp5.sqfs" "$A/rp5layer" )   # boot-lib.sh was sourced above
  INITRD_COMP=none "$REPO/image/mkinitramfs.sh" "$A/rp5kroot" "$RKVER" "$REPO/devices/rp5/card/modules.txt" "$R5/initrd.img" | sed 's/^/[assemble.sh] /'   # plain cpio: whether the SM8250 kernel has RD_ZSTD is unverified
  cp "$RP5_OUT/KERNEL" "$R5/KERNEL"; cp -a "$RP5_OUT/dtbs/." "$R5/dtbs/"; python3 "$CARD_DIR/onecard.py" bls "$RKVER" > "$R5/loader/entries/eternalos.conf"; echo "$RKVER" > "$R5/kver"
  printf 'device=rp5\nformat=fat\nbootloader=the RP5 boot menu (BLS entry, unverified)\nkernel=%s\n' "$RKVER" > "$R5/eternalos-boot.conf"
  make_fat "$A/rp5boot.img" "$RP5_M" RP5BOOT "$R5"
fi
# ---- esp (partition 1): boot.scr + slot env + licences (readable in a card reader)
E=$A/esp; mkdir -p "$E/eternalos"; mkimage -A arm64 -O linux -T script -C none -n eternalos-boot -d "$BOOT_D/boot.cmd" "$E/boot.scr" >/dev/null
printf 'boot_slot=a\nboot_try=3\nboot_ok=1\n' > "$E/eternalos/env.txt"; cp -a "$LIC" "$E/licences"; make_fat "$A/esp.img" "$ESP_M" ETERNALESP "$E"
# ---- data (4 GiB ext4 eternalos-data, fixed) and games (exFAT ETERNALOS, empty, 1 GiB: it compresses to nothing; the first boot grows it, keeping any files copied there first, and creates the folders)
truncate -s ${DATA_M}M "$A/data.img"; mkfs.ext4 -q -F -L eternalos-data -E lazy_itable_init=1,lazy_journal_init=1 "$A/data.img"
truncate -s ${GAMES_M}M "$A/games.img"; mkfs.exfat -L ETERNALOS "$A/games.img" >/dev/null
# ---- the disk
S0=32768; ES=$((ESP_M*2048)); BS=$((BOOT_M*2048)); SS=$((SYS_M*2048)); DS=$((DATA_M*2048)); GS=$((GAMES_M*2048))
P1=$S0; P2=$((P1+ES)); P3=$((P2+BS)); P4=$((P3+BS)); P5=$((P4+SS)); P6=$((P5+SS)); P7=$((P6+DS)); END=$((P7+GS)); TOTAL=$((END+2048))   # 1 MiB spare for the backup GPT
if [ "$ONE_CARD" = 1 ]; then P8=$P7; RS=$((RP5_M*2048)); P7=$((P8+RS)); END=$((P7+GS)); TOTAL=$((END+2048)); fi   # rp5boot (partition 8) sits where games would be; games moves behind it and stays the last partition
rm -f "$IMG"; truncate -s $((TOTAL*512)) "$IMG"
[ "$ONE_CARD" = 1 ] && python3 "$CARD_DIR/onecard.py" sfdisk $ESP_M $BOOT_M $SYS_M $DATA_M $GAMES_M $RP5_M | sfdisk -q "$IMG"
[ "$ONE_CARD" = 1 ] || sfdisk -q "$IMG" <<S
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
[ "$ONE_CARD" = 1 ] && put "$A/rp5boot.img" $P8
log "partitions (sectors): esp $P1 boot_a $P2 boot_b $P3 system_a $P4 system_b $P5 data $P6 games $P7; image $((TOTAL/2048)) MiB"
find "${A:?}" -mindepth 1 -delete
log "xz -9 with ${XZ_THREADS:-3} threads (about 700 MB RAM each; a bigger count was OOM-killed in the 12 GB colima VM; CI on the 16 GB arm64 runner sets XZ_THREADS=nproc)"
X0=$(date +%s); rm -f "$IMG.xz"; XB=(); [ -n "${XZ_THREADS:-}" ] && XB=(--block-size=48MiB)   # with the thread count set (CI) cut blocks of 48 MiB, not the default 192: the 4 threads stay busy to the end (measured 277 -> 224 s, +1.5% size)
xz -T"${XZ_THREADS:-3}" -9 "${XB[@]}" -k -f "$IMG"; (cd "$OUT" && sha256sum "$CARDNAME-$TAG.img.xz" > "$CARDNAME-$TAG.img.xz.sha256"); log "xz done in $(( $(date +%s) - X0 )) s"
ls -l "$IMG" "$IMG.xz" | awk '{print "[assemble.sh] " $5, $NF}'
