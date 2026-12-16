#!/bin/bash
# Builder side of the qemu check: the SAME initrd/devpack/system image as the card, in disks laid out like /flash and /storage.   preflight-disks.sh <card dir> <out dir>
# Test kernel = the builder's own Debian kernel (arm64, virtio); its filesystems are modules, so a second cpio (appended to the real initrd, which stays byte-identical)
# carries those modules and an /etc/modules.load for them. Disks: flash.img (FAT, label ROCKNIX), storage.img (ext4, label STORAGE, with a fake ROCKNIX tree), storage-nosys.img (no system image).
set -euo pipefail; export PATH=$PATH:/usr/sbin:/sbin; CARD=$1; O=$2; mkdir -p "$O"; HERE=$(cd "$(dirname "$0")/../.." && pwd); . "$HERE/image/boot-lib.sh" >/dev/null 2>&1 || true
# Test kernel = Debian's generic arm64 kernel (the builder's own cloud kernel has no i6300esb watchdog); fetched once, unpacked (not installed) under /work/preflight/kroot
KR=/work/preflight/kroot; mkdir -p "$KR"
if ! ls "$KR"/boot/vmlinuz-* >/dev/null 2>&1; then P=$(apt-cache depends linux-image-arm64 | sed -n 's/.*Depends: //p' | head -1); [ -n "$P" ] || { echo "no linux-image for the test kernel"; exit 1; }
  (cd /work/preflight && apt-get download "$P" >/dev/null) && dpkg -x /work/preflight/${P}_*.deb "$KR"; fi
KV=$(ls "$KR"/boot/vmlinuz-* | head -1 | sed 's|.*/vmlinuz-||'); [ -e "$KR/lib" ] || ln -s usr/lib "$KR/lib"; [ -f "$KR/lib/modules/$KV/modules.dep" ] || depmod -b "$KR" "$KV"
T=$(mktemp -d /work/tmp/pfd.XXXXXX)
zcat -f "$KR/boot/vmlinuz-$KV" > "$O/vmlinuz"
mkdir -p "$T/x/lib/modules" "$T/x/etc"; : > "$T/x/etc/modules.load"
for m in virtio_blk loop squashfs vfat fat overlay nls_cp437 nls_ascii nls_iso8859_1 configfs ext4 i6300esb virtio_net; do
  modprobe -d "$KR" -S "$KV" --show-depends $m 2>/dev/null | sed -n 's/^insmod //p'; done | awk '!s[$0]++' | while read -r p; do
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
if [ -f /work/preflight/rescue-key/rescue_key.pub ]; then cp /work/preflight/rescue-key/rescue_key.pub "$T/st/.ssh/authorized_keys"; else echo "ssh-ed25519 AAAA-preflight-dummy preflight" > "$T/st/.ssh/authorized_keys"; fi   # preflight.sh's rescue test logs in with this key; echo 0123456789abcdef0123456789abcdef > "$T/st/.cache/systemd-machine-id"
mkdir -p "$T/st-nosys"; cp -a "$T/st/." "$T/st-nosys/"
# a card that already booted ours once and crashed: state copy in place, a stale shader-cache load marker, a pipeline cache file (must survive), and a Mali cache of another title
mkdir -p "$T/st-stale"; cp -a "$T/st/." "$T/st-stale/"; DA=$T/st-stale/eternalos/data/azahar; mkdir -p "$DA/nand/00000000000000000000000000000000/title/00040030/00008f02/content" "$DA/shaders/vulkan/pipeline"
: > "$DA/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app"; : > "$DA/shaders/vulkan/pipeline/0004003000008F02-loading.flag"; : > "$DA/shaders/vulkan/pipeline/0004003000008f02-ABCD.bin"
cp "$CARD/storage/eternalos/system-arm64.img" "$T/st/eternalos/system-arm64.img"; cp "$T/st/eternalos/system-arm64.img" "$T/st-stale/eternalos/system-arm64.img"
# files root-owned on disk like ROCKNIX's; /storage/roms is an empty dir that ROCKNIX (and our eternalos-state.sh) bind from games-internal/roms
sudo chown -R 0:0 "$T/st" "$T/st-nosys" "$T/st-stale"; sudo chown -R 1000:1000 "$T/st-stale/eternalos/data"; sudo mke2fs -q -F -t ext4 -L STORAGE -d "$T/st" "$O/storage.img" 600M; sudo mke2fs -q -F -t ext4 -L STORAGE -d "$T/st-nosys" "$O/storage-nosys.img" 64M; sudo mke2fs -q -F -t ext4 -L STORAGE -d "$T/st-stale" "$O/storage-stale.img" 600M; sudo chown build:build "$O/storage.img" "$O/storage-nosys.img" "$O/storage-stale.img"
sudo find "${T:?}" -mindepth 1 -delete; sudo rmdir "$T"; ls -l "$O" | awk '{print $5, $9}'
