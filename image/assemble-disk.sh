#!/bin/bash
# Test disk for the QEMU arm64 device: GPT with the layout of docs/image.md, slot A filled, slot B empty (or a copy with SLOT_B=copy).
#   OUT=<dir with system-arm64.img boot-qemu-arm64.img esp-qemu-arm64.img data-private.img> image/assemble-disk.sh -> $OUT/disk-qemu-arm64.qcow2
set -euo pipefail
OUT=${OUT:-/work/out}; A=${ARCH:-arm64}; DEV=${DEV:-qemu-arm64}; RAW=${T:-/work/tmp}/disk.raw
SYS=$OUT/system-$A.img; BOOT=$OUT/boot-$DEV.img; ESP=$OUT/esp-$DEV.img; DATA=$OUT/data-private.img
mib() { echo $(( ($(stat -c %s "$1") + 1048575) / 1048576 )); }
ESP_M=64; BOOT_M=$(mib "$BOOT"); SYS_M=$(( ($(mib "$SYS") + 64 + 15) / 16 * 16 )); DATA_M=$(mib "$DATA")   # system slot: image + 64 MiB headroom
[ "$BOOT_M" -le 256 ] || { echo "boot piece larger than its 256 MiB slot"; exit 1; }
BOOT_M=256; ESP_START=1; BA=$((ESP_START+ESP_M)); BB=$((BA+BOOT_M)); SA=$((BB+BOOT_M)); SB=$((SA+SYS_M)); DS=$((SB+SYS_M)); TOTAL=$((DS+DATA_M+1))
rm -f "$RAW"; truncate -s ${TOTAL}M "$RAW"
sfdisk -q "$RAW" <<S
label: gpt
start=${ESP_START}MiB, size=${ESP_M}MiB, type=U, name="esp"
start=${BA}MiB, size=${BOOT_M}MiB, type=L, name="boot_a"
start=${BB}MiB, size=${BOOT_M}MiB, type=L, name="boot_b"
start=${SA}MiB, size=${SYS_M}MiB, type=L, name="system_a"
start=${SB}MiB, size=${SYS_M}MiB, type=L, name="system_b"
start=${DS}MiB, size=${DATA_M}MiB, type=L, name="data"
S
put() { dd if="$1" of="$RAW" bs=1M seek="$2" conv=notrunc,sparse status=none; }
put "$ESP" $ESP_START; put "$BOOT" $BA; put "$SYS" $SA; put "$DATA" $DS
[ "${SLOT_B:-}" = copy ] && { put "$BOOT" $BB; put "$SYS" $SB; }
sfdisk -l "$RAW" | tail -8
qemu-img convert -c -O qcow2 "$RAW" "$OUT/disk-$DEV.qcow2"; rm -f "$RAW"; ls -l "$OUT/disk-$DEV.qcow2"
