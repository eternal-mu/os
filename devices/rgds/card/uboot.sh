#!/bin/bash
# Step 3: TF-A bl31.elf + U-Boot 2026.01 (quartz64-a-rk3566_defconfig + the two ROCKNIX patches) -> idbloader.img, u-boot.itb,
# uboot-rgds.bin (laid out for SD LBA 64..32767). The Rockchip DDR blob (rkbin) goes into idbloader.img: it is the one proprietary piece
# of the boot chain; with NONFREE=0 this step stops after saying so (the loader cannot be built without it).
. "$(dirname "$0")/lib.sh"
W=$BUILD/uboot; R=$BUILD/uboot-out; clean_dir "$W"; clean_dir "$R"
[ "$NONFREE" = 1 ] || die "NONFREE=0: no idbloader.img without the Rockchip DDR blob (rkbin rk3568_ddr_1560MHz_v1.26.bin). Missing: idbloader.img, u-boot.itb. Build with NONFREE=1 or supply your own."
tar -xf "$(cached uboot)" -C "$W"; tar -xf "$(cached tfa)" -C "$W"; tar -xf "$(cached rkbin)" -C "$W"
U=$(echo "$W"/u-boot-*); T=$(echo "$W"/trusted-firmware-a-*); K=$(echo "$W"/rkbin-*)
DDR=$K/bin/rk35/rk3568_ddr_1560MHz_v1.26.bin; [ -f "$DDR" ] || die "rkbin has no $DDR"
log "patches"; for p in 001-fix-defconfig 002-boot-order; do
  patch -d "$U" -p1 --dry-run -s < "$(rocknix projects/ROCKNIX/devices/RK3566/packages/u-boot-Specific/patches/$p.patch)" && patch -d "$U" -p1 -s < "$(rocknix projects/ROCKNIX/devices/RK3566/packages/u-boot-Specific/patches/$p.patch)" || die "patch $p does not apply"; done
log "TF-A bl31 (PLAT=rk3568)"
make -C "$T" -j"$JOBS" PLAT=rk3568 CROSS_COMPILE="$CROSS" DEBUG=0 bl31 >"$W/tfa.log" 2>&1 || { tail -20 "$W/tfa.log"; die "TF-A build failed"; }
BL31=$T/build/rk3568/release/bl31/bl31.elf; [ -f "$BL31" ] || die "no bl31.elf"
log "U-Boot"
export ARCH=arm64 CROSS_COMPILE=$CROSS
make -C "$U" mrproper >/dev/null 2>&1; make -C "$U" quartz64-a-rk3566_defconfig >"$W/uboot.log" 2>&1
make -C "$U" -j"$JOBS" u-boot.dtb u-boot.img tools >>"$W/uboot.log" 2>&1 || { tail -20 "$W/uboot.log"; die "U-Boot (stage 1) failed"; }
make -C "$U" -j"$JOBS" BL31="$BL31" ROCKCHIP_TPL="$DDR" CONFIG_MKIMAGE_DTC_PATH="scripts/dtc/dtc" >>"$W/uboot.log" 2>&1 || { tail -20 "$W/uboot.log"; die "U-Boot (stage 2) failed"; }
[ -f "$U/u-boot.itb" ] && [ -f "$U/idbloader.img" ] || die "U-Boot built no idbloader.img/u-boot.itb (see $W/uboot.log)"
cp "$U/idbloader.img" "$U/u-boot.itb" "$R/"
# uboot-rgds.bin: SD LBA 64..32767 = idbloader at +0, u-boot.itb at LBA 16384 (= +16320 sectors)
truncate -s $(( (32768-64)*512 )) "$R/uboot-rgds.bin"
dd if="$R/idbloader.img" of="$R/uboot-rgds.bin" bs=512 conv=notrunc status=none
[ $(( $(stat -c %s "$R/idbloader.img") )) -le $((16320*512)) ] || die "idbloader.img runs into u-boot.itb"
dd if="$R/u-boot.itb" of="$R/uboot-rgds.bin" bs=512 seek=16320 conv=notrunc status=none
[ $(( $(stat -c %s "$R/u-boot.itb") )) -le $(( (32768-16384)*512 )) ] || die "u-boot.itb does not fit before the esp"
# licence texts that travel with the binaries
L=$R/licences; mkdir -p "$L"; cp "$U/Licenses/gpl-2.0.txt" "$L/U-Boot-GPL-2.0.txt"; cp "$T/docs/license.rst" "$L/TF-A-BSD-3-Clause.rst"
cat > "$L/Rockchip-DDR-blob.txt" <<N
rk3568_ddr_1560MHz_v1.26.bin (Rockchip, from https://github.com/rockchip-linux/rkbin commit 3e288fe814e059dd06833495f845cab04ac20a5c)
is linked into idbloader.img (DRAM training). Copyright Rockchip Electronics Co., Ltd. The rkbin repository carries no licence file;
Rockchip publishes the file for use with its SoCs and every RK3568 distribution redistributes it unmodified. It is shipped here as an
unmodified binary inside idbloader.img, for the RG DS (Rockchip RK3566/RK3568) only. U-Boot itself is GPL-2.0-or-later, TF-A is BSD-3-Clause.
N
sha256sum "$DDR" | sed 's|  .*|  rk3568_ddr_1560MHz_v1.26.bin|' >> "$L/Rockchip-DDR-blob.txt"
log "idbloader.img $(stat -c %s "$R/idbloader.img") bytes, u-boot.itb $(stat -c %s "$R/u-boot.itb") bytes"
find "${W:?}" -mindepth 1 -delete
