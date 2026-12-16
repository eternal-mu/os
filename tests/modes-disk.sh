#!/bin/bash
# Build the scratch "data disk" for tests/modes.sh: the user's own DS/DSi system files + a test homebrew + panel helpers (the image carries modes/ and melonDS), as an
# ext4 image the VM gets as a second virtio disk (read-only). Everything lands under $ETERNALOS_WORK/ds-vm (outside every repo, mode 700);
# nothing is copied into the repo, a share or the VM image. Input: DS_FILES
# (default ~/eternalos/private-src/ds-dsi) holding the user's own BIOS7/9, firmware, DSi BIOS7i/9i, firmware, NAND.
# The disk must sit under a colima mount ($ETERNALOS_WORK), so ETERNALOS_WORK here is the real work dir; the VM's sockets live in $ETERNALOS_WORK/ds-vm.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); source "$HERE/host/mac/env.sh"
V=${DS_VM:-$ETERNALOS_WORK/ds-vm}; T=$V/data-tree; DS_FILES=${DS_FILES:-$HOME/eternalos/private-src/ds-dsi}
mkdir -p $V; chmod 700 $V; mkdir -p $T; find "${T:?}" -mindepth 1 -delete; mkdir -p $T/system/ds $T/system/dsi $T/games
if [ -d "$DS_FILES" ]; then   # role names the installer will use; the sources are the user's own files
  cp "$DS_FILES/biosnds9.bin" $T/system/ds/bios9.bin; cp "$DS_FILES/biosnds7.bin" $T/system/ds/bios7.bin; cp "$DS_FILES/dsfirmware.bin" $T/system/ds/firmware.bin
  cp "$DS_FILES/biosdsi9.bin" $T/system/dsi/bios9i.bin; cp "$DS_FILES/biosdsi7.bin" $T/system/dsi/bios7i.bin
  cp "$DS_FILES/dsifirmware.bin" $T/system/dsi/firmware.bin; cp "$DS_FILES/dsinand.bin" $T/system/dsi/nand.bin
fi
# The 3DS home's files (optional homes: the 3DS is on only while the card holds a valid HOME package in 3ds/firmware and 3ds/sysdata/aes_keys.txt, sysbridge/firstboot.py).
# The VM image's data partition already has the 3DS system installed; this is the card copy that keeps the 3DS home enabled. One real package, the user's own.
P3=${PRIV3DS:-$HOME/eternalos/private-src/mnt/build/eternalos/private}
if [ -f "$P3/fixes/sysdata/aes_keys.txt" ]; then
  C=$(find "$P3/america" -name '*.cia' -size +64k -print0 | xargs -0 ls -Sr | head -1)
  mkdir -p $T/system/3ds/firmware $T/system/3ds/sysdata; cp "$C" $T/system/3ds/firmware/; cp "$P3/fixes/sysdata/aes_keys.txt" $T/system/3ds/sysdata/
fi
mkdir -p $T/tests-guest; cp $HERE/tests/guest/panelstat.py $HERE/tests/guest/swayfs.py $HERE/tests/guest/logostat.py $HERE/tests/guest/switchwatch.sh $HERE/tests/guest/melonfps.py $T/tests-guest/; cp $HERE/tests/guest/modes-files.sh $T/; mkdir -p $T/repo/modes $T/repo/bin; cp -R $HERE/modes/. $T/repo/modes/; cp $HERE/stage/overlay/usr/local/bin/eternalos-azahar $T/repo/bin/; cp $HERE/profiles/qemu-vm.json $T/repo/device.json; cp -R $HERE/sysbridge $T/repo/sysbridge; find $T/repo/sysbridge -name __pycache__ -type d -prune -exec find {} -delete \;; python3 $HERE/tests/guest/mkhomebrew.py $T/games/loop.nds
# the working tree's modes/ and (when TRANSITION_BIN is set or built) the transition overlay: tests/mode-transition.sh installs them over the image's copy
mkdir -p $T/payload; cp -R $HERE/modes $T/payload/modes; find $T/payload -name __pycache__ -type d -prune -exec find {} -delete \;
TB=${TRANSITION_BIN:-$ETERNALOS_WORK/trans-out/usr/local/bin/eternalos-transition}; [ -f "$TB" ] && cp "$TB" $T/payload/
rm -f $V/data.img
if [ "$(uname)" = Linux ]; then
  exec mke2fs -q -t ext4 -d "$T" -L dsdata "$V/data.img" 700M
fi
docker run --rm -v $V:/d eternalos-tools bash -c 'mke2fs -q -t ext4 -d /d/data-tree -L dsdata /d/data.img 700M && echo disk ok'
