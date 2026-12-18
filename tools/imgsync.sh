#!/bin/bash
# Layer the hookups onto the already-primed image IN PLACE (a fresh build.sh would lose the hand-primed HOME state).
#   imgsync.sh [--pkgs] [--splash] [--azahar BIN] [--ewdbd BIN] [--firstboot BIN]    --pkgs: apt-install runtime packages once (needs host network); --splash: build the splash client, overlay library and power-off logo in Docker (as build.sh does) into the image, for an image older than the power-off screen; BIN: replace /opt/azahar/usr/bin/azahar
# Always: copies stage/overlay, sysbridge/, usbbridge/, tests/guest/ into the image. Backup of the pre-hookups image: out/eternalos.base.img.
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")/.." && pwd); IMG=$R/out/eternalos.img; MNT=$R/mnt
PKGS=0; SPLASH=0; AZ=; EW=; FBIN=
while [ $# -gt 0 ]; do case $1 in --pkgs) PKGS=1;; --splash) SPLASH=1;; --azahar) AZ=$2; shift;; --ewdbd) EW=$2; shift;; --firstboot) FBIN=$2; shift;; esac; shift; done
mkdir -p $MNT
LOOP=$(sudo losetup -fP --show $IMG)
cleanup() { for d in dev proc sys; do mountpoint -q $MNT/$d && sudo umount $MNT/$d || true; done  # never -l, never recursive on host paths
  mountpoint -q $MNT && sudo umount $MNT; sudo losetup -d $LOOP; }
trap cleanup EXIT
sudo mount ${LOOP}p2 $MNT
if [ $PKGS = 1 ]; then
  for d in dev proc sys; do sudo mount --bind /$d $MNT/$d; sudo mount --make-rslave $MNT/$d; done
  sudo rm -f $MNT/etc/resolv.conf; sudo cp -L /etc/resolv.conf $MNT/etc/resolv.conf
  sudo install -m644 $HERE/image/packages.txt $MNT/tmp/image-packages.txt   # the shared image's package set (sway, cage, ...): an older image misses what the session needs
  sudo chroot $MNT bash -c 'export DEBIAN_FRONTEND=noninteractive; apt-get update -qq && apt-get install -y --no-install-recommends python3 network-manager wpasupplicant iw rfkill hostapd dnsmasq-base dropbear-bin python3-cryptography alsa-utils $(grep -v "^#" /tmp/image-packages.txt | tr "\n" " ") >/dev/null && apt-get clean && find /var/lib/apt/lists -mindepth 1 -delete'
  sudo chroot $MNT bash -c 'systemctl enable NetworkManager.service; systemctl mask ModemManager.service NetworkManager-wait-online.service hostapd.service'
  sudo bash -c ": > $MNT/etc/resolv.conf"
fi
if [ $SPLASH = 1 ]; then   # the same two lines as build.sh: Debian trixie builds the splash pieces into the image root
  docker build -q -t eternalos-splash-build -f $HERE/stage/splash/Dockerfile $HERE/stage/splash >/dev/null
  sudo docker run --rm -v "$HERE:/repo:ro" -v "$MNT:/out" eternalos-splash-build /repo/stage/splash/build.sh /repo/devices/${DEVICE:-qemu}.screens.toml /out
fi
sudo cp -a --no-preserve=ownership $HERE/stage/overlay/. $MNT/
# overlay files are owned by the build user (uid 1000 = kiosk in the guest): make system paths root-owned, 755 dirs, and
# give home/kiosk back to kiosk. (A kiosk-owned /etc made timedated refuse zone changes.)
(cd $HERE/stage/overlay && find . -mindepth 1 | grep -v '^./home/kiosk') | while read -r f; do
  sudo chown -h 0:0 "$MNT/$f"; if [ -d "$MNT/$f" ]; then sudo chmod 755 "$MNT/$f"; fi; done
sudo chown -R 1000:1000 $MNT/home/kiosk
sudo chown 0:0 $MNT/etc $MNT/home; sudo chmod 755 $MNT/etc $MNT/home
sudo mkdir -p $MNT/opt/eternalos/sysbridge $MNT/opt/eternalos/ota $MNT/opt/eternalos/tests $MNT/opt/eternalos/usbbridge $MNT/opt/eternalos/games $MNT/opt/eternalos/saves $MNT/opt/eternalos/themes
sudo find $MNT/opt/eternalos/sysbridge $MNT/opt/eternalos/ota $MNT/opt/eternalos/tests $MNT/opt/eternalos/usbbridge $MNT/opt/eternalos/games $MNT/opt/eternalos/saves $MNT/opt/eternalos/themes -mindepth 1 -delete
sudo cp -a $HERE/sysbridge/. $MNT/opt/eternalos/sysbridge/ && sudo cp -a $HERE/tests/guest/. $MNT/opt/eternalos/tests/ && sudo cp -a $HERE/ota/. $MNT/opt/eternalos/ota/ && sudo cp -a $HERE/usbbridge/. $MNT/opt/eternalos/usbbridge/ && sudo cp -a $HERE/games/. $MNT/opt/eternalos/games/ && sudo cp -a $HERE/saves/. $MNT/opt/eternalos/saves/ && sudo cp -a $HERE/themes/. $MNT/opt/eternalos/themes/
sudo mkdir -p $MNT/opt/eternalos/devices && sudo find $MNT/opt/eternalos/devices -mindepth 1 -delete
# sysbridge imports modes/common (guestcfg, othercfg, backends, ...): an image built before that has no /opt/eternalos/modes and sysbridge dies at start
sudo mkdir -p $MNT/opt/eternalos/modes && sudo find $MNT/opt/eternalos/modes -mindepth 1 -delete
(cd $HERE/modes && tar --exclude=tests --exclude=__pycache__ -cf - .) | sudo tar -xf - -C $MNT/opt/eternalos/modes --no-same-owner
sudo ln -sfn /opt/eternalos/modes/eternalos-mode $MNT/usr/local/bin/eternalos-mode
(cd $HERE/devices && for f in */buttons.toml; do sudo install -D -m644 "$f" "$MNT/opt/eternalos/devices/$f"; done)
sudo chmod +x $MNT/opt/eternalos/sysbridge/sysbridge.py $MNT/opt/eternalos/sysbridge/buttons.py; sudo chmod +x $MNT/opt/eternalos/tests/*.sh 2>/dev/null || true
sudo chroot $MNT systemctl enable sysbridge.service eternalos-usbd.service buttons.service eternalos-poweroff.service eternalos-poweroff-watch.service eternalos-splash.service >/dev/null 2>&1 || true
# the install step of first boot (docs/firstboot.md) runs the CIA tools on the user's own files
sudo mkdir -p $MNT/opt/eternalos/tools && sudo install -m755 $HERE/tools/decrypt_cia.py $HERE/tools/install_cias.py $MNT/opt/eternalos/tools/
[ -z "$FBIN" ] || sudo install -m755 "$FBIN" $MNT/opt/azahar/usr/bin/eternalos-firstboot   # firstboot/build.sh builds it
[ -z "$AZ" ] || { sudo install -m755 "$AZ" $MNT/opt/azahar/usr/bin/azahar; }
[ -z "$EW" ] || sudo $HERE/third_party/ewdb/install.sh $MNT "$EW"   # third_party/ewdb/build.sh OUT arm64|amd64 builds it
sync; echo imgsync done; df -h $MNT | tail -1
