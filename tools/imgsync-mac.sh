#!/bin/bash
# macOS twin of imgsync.sh: layer the repo's sysbridge/, ota/, tools/ota-make-release, tests/guest/, the launcher and (optionally) an Azahar binary
# onto an existing arm64 image IN PLACE. The write happens in the colima VM (privileged eternalos-tools container, loop mount); nothing is mounted on the Mac.
#   tools/imgsync-mac.sh IMG [AZAHAR_BIN]     IMG and AZAHAR_BIN must sit under $ETERNALOS_WORK (the colima mount, default ~/eternalos/work)
# Does not touch /home/kiosk (the primed HOME state) except to add the empty install marker an older image lacks (sysbridge/firstboot.py INSTALL_MARKER; HOME must be installed). Files are root-owned, modes copied from the repo.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); W=${ETERNALOS_WORK:-$HOME/eternalos/work}
IMG=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); AZ=${2:-}
case $IMG in $W/*) ;; *) echo "IMG must be under $W"; exit 2;; esac
OFF=$(( (200 + 1) * 1048576 ))   # root partition = after the 1 MiB gap + 200 MiB ESP (host/mac/mkimage.sh)
S=$W/imgsync-stage; mkdir -p $S; find "${S:?}" -mindepth 1 -delete
mkdir -p $S/opt/eternalos/tests $S/opt/eternalos/tools
cp -R $HERE/sysbridge $S/opt/eternalos/sysbridge; cp -R $HERE/ota $S/opt/eternalos/ota; cp -R $HERE/saves $S/opt/eternalos/saves; cp -R $HERE/music $S/opt/eternalos/music; cp -R $HERE/themes $S/opt/eternalos/themes; cp $HERE/tools/ota-make-release $S/opt/eternalos/tools/
# what tools/imgsync.sh also lays down: usbbridge, games, modes (sysbridge imports modes/common), the per-device key profiles buttons.service reads (--devices /opt/eternalos/devices)
cp -R $HERE/usbbridge $S/opt/eternalos/usbbridge; cp -R $HERE/games $S/opt/eternalos/games; mkdir -p $S/opt/eternalos/modes $S/opt/eternalos/devices
(cd $HERE/modes && tar --exclude=tests --exclude=__pycache__ -cf - .) | tar -xf - -C $S/opt/eternalos/modes
(cd $HERE/devices && for f in */buttons.toml; do mkdir -p "$S/opt/eternalos/devices/$(dirname "$f")"; cp "$f" "$S/opt/eternalos/devices/$f"; done)
mkdir -p $S/usr/local/bin; ln -sfn /opt/eternalos/modes/eternalos-mode $S/usr/local/bin/eternalos-mode
cp -R $HERE/tests/guest/. $S/opt/eternalos/tests/ 2>/dev/null || true
chmod +x $S/opt/eternalos/sysbridge/sysbridge.py $S/opt/eternalos/tools/* $S/opt/eternalos/tests/*.sh $S/opt/eternalos/tests/*.py 2>/dev/null || true  # as imgsync.sh does
chmod +x $S/opt/eternalos/sysbridge/buttons.py $S/opt/eternalos/modes/eternalos-mode 2>/dev/null || true
find $S -name __pycache__ -type d | while read -r d; do find "${d:?}" -mindepth 1 -delete; rmdir "$d"; done
mkdir -p $S/usr/local/bin; cp $HERE/stage/overlay/usr/local/bin/eternalos-azahar $S/usr/local/bin/; chmod +x $S/usr/local/bin/eternalos-azahar   # the launcher (test-only boot-file knob)
[ -z "$AZ" ] || { mkdir -p $S/opt/azahar/usr/bin; cp "$AZ" $S/opt/azahar/usr/bin/azahar; }
# The kernel's ext4 does the writing (privileged container, loop mount at the partition offset). The earlier debugfs version passed e2fsck but left an
# image whose guest, after a write-heavy session and a reboot, hit "freeing already freed block" and dropped to emergency mode.
# The image is built without a journal (flash wear, build.sh). In the VM that breaks System Update's reboots: a reboot within ~30 s of boot
# (the broken-slot loop, an error screen's restart) left block bitmaps stale, fsck at the next boot failed and the guest dropped to emergency mode
# (pristine image too: 2 reboots were enough; with a 32 MiB journal 6 of 6 were clean). So this test image gets a journal. Idempotent.
docker run --rm --privileged -v $W:/w eternalos-tools sh -c '
  set -e; mkdir -p /m
  L=$(losetup -f --show -o '$OFF' "/w/'"${IMG#$W/}"'"); dumpe2fs -h $L 2>/dev/null | grep -q "^Filesystem features:.*has_journal" || tune2fs -O has_journal -J size=32 $L >/dev/null; losetup -d $L
  mount -o loop,offset='$OFF' "/w/'"${IMG#$W/}"'" /m
  tar -C /w/imgsync-stage --owner=0 --group=0 -cf - . | tar -C /m -xpf - --no-overwrite-dir
  A=/m/home/kiosk/.local/share/azahar-emu; if [ -d $A/nand ] && [ ! -e $A/.firstboot-installed ] && ls $A/nand/*/title/00040030/*/content/*.app >/dev/null 2>&1; then : > $A/.firstboot-installed; chown 1000:1000 $A/.firstboot-installed; fi
  chroot /m systemctl enable sysbridge.service eternalos-usbd.service buttons.service >/dev/null 2>&1 || echo "imgsync-mac: could not enable the units"
  sync -f /m; umount /m; echo "imgsync-mac: copied"'
find "${S:?}" -mindepth 1 -delete
# the result must be a clean filesystem (read-only check; a non-zero exit stops us)
docker run --rm -v $W:/w eternalos-tools e2fsck -fn "/w/${IMG#$W/}?offset=$OFF" >/dev/null || { echo "imgsync-mac: e2fsck reports errors after the sync"; exit 1; }
echo "imgsync-mac done"
