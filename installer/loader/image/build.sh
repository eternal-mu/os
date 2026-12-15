#!/bin/bash
# Build the RG DS loader image: a minimal mainline arm64 kernel with the loader as its built-in initramfs, packed as an
# Android boot image (header v2) for `fastboot boot`. Output: installer/build/rgds-loader.img.
#
#   bash installer/loader/image/build.sh        # heavy: a kernel build, ~10 min on 12 cores
#
# Needs: clang + lld + llvm-objcopy (kernel LLVM=1 build), the Android NDK (static aarch64 loader), curl, xz, make,
# python3, bison, flex, bc. No root, no container. Env: WORK (cache dir), KVER, NDK, LOADER_ARGS, BUDGET_BYTES.
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); OUT=$HERE/../../build
WORK=${WORK:-/mnt/build/eternalos-installer-test}; KVER=${KVER:-7.0}; KSRC=$WORK/linux-$KVER
# Size budget: the RG DS U-Boot stalls on downloads past ~9.2 MB (devices/rgds.md Q1); stay well under, 4 MB is proven.
BUDGET_BYTES=${BUDGET_BYTES:-8388608}; SOFT_BYTES=4194304
# What the loader gets as PID 1: the SD card is mmc1 (sdmmc0), the data partition of the OS image is partition 2.
LOADER_ARGS=${LOADER_ARGS:---target /dev/mmcblk1 --mount /dev/mmcblk1p2:ext4:/mnt/data}
CMDLINE="console=ttyS2,1500000 earlycon quiet rdinit=/init -- $LOADER_ARGS"
mkdir -p "$WORK" "$OUT"

# 1. kernel source (a release tarball; the RG DS device tree is in mainline since 7.0)
if [ ! -d "$KSRC" ]; then
  [ -f "$WORK/linux-$KVER.tar.xz" ] || curl -sSfL -o "$WORK/linux-$KVER.tar.xz" "https://cdn.kernel.org/pub/linux/kernel/v${KVER%%.*}.x/linux-$KVER.tar.xz"
  tar -C "$WORK" -xf "$WORK/linux-$KVER.tar.xz"
fi
test -f "$KSRC/arch/arm64/boot/dts/rockchip/rk3568-anbernic-rg-ds.dts"

# 2. the loader, static for arm64 (bionic static runs on any Linux kernel; no sysroot or container needed)
NDK=${NDK:-$(ls -d "$HOME"/Android/Sdk/ndk/2[7-9].* 2>/dev/null | sort -V | tail -1)}
TC=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin
"$TC/aarch64-linux-android24-clang" -Os -Wall -static -Wl,--gc-sections -ffunction-sections -fdata-sections -o "$WORK/init" "$HERE/../eternalos-loader.c"
"$TC/llvm-strip" "$WORK/init"
cat > "$WORK/initramfs.list" <<EOF
dir /dev 0755 0 0
nod /dev/console 0600 0 0 c 5 1
dir /proc 0755 0 0
dir /sys 0755 0 0
dir /mnt 0755 0 0
file /init $WORK/init 0755 0 0
EOF

# 3. kernel: arm64 tinyconfig + fragment, initramfs built in
cd "$KSRC"
M=(make ARCH=arm64 LLVM=1 -j"$(nproc)")
"${M[@]}" tinyconfig >/dev/null
scripts/kconfig/merge_config.sh -m -O . .config "$HERE/kernel.fragment" >/dev/null
scripts/config --set-str INITRAMFS_SOURCE "$WORK/initramfs.list" --enable INITRAMFS_COMPRESSION_NONE --set-str CMDLINE "$CMDLINE" --enable CMDLINE_FORCE
"${M[@]}" olddefconfig >/dev/null
"${M[@]}" Image.gz rockchip/rk3568-anbernic-rg-ds.dtb >"$WORK/kbuild.log" 2>&1 || { tail -30 "$WORK/kbuild.log"; exit 1; }

# 4. boot image
python3 "$HERE/mkbootimg.py" --kernel arch/arm64/boot/Image.gz --ramdisk /dev/null --dtb arch/arm64/boot/dts/rockchip/rk3568-anbernic-rg-ds.dtb \
  --cmdline "$CMDLINE" -o "$OUT/rgds-loader.img"
cp .config "$OUT/rgds-loader.config"
SZ=$(stat -c %s "$OUT/rgds-loader.img")
echo "rgds-loader.img: $SZ bytes (kernel $(stat -c %s arch/arm64/boot/Image.gz), dtb $(stat -c %s arch/arm64/boot/dts/rockchip/rk3568-anbernic-rg-ds.dtb), loader $(stat -c %s "$WORK/init"))"
[ "$SZ" -le "$BUDGET_BYTES" ] || { echo "OVER BUDGET ($BUDGET_BYTES)"; exit 1; }
[ "$SZ" -le "$SOFT_BYTES" ] || echo "note: over the 4 MB size that is proven on the device; under the ~9.2 MB stall limit"
