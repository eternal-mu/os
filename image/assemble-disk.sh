#!/bin/bash
# Test disk for the QEMU arm64 device: GPT with the 7 partitions of docs/image.md (esp, boot_a/b, system_a/b, data, games), slot A filled,
# slot B empty (or a copy with SLOT_B=copy). `games` is last: a fresh exFAT, label ETERNALOS, GAMES_MIB (1024) big, as shipped; the disk ends
# right after it, so a test that wants to see the first-boot grow resizes the qcow2 first (tests/storage-grow.sh does).
#   OUT=<dir with system-arm64.img boot-qemu-arm64.img esp-qemu-arm64.img [data-private.img]> image/assemble-disk.sh -> $OUT/disk-qemu-arm64.qcow2
#   no data-private.img: `data` is an empty ext4 (label eternalos-data, DATA_MIB, default 256); HOME then has no 3DS system files (test data is the user's own).
#   GAMES_FILE=<file>: put that one file in `games` (loop mount, needs sudo): the "shipped volume is not empty" case; output name $DISK_NAME.
#   GAMES_DIR=<dir>: copy that whole tree into `games` the same way (the user copied files to ETERNALOS before the first start); output name $DISK_NAME.
# Needs sfdisk, qemu-img, mkfs.exfat (exfatprogs), mke2fs.
set -euo pipefail
OUT=${OUT:-/work/out}; A=${ARCH:-arm64}; DEV=${DEV:-qemu-arm64}; T_DIR=${T:-/work/tmp}; RAW=$T_DIR/disk.raw
GAMES_M=${GAMES_MIB:-1024}; DISK_NAME=${DISK_NAME:-disk-$DEV.qcow2}
SYS=$OUT/system-$A.img; BOOT=$OUT/boot-$DEV.img; ESP=$OUT/esp-$DEV.img; DATA=$OUT/data-private.img
mib() { echo $(( ($(stat -c %s "$1") + 1048575) / 1048576 )); }
ESP_M=64; BOOT_M=$(mib "$BOOT"); SYS_M=$(( ($(mib "$SYS") + 64 + 15) / 16 * 16 )); # system slot: image + 64 MiB headroom
if [ -f "$DATA" ]; then DATA_M=$(mib "$DATA"); else DATA=$T_DIR/data-empty.img; DATA_M=${DATA_MIB:-256}; rm -f "$DATA"; truncate -s ${DATA_M}M "$DATA"; mke2fs -q -t ext4 -L eternalos-data -O ^has_journal "$DATA"; fi
[ "$BOOT_M" -le 256 ] || { echo "boot piece larger than its 256 MiB slot"; exit 1; }
BOOT_M=256; ESP_START=1; BA=$((ESP_START+ESP_M)); BB=$((BA+BOOT_M)); SA=$((BB+BOOT_M)); SB=$((SA+SYS_M)); DS=$((SB+SYS_M)); GS=$((DS+DATA_M)); TOTAL=$((GS+GAMES_M+1))
rm -f "$RAW"; truncate -s ${TOTAL}M "$RAW"
sfdisk -q "$RAW" <<S
label: gpt
start=${ESP_START}MiB, size=${ESP_M}MiB, type=U, name="esp"
start=${BA}MiB, size=${BOOT_M}MiB, type=L, name="boot_a"
start=${BB}MiB, size=${BOOT_M}MiB, type=L, name="boot_b"
start=${SA}MiB, size=${SYS_M}MiB, type=L, name="system_a"
start=${SB}MiB, size=${SYS_M}MiB, type=L, name="system_b"
start=${DS}MiB, size=${DATA_M}MiB, type=L, name="data"
start=${GS}MiB, size=${GAMES_M}MiB, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="games"
S
G=$T_DIR/games.img; rm -f "$G"; truncate -s ${GAMES_M}M "$G"; mkfs.exfat -L ETERNALOS "$G" >/dev/null
if [ -n "${GAMES_FILE:-}" ]; then m=$(mktemp -d "$T_DIR/gm.XXXXXX"); sudo mount -o loop,uid=$(id -u) "$G" "$m"; cp "$GAMES_FILE" "$m/"; sync; sudo umount "$m"; rmdir "$m"; fi
if [ -n "${GAMES_DIR:-}" ]; then m=$(mktemp -d "$T_DIR/gm.XXXXXX"); sudo mount -o loop,uid=$(id -u) "$G" "$m"; cp -R "$GAMES_DIR"/. "$m"/; sync; sudo umount "$m"; rmdir "$m"; fi
put() { dd if="$1" of="$RAW" bs=1M seek="$2" conv=notrunc,sparse status=none; }
put "$ESP" $ESP_START; put "$BOOT" $BA; put "$SYS" $SA; put "$DATA" $DS; put "$G" $GS
[ "${SLOT_B:-}" = copy ] && { put "$BOOT" $BB; put "$SYS" $SB; }
sfdisk -l "$RAW" | tail -8
# A host with qemu-img outside the build container can convert the raw disk there.
if [ "${RAW_ONLY:-0}" = 1 ]; then exit 0; fi
qemu-img convert -c -O qcow2 "$RAW" "$OUT/$DISK_NAME"; rm -f "$RAW" "$G"; ls -l "$OUT/$DISK_NAME"
