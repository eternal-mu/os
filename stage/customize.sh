#!/bin/bash
# runs inside the mounted rootfs (chroot)
set -eu
useradd -m -u 1000 -s /bin/bash -G video,render,input,audio kiosk
echo eternalos > /etc/hostname
systemctl set-default graphical.target
systemctl enable kiosk.service firstframe.service eternalos-splash.service eternalos-poweroff.service eternalos-poweroff-watch.service eternalos-applets.service eternalos-games-sync.service eternalos-music-sync.service eternalos-home-layout.service eternalos-games-folders.service eternalos-zram.service
systemctl mask getty@tty1.service getty-static.service systemd-networkd.service systemd-resolved.service apt-daily.timer apt-daily-upgrade.timer e2scrub_all.timer fstrim.timer systemd-timesyncd.service
passwd -d root
kiosk_home=/home/kiosk
mkdir -p $kiosk_home/.local/share
