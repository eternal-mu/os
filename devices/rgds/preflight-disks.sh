#!/bin/bash
# Builder side of the qemu check: the SAME initrd/devpack/system image as the card, in disks laid out like /flash and /storage.   preflight-disks.sh <card dir> <out dir>
# Test kernel = the builder's own Debian kernel (arm64, virtio); its filesystems are modules, so a second cpio (appended to the real initrd, which stays byte-identical)
# carries those modules and an /etc/modules.load for them. Disks: flash.img (FAT, label ROCKNIX), storage.img (ext4, label STORAGE, with a fake ROCKNIX tree), storage-nosys.img (no system image).
set -euo pipefail; export PATH=$PATH:/usr/sbin:/sbin; CARD=$1; O=$2; mkdir -p "$O"; HERE=$(cd "$(dirname "$0")/../.." && pwd); . "$HERE/image/boot-lib.sh" >/dev/null 2>&1 || true
KV=$(uname -r); T=$(mktemp -d /work/tmp/pfd.XXXXXX)
zcat -f /boot/vmlinuz-$KV > "$O/vmlinuz"
mkdir -p "$T/x/lib/modules" "$T/x/etc"; : > "$T/x/etc/modules.load"
for m in virtio_blk loop squashfs vfat fat overlay nls_cp437 nls_ascii nls_iso8859_1 configfs; do
  modprobe -S "$KV" --show-depends $m 2>/dev/null | sed -n 's/^insmod //p'; done | awk '!s[$0]++' | while read -r p; do
  b=$(basename "$p"); cp "$p" "$T/x/lib/modules/$b"; case $b in *.xz) xz -d -f "$T/x/lib/modules/$b"; b=${b%.xz};; *.zst) zstd -d -q --rm -f "$T/x/lib/modules/$b"; b=${b%.zst};; esac; echo "$b" >> "$T/x/etc/modules.load"; done
(cd "$T/x" && find . | cpio -o -H newc --quiet) > "$T/extra.cpio"
cp "$CARD/flash/eternalos/initrd.img" "$O/initrd-real.img"; cat "$CARD/flash/eternalos/initrd.img" "$T/extra.cpio" > "$O/initrd-test.img"
# flash: FAT with the eternalos dir (and ROCKNIX's extlinux dir so the restore logic has something to look at)
mkdir -p "$T/flash/eternalos" "$T/flash/extlinux"; cp -a "$CARD/flash/eternalos/." "$T/flash/eternalos/"; printf 'LABEL ROCKNIX\n  LINUX /KERNEL\n' > "$T/flash/extlinux/extlinux.conf"
rm -f "$O/flash.img"; truncate -s 200M "$O/flash.img"; mkfs.vfat -n ROCKNIX -F 32 "$O/flash.img" >/dev/null; mcopy -i "$O/flash.img" -s -Q "$T/flash"/* ::/
# storage: fake ROCKNIX /storage (no real user files): the Azahar tree with absolute symlinks like the real one, dummy keys
mkdir -p "$T/st/.config/azahar" "$T/st/.ssh" "$T/st/.cache" "$T/st/games-internal/roms/3ds/azahar/nand/00000000000000000000000000000000/title/00040030/00008f02/content" "$T/st/games-internal/roms/3ds/azahar/sdmc" "$T/st/games-internal/roms/savestates/3ds" "$T/st/roms" "$T/st/eternalos"
ln -s /storage/roms/3ds/azahar/nand "$T/st/.config/azahar/nand"; ln -s /storage/roms/3ds/azahar/sdmc "$T/st/.config/azahar/sdmc"; ln -s /storage/roms/savestates/3ds "$T/st/.config/azahar/states"
: > "$T/st/games-internal/roms/3ds/azahar/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app"
echo "ssh-ed25519 AAAA-preflight-dummy preflight" > "$T/st/.ssh/authorized_keys"; echo 0123456789abcdef0123456789abcdef > "$T/st/.cache/systemd-machine-id"
mkdir -p "$T/st-nosys"; cp -a "$T/st/." "$T/st-nosys/"
cp "$CARD/storage/eternalos/system-arm64.img" "$T/st/eternalos/system-arm64.img"
# files root-owned on disk like ROCKNIX's; /storage/roms is an empty dir that ROCKNIX (and our eternalos-state.sh) bind from games-internal/roms
sudo chown -R 0:0 "$T/st" "$T/st-nosys"; sudo mke2fs -q -F -t ext4 -L STORAGE -d "$T/st" "$O/storage.img" 600M; sudo mke2fs -q -F -t ext4 -L STORAGE -d "$T/st-nosys" "$O/storage-nosys.img" 64M; sudo chown build:build "$O/storage.img" "$O/storage-nosys.img"
sudo find "${T:?}" -mindepth 1 -delete; sudo rmdir "$T"; ls -l "$O" | awk '{print $5, $9}'
