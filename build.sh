#!/bin/bash
# Build /mnt/build/eternalos/out/eternalos.img: Debian trixie + cage + Azahar AppImage, GPT/UEFI/GRUB, boots straight to the HOME Menu.
# DEVICE=qemu (default) | rgds picks devices/<DEVICE>.screens.toml.
# Prereqs (see NOTES.md): $ETERNALOS_PRIVATE (default $R/private) with firmware+keys, dl/azahar.AppImage extracted to appimage/squashfs-root, docker.
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd)
IMG=$R/out/eternalos.img; MNT=$R/mnt; SIZE=${SIZE:-3500M}
mkdir -p $R/out $MNT

# 1. userspace: decrypted+installed firmware (once). ETERNALOS_PRIVATE = the user's own system files + game (default $R/private)
P=${ETERNALOS_PRIVATE:-$R/private}
$HERE/tools/userdata.sh $P $R/work/home/.local/share/azahar-emu $R/work/dec

# 1b. the settings app (settings-app/3ds) as an installed title: an icon on HOME
$HERE/settings-app/3ds/build.sh $R/work/app >/dev/null
python3 $HERE/tools/install_app.py $R/work/home/.local/share/azahar-emu $R/work/app/eternalos-settings.cia "${APP_MEDIA:-sd}" >/dev/null

# 2. base rootfs (container export)
docker build -q -t eternalos-base $HERE/stage >/dev/null
cid=$(docker create eternalos-base /bin/true); docker export $cid > $R/work/rootfs.tar; docker rm $cid >/dev/null

# 3. disk image
truncate -s $SIZE $IMG
sfdisk -q $IMG <<S
label: gpt
start=2048, size=200MiB, type=U
type=L
S
LOOP=$(sudo losetup -fP --show $IMG)
trap 'sudo umount -R $MNT 2>/dev/null || true; sudo losetup -d $LOOP' EXIT
sudo mkfs.vfat -n ETERNALOSESP ${LOOP}p1 >/dev/null
sudo mkfs.ext4 -q -L eternalos-root -O ^has_journal ${LOOP}p2
sudo mount ${LOOP}p2 $MNT; sudo mkdir -p $MNT/boot/efi; sudo mount ${LOOP}p1 $MNT/boot/efi
sudo tar -xpf $R/work/rootfs.tar -C $MNT
find $R/work/rootfs.tar -delete
sudo cp -a $HERE/stage/overlay/. $MNT/
# per-device screen map (output names, touch controllers) -> /etc/eternalos; DEVICE=rgds for the RG DS image
sudo python3 $HERE/tools/screens_conf.py $HERE/devices/${DEVICE:-qemu}.screens.toml $MNT
docker build -q -t eternalos-splash-build -f $HERE/stage/splash/Dockerfile $HERE/stage/splash >/dev/null
docker run --rm -v "$HERE:/repo:ro" -v "$MNT:/out" eternalos-splash-build /repo/stage/splash/build.sh /repo/devices/${DEVICE:-qemu}.screens.toml /out
sudo mkdir -p $MNT/opt/azahar $MNT/home/kiosk/.local/share
sudo cp -a $R/appimage/squashfs-root/usr $MNT/opt/azahar/
sudo cp -a $R/work/home/.local/share/azahar-emu $MNT/home/kiosk/.local/share/
sudo install -m755 $HERE/stage/customize.sh $MNT/customize.sh
# rslave: unmounting these must never propagate back to the host (a shared rbind once unmounted the host's /dev/pts and cgroup)
for d in dev proc sys; do sudo mount --rbind /$d $MNT/$d; sudo mount --make-rslave $MNT/$d; done
sudo chroot $MNT /customize.sh
sudo chroot $MNT grub-install --target=x86_64-efi --efi-directory=/boot/efi --boot-directory=/boot --removable --no-nvram >/dev/null
sudo tee $MNT/boot/grub/grub.cfg >/dev/null <<G
set timeout=0
search --no-floppy --label eternalos-root --set=root
menuentry eternalos {
  linux /vmlinuz root=LABEL=eternalos-root ro quiet loglevel=3 console=ttyS0 video=Virtual-2:640x480e drm_kms_helper.fbdev_emulation=0 vt.global_cursor_default=0 fsck.mode=skip
  initrd /initrd.img
}
G
sudo chroot $MNT bash -c 'chown -R 1000:1000 /home/kiosk; rm /customize.sh'
sudo chroot $MNT bash -c 'update-initramfs -u >/dev/null'
sudo umount -R $MNT
echo built $IMG; du -h --apparent-size $IMG; du -h $IMG
