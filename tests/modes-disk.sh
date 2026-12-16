#!/bin/bash
# Build the scratch "data disk" for tests/modes.sh: melonDS + its extra libs + the modes/ tree + the user's own DS/DSi files, as an
# ext4 image the VM gets as a second virtio disk (read-only). Everything lands under $ETERNALOS_WORK/ds-vm (outside every repo, mode 700);
# nothing is copied into the repo, a share or the VM image. Inputs: melonds/build.sh + melonds/extra-libs.sh outputs, and DS_FILES
# (default ~/eternalos/private-src/ds-dsi) holding the user's own BIOS7/9, firmware, DSi BIOS7i/9i, firmware, NAND.
# The disk must sit under a colima mount ($ETERNALOS_WORK), so ETERNALOS_WORK here is the real work dir; the VM's sockets live in $ETERNALOS_WORK/ds-vm.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); source "$HERE/host/mac/env.sh"
V=$ETERNALOS_WORK/ds-vm; T=$V/data-tree; DS_FILES=${DS_FILES:-$HOME/eternalos/private-src/ds-dsi}
mkdir -p $V; chmod 700 $V; mkdir -p $T; find "${T:?}" -mindepth 1 -delete; mkdir -p $T/files/ds $T/files/dsi $T/melonds $T/games
cp $ETERNALOS_WORK/melonds-out/melonDS $T/melonds/; cp -R $ETERNALOS_WORK/melonds-out/libs $T/melonds/libs
mkdir -p $T/modes; tar -C $HERE/modes --exclude __pycache__ -cf - . | tar -C $T/modes -xf -
if [ -d "$DS_FILES" ]; then   # role names the installer will use; the sources are the user's own files
  cp "$DS_FILES/biosnds9.bin" $T/files/ds/bios9.bin; cp "$DS_FILES/biosnds7.bin" $T/files/ds/bios7.bin; cp "$DS_FILES/dsfirmware.bin" $T/files/ds/firmware.bin
  cp "$DS_FILES/biosdsi9.bin" $T/files/dsi/bios9i.bin; cp "$DS_FILES/biosdsi7.bin" $T/files/dsi/bios7i.bin
  cp "$DS_FILES/dsifirmware.bin" $T/files/dsi/firmware.bin; cp "$DS_FILES/dsinand.bin" $T/files/dsi/nand.bin
fi
mkdir -p $T/tests-guest; cp $HERE/tests/guest/panelstat.py $HERE/tests/guest/swayfs.py $T/tests-guest/; cp $HERE/tests/guest/modes-install.sh $T/; python3 $HERE/tests/guest/mkhomebrew.py $T/games/loop.nds
rm -f $V/data.img
docker run --rm -v $V:/d eternalos-tools bash -c 'mke2fs -q -t ext4 -d /d/data-tree -L dsdata /d/data.img 700M && echo disk ok'
