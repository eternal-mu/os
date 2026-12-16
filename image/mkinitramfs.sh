#!/bin/bash
# Build the eternalos initrd: busybox + image/initramfs/init + the kernel modules a device needs to reach its disks.
#   image/mkinitramfs.sh <kernel root (has usr/lib/modules/<ver>)> <kver> <modules.txt (module names, one per line)> <out initrd>
# INITRD_COMP=none writes a plain cpio (kernels without RD_ZSTD: ROCKNIX's only has RD_LZO and ignores a zstd initrd, silently).
# Needs busybox-static, kmod, cpio, zstd. Modules are written uncompressed; the order is dependency order (modprobe --show-depends).
set -euo pipefail
export PATH=$PATH:/usr/sbin:/sbin; HERE=$(cd "$(dirname "$0")" && pwd); K=$1; KVER=$2; LIST=$3; OUTF=$4
t=$(mktemp -d); trap 'find "${t:?}" -mindepth 1 -delete; rmdir "$t"' EXIT
mkdir -p "$t"/{bin,sbin,etc,proc,sys,dev,run,newroot,lib/modules}
cp /usr/bin/busybox "$t/bin/busybox"; cp "$HERE/initramfs/init" "$t/init"; chmod 755 "$t/init"
[ -e "$K/lib" ] || ln -s usr/lib "$K/lib"
[ -f "$K/lib/modules/$KVER/modules.dep" ] || depmod -b "$K" -a "$KVER"
: > "$t/etc/modules.load"
grep -v -E '^(#|$)' "$LIST" | while read -r m; do
  modprobe -d "$K" -S "$KVER" --show-depends "$m" 2>/dev/null | sed -n 's/^insmod //p' || true
done | awk '!s[$0]++' | while read -r p; do
  n=$(basename "${p%.xz}"); n=${n%.zst}; cp "$p" "$t/lib/modules/$(basename "$p")"
  case $p in *.xz) xz -d -f "$t/lib/modules/$(basename "$p")";; *.zst) zstd -d -q --rm -f "$t/lib/modules/$(basename "$p")";; esac
  echo "$n" >> "$t/etc/modules.load"
done
(cd "$t" && find . | cpio -o -H newc --quiet | { case "${INITRD_COMP:-zstd}" in none) cat;; *) zstd -q -19 -T0;; esac; } > "$OUTF")
echo "initrd $(du -h "$OUTF" | cut -f1): $(wc -l < "$t/etc/modules.load") modules"
