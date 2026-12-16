#!/bin/bash
# The melonDS patch's hooks in the arm64 VM (macOS, HVF): mailbox round trip, liveness beat (stops when the loop hangs), battery / lid /
# brightness / power button reaching the guest, overlay opens and closes, state save/load incl. the sleep protocol (app.poll/app.ack).
# The emulator talks to a FAKE sysbridge (tests/guest/fake-sysbridge.py), so no sysbridge branch is needed. The DS part uses only our own
# homebrew stub and FreeBIOS. The DSi part runs when the user's own DSi files are in DS_FILES (default ~/eternalos/private-src/ds-dsi): they are
# copied to the private scratch disk $ETERNALOS_WORK/hooks-vm (mode 700) and that whole directory is deleted when the test ends.
#   tests/melonds-hooks.sh [--no-dsi]     needs melonds/build.sh + melonds/extra-libs.sh done and the 3DS image ($ETERNALOS_WORK/out/eternalos.img)
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
V=$ETERNALOS_WORK/hooks-vm; export R=$V; DS_FILES=${DS_FILES:-$HOME/eternalos/private-src/ds-dsi}; T=$V/data-tree
mkdir -p $V/out; chmod 700 $V
cleanup() { [ -n "${KEEP:-}" ] && { echo "KEEP: VM left running in $V (kill $(cat $R/qemu.pid 2>/dev/null))"; return; }; p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null; sleep 1
  find "${V:?}" -mindepth 1 -delete 2>/dev/null; rmdir "$V" 2>/dev/null; true; }   # the scratch disk may hold the user's files: always deleted
trap cleanup EXIT
echo "== unit tests"; tests/melonds/run.sh 2>&1 | tail -4 || exit 1
echo "== data disk"; mkdir -p $T/melonds $T/games $T/tests $T/system/dsi; cp $ETERNALOS_WORK/melonds-out/melonDS $T/melonds/; cp -R $ETERNALOS_WORK/melonds-out/libs $T/melonds/libs
mkdir -p $T/modes; tar -C modes --exclude __pycache__ -cf - . | tar -C $T/modes -xf -
python3 tests/guest/mkmbx.py $T/games/mbx.nds; python3 tests/guest/mkhomebrew.py $T/games/loop.nds
cp tests/guest/fake-sysbridge.py tests/guest/melonds-hooks-guest.py tests/azahar/overlay_rows.json $T/tests/
cp tests/guest/modes-files.sh $T/
if [ "$1" != --no-dsi ] && [ -d "$DS_FILES" ]; then   # role names the installer uses; the sources are the user's own files
  mkdir -p $T/system/ds; cp "$DS_FILES/biosnds9.bin" $T/system/ds/bios9.bin; cp "$DS_FILES/biosnds7.bin" $T/system/ds/bios7.bin; cp "$DS_FILES/dsfirmware.bin" $T/system/ds/firmware.bin
  cp "$DS_FILES/biosdsi9.bin" $T/system/dsi/bios9i.bin; cp "$DS_FILES/biosdsi7.bin" $T/system/dsi/bios7i.bin; cp "$DS_FILES/dsifirmware.bin" $T/system/dsi/firmware.bin; cp "$DS_FILES/dsinand.bin" $T/system/dsi/nand.bin
fi
docker run --rm -v $V:/d eternalos-tools bash -c 'mke2fs -q -t ext4 -d /d/data-tree -L dsdata /d/data.img 700M && echo disk ok' || exit 1
/bin/cp -c $ETERNALOS_WORK/out/eternalos.img $V/out/eternalos.img
export QEMU_EXTRA="-drive file=$V/data.img,if=none,id=hd1,format=raw,readonly=on -device virtio-blk-pci,drive=hd1"
host/mac/run.sh --headless --keep --two-screens | tail -1
gx() { python3 tools/gx.py "$@"; }
gx 'mkdir -p /mnt/dsdata /opt/eternalos/tests && mount -o ro /dev/disk/by-label/dsdata /mnt/dsdata && /mnt/dsdata/modes-files.sh && cp /mnt/dsdata/tests/* /opt/eternalos/tests/' | tail -1
[ -n "${SETUP_ONLY:-}" ] && { echo "setup only: VM up, R=$R"; exit 0; }
gx -t 900 'python3 /opt/eternalos/tests/melonds-hooks-guest.py; echo "exit=$?"; grep -iE "EternalOS" /storage/eternalos/log/melonds.log | head -5' | tee $V/run.log | grep -vE '^\s*$'
grep -q '^exit=0' $V/run.log && echo "melonds-hooks: ALL PASS" || { echo "melonds-hooks: FAILURES"; cp $V/run.log /tmp/melonds-hooks-last.log; exit 1; }
