#!/bin/bash
# Step 4: kernel.org 7.3.5 + ROCKNIX's RK3566 patch set + RG DS device tree + panel driver, pinned .config -> Image, dtb, modules (incl. mali_kbase).
# Patch order = ROCKNIX scripts/unpack for the RK3566 build: patches/mainline, mainline-rockchip, 7.3 (project package), then the device's patches/linux.
# KERNEL_STOP=prepare stops after patching and the config check (used to reconcile the pin without a full build).
. "$(dirname "$0")/lib.sh"
W=$BUILD/kernel; R=$BUILD/kernel-out; clean_dir "$W"; clean_dir "$R"
P=projects/ROCKNIX; export ARCH=arm64 CROSS_COMPILE=$CROSS
log "unpack linux-$KERNEL_VERSION"; tar --no-same-owner -xf "$(cached linux)" -C "$W"; K=$W/linux-$KERNEL_VERSION
log "patches (dry run first, one by one)"; n=0
for d in $P/packages/linux/patches/mainline $P/packages/linux/patches/mainline-rockchip $P/packages/linux/patches/7.3 $P/devices/RK3566/patches/linux; do
  for p in $(cd "$CACHE/rocknix" && ls "$d"/*.patch | sort); do
    f=$(rocknix "$p")
    patch -d "$K" -p1 --dry-run -s -f < "$f" >"$W/p.out" 2>&1 || { cat "$W/p.out" | head -8; die "patch does not apply on $KERNEL_VERSION: $p"; }
    patch -d "$K" -p1 -s -f < "$f" >/dev/null; n=$((n+1))
  done
done; log "$n patches applied"
cp "$(rocknix $P/devices/RK3566/linux/dts/rockchip/rk3568-anbernic-rg-ds.dts)" "$(rocknix $P/devices/RK3566/linux/dts/rockchip/rk3568-anbernic-rg-ds.dtsi)" "$K/arch/arm64/boot/dts/rockchip/"
cp "$(rocknix $P/packages/linux-drivers/generic-dsi/sources/panel-generic-dsi.c)" "$K/drivers/gpu/drm/panel/"
echo "obj-y += panel-generic-dsi.o" >> "$K/drivers/gpu/drm/panel/Makefile"
# config: ROCKNIX's file with its two placeholders filled, plus the card's own deltas (kept in one visible place)
sed -e 's|@DEVICENAME@|eternalos|' -e 's|@INITRAMFS_SOURCE@||' "$(rocknix $P/devices/RK3566/linux/linux.aarch64.conf)" > "$K/.config"
cp "$K/.config" "$W/config.pinned"
# 1. no drift: olddefconfig on the pinned config may change toolchain-probe lines only (compiler/assembler/rustc features), nothing else
norm() { grep -E '^(CONFIG_|# CONFIG_)' "$1" | grep -v -E 'CC_VERSION_TEXT|GCC_VERSION|CC_IS_|CLANG|RUSTC|RUST_|AS_VERSION|AS_IS_|LD_VERSION|LD_IS_|LLD_|CC_HAS_|CC_CAN_|AS_HAS_|LD_CAN_|PAHOLE|TOOLS_SUPPORT|GCC_ASM|HAVE_GCC|HAVE_RUST|BINDGEN|CC_NO_|GCC_PLUGIN|CC_OPTIMIZE|ARM64_LSUI|INITRAMFS_(COMPRESSION|ROOT)|ARCH_SUPPORTS_.*(LTO|CFI)|HAVE_ARCH_(KASAN|KFENCE)|CPU_BIG' | sort; }
norm "$K/.config" > "$W/a.txt"; make -C "$K" olddefconfig >/dev/null; norm "$K/.config" > "$W/b.txt"
if ! diff "$W/a.txt" "$W/b.txt" > "$W/config.diff"; then head -40 "$W/config.diff"; die "olddefconfig changed the pinned config (diff above): update the pinned config or the delta list"; fi
log "olddefconfig: no drift against the pinned config"
# 2. the card's own deltas, kept in one visible place; each must survive olddefconfig
S=$K/scripts/config
$S --file "$K/.config" --enable RD_ZSTD --disable DRM_LIMA --disable DRM_PANFROST --enable PSTORE --enable PSTORE_CONSOLE --enable PSTORE_RAM   # our initrd is zstd (the pinned config has RD_LZO only: it would ignore it); libmali needs Panfrost off; PSTORE(+console, ramoops) keeps the last kernel log across a panic or watchdog reset (docs/crash-reports.md)
make -C "$K" olddefconfig >/dev/null
grep -q '^CONFIG_RD_ZSTD=y' "$K/.config" && ! grep -q '^CONFIG_DRM_PANFROST=[ym]' "$K/.config" && grep -q '^CONFIG_PSTORE_RAM=[ym]' "$K/.config" && grep -q '^CONFIG_PSTORE_CONSOLE=y' "$K/.config" || die "a card config delta did not survive olddefconfig"
cp "$W/config.pinned" "$R/kernel.config.pinned"; cp "$K/.config" "$W/config.card"
cp "$W/config.card" "$R/kernel.config.card"
if [ "${KERNEL_STOP:-}" = prepare ]; then log "stopped after prepare"; exit 0; fi
log "build Image dtbs modules (-j$JOBS)"
make -C "$K" -j"$JOBS" Image dtbs modules >"$W/build.log" 2>&1 || { grep -E 'error|Error' "$W/build.log" | tail -20; die "kernel build failed (log: $W/build.log)"; }
KVER=$(make -s -C "$K" kernelrelease); [ "$KVER" = "$KERNEL_VERSION" ] || log "NOTE kernelrelease is $KVER (the device's uname -r is $KERNEL_VERSION)"
M=$R/modroot; mkdir -p "$M"; make -C "$K" -s INSTALL_MOD_PATH="$M" INSTALL_MOD_STRIP=1 modules_install >/dev/null
log "out-of-tree mali_kbase"; mkdir -p "$W/kbase"; tar --no-same-owner -xf "$(cached mali_kbase)" -C "$W/kbase"; MK=$(echo "$W"/kbase/mali_kbase-*)
for p in $(cd "$CACHE/rocknix" && ls $P/devices/RK3566/patches/mali-bifrost/*.patch | sort); do
  patch -d "$MK" -p1 --dry-run -s < "$(rocknix "$p")" >/dev/null 2>&1 || die "mali_kbase patch does not apply: $p"; patch -d "$MK" -p1 -s < "$(rocknix "$p")" >/dev/null; done
# CONFIG_MALI_DEVFREQ=y: with M= the module's own Makefile default (y) is not read; without it the GPU stays at its 99 MHz boot clock (tests/unit/test_rgds_kbase_devfreq.py)
make -C "$K" -j"$JOBS" M="$MK/product/kernel/drivers/gpu/arm/midgard" KDIR="$K" CONFIG_MALI_MIDGARD=m CONFIG_MALI_PLATFORM_NAME=devicetree CONFIG_MALI_REAL_HW=y CONFIG_MALI_DEVFREQ=y modules >"$W/kbase.log" 2>&1 || { tail -20 "$W/kbase.log"; die "mali_kbase build failed"; }
mkdir -p "$M/lib/modules/$KVER/extra"; cp "$MK/product/kernel/drivers/gpu/arm/midgard/mali_kbase.ko" "$M/lib/modules/$KVER/extra/"; "${CROSS}strip" --strip-debug "$M/lib/modules/$KVER/extra/mali_kbase.ko"
depmod -b "$M" -a "$KVER"
cp "$K/arch/arm64/boot/Image" "$R/Image"; mkdir -p "$R/dtb"; cp "$K/arch/arm64/boot/dts/rockchip/rk3568-anbernic-rg-ds.dtb" "$R/dtb/"
echo "$KVER" > "$R/kver"; cp "$K/.config" "$R/kernel.config"
# licence + corresponding-source pieces
mkdir -p "$R/licences"; cp "$K/COPYING" "$R/licences/Linux-COPYING.txt"; cp "$MK"/LICENSE* "$R/licences/mali_kbase-LICENSE.txt" 2>/dev/null || true
log "Image $(stat -c %s "$R/Image") bytes, KVER $KVER, $(find "$M" -name '*.ko' | wc -l) modules"
find "${W:?}" -mindepth 1 -delete
