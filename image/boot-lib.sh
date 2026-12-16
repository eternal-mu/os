# Shared helpers for the per-device boot recipes (devices/<dev>/boot/build.sh source this). Run on the Debian builder.
# Env: HERE (repo), OUT, T (tmp), ARCH (arm64). Needs: apt (backports enabled), dpkg-deb, kmod, squashfs-tools, dosfstools, mtools.
set -euo pipefail; export PATH=$PATH:/usr/sbin:/sbin
HERE=${HERE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}; OUT=${OUT:-/work/out}; T=${T:-/work/tmp}; mkdir -p "$OUT" "$T"

# kernel_fetch [suite]: unpack Debian's arm64 kernel (default trixie-backports: 7.x has rk3568-anbernic-rg-ds.dtb; trixie's 6.12 does not).
# Sets K (root with usr/lib/modules/<ver>/{vmlinuz,dtb/,kernel/}) and KVER.
kernel_fetch() {
  local suite=${1:-trixie-backports}; K=$T/kernel
  KVER=$(apt-cache -t "$suite" depends linux-image-arm64 | sed -n 's/^ *Depends: linux-image-\(.*\)$/\1/p')
  [ -n "$KVER" ] || { echo "no linux-image-arm64 in $suite"; return 1; }
  if [ ! -f "$K/usr/lib/modules/$KVER/vmlinuz" ]; then
    mkdir -p "$K" "$T/debs"; (cd "$T/debs" && apt-get download "linux-binary-$KVER" "linux-modules-$KVER" "linux-base-$KVER" >/dev/null)
    for d in "$T"/debs/*.deb; do dpkg-deb -x "$d" "$K"; done; find "$T/debs" -mindepth 1 -delete
  fi
  echo "kernel $KVER"
}

# make_devpack <out.sqfs> <extra dir merged at /> : the device layer = this kernel's modules (+ the dir: usr/lib/firmware, etc/...).
make_devpack() {
  local out=$1 extra=$2 s=$T/devpack-src
  [ -d "$s" ] && find "${s:?}" -mindepth 1 -delete; mkdir -p "$s/usr/lib/modules"
  [ -d "$extra" ] && cp -a "$extra/." "$s/"
  mkdir -p "$s/usr/lib/modules/$KVER" "$s/etc"
  # modules only: no kernel image, no device trees (those are loose files in the boot piece)
  [ -d "$s/usr/lib/modules/$KVER/kernel" ] || (cd "$K/usr/lib/modules/$KVER" && tar -cf - --exclude=./vmlinuz --exclude=./dtb --exclude=./System.map --exclude=./config .) | (cd "$s/usr/lib/modules/$KVER" && tar -xf -)
  ln -s usr/lib "$s/lib"; depmod -b "$s" -a "$KVER"; rm "$s/lib"
  mksquashfs "$s" "$out" -comp zstd -Xcompression-level 15 -b 256K -noappend -all-root -quiet
  find "${s:?}" -mindepth 1 -delete
}

# make_fat <out.img> <size MiB> <label> <src dir>: FAT image of a directory, no root needed.
make_fat() {
  local out=$1 mib=$2 label=$3 src=$4
  rm -f "$out"; truncate -s "${mib}M" "$out"; mkfs.vfat -n "$label" -F 32 "$out" >/dev/null
  mcopy -i "$out" -s -Q "$src"/* ::/
}
