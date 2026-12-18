#!/bin/bash
# runs INSIDE Dockerfile.tools. stdin = `docker export` of the rootfs image. Mounts: /app (optional: eternalos-settings.cia), /repotools (tools/), /work (rw: output), /primed (optional), /userdata (azahar-emu dir), /out (azahar binary).
# Builds a GPT/UEFI disk (200 MiB ESP + ext4 root) without mounting anything: partitions are populated from directories.
set -euo pipefail
SIZE_MB=${SIZE_MB:-4500}; IMG=/work/eternalos.img; ROOT=/tmp/root
mkdir -p $ROOT; tar -xpf - -C $ROOT
# azahar + the user's baked state (HOME/firmware/game, produced by tools/userdata.sh)
install -D -m755 /out/azahar $ROOT/opt/azahar/usr/bin/azahar
mkdir -p $ROOT/home/kiosk/.local/share
SRC=/userdata/azahar-emu; [ -d /primed/azahar-emu ] && SRC=/primed/azahar-emu   # hand-primed HOME state wins (host/mac/save-primed.sh)
cp -a $SRC $ROOT/home/kiosk/.local/share/azahar-emu
# sysbridge/firstboot.py INSTALL_MARKER (image/build-data.sh does the same): without this empty file `home-app` is empty and Azahar opens with no HOME title
: > $ROOT/home/kiosk/.local/share/azahar-emu/.firstboot-installed
# the settings app (settings-app/3ds, built by host/mac/build.sh) as an installed title: shows as an icon on HOME
if [ -f /app/eternalos-settings.cia ]; then python3 /repotools/install_app.py $ROOT/home/kiosk/.local/share/azahar-emu /app/eternalos-settings.cia "${APP_MEDIA:-sd}"; fi
chown -R 1000:1000 $ROOT/home/kiosk
# files docker bind-mounts at runtime and so never exports
echo eternalos > $ROOT/etc/hostname; printf '127.0.0.1 localhost\n127.0.1.1 eternalos\n' > $ROOT/etc/hosts; : > $ROOT/etc/resolv.conf
# bootloader: standalone GRUB EFI image that finds the root by label (no grub-install: it probes the build host's devices)
mkdir -p $ROOT/boot/grub $ROOT/boot/efi /tmp/esp/EFI/BOOT
cat > $ROOT/boot/grub/grub.cfg <<'G'
set timeout=0
search --no-floppy --label eternalos-root --set=root
menuentry eternalos {
  linux /vmlinuz root=LABEL=eternalos-root ro quiet loglevel=3 console=ttyAMA0 video=Virtual-2:640x480e drm_kms_helper.fbdev_emulation=0 vt.global_cursor_default=0 fsck.mode=skip
  initrd /initrd.img
}
G
printf 'search --no-floppy --label eternalos-root --set=root\nconfigfile ($root)/boot/grub/grub.cfg\n' > /tmp/embed.cfg
grub-mkimage -O arm64-efi -o /tmp/esp/EFI/BOOT/BOOTAA64.EFI -p /boot/grub -c /tmp/embed.cfg \
  part_gpt part_msdos fat ext2 search search_label configfile normal linux echo gzio boot
# partitions
ESP_MB=200; ROOT_MB=$((SIZE_MB - ESP_MB - 2))
mkfs.vfat -C -n ETERNALESP /tmp/esp.img $((ESP_MB * 1024)) >/dev/null
mcopy -s -i /tmp/esp.img /tmp/esp/EFI ::/
mke2fs -q -t ext4 -L eternalos-root -O ^has_journal -d $ROOT /tmp/root.img ${ROOT_MB}M
rm -f $IMG; truncate -s ${SIZE_MB}M $IMG
sfdisk -q $IMG <<S
label: gpt
start=2048, size=${ESP_MB}MiB, type=U
type=L
S
dd if=/tmp/esp.img of=$IMG bs=1M seek=1 conv=notrunc,sparse status=none
dd if=/tmp/root.img of=$IMG bs=1M seek=$((ESP_MB + 1)) conv=notrunc,sparse status=none
echo built $IMG; du -h --apparent-size $IMG; du -h $IMG
