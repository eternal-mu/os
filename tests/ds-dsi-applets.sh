#!/bin/bash
# The DS and DSi settings applets in the arm64 VM (macOS, HVF): each applet's selftest build runs in the patched melonDS (FreeBIOS, no Nintendo files)
# and sets every page's store keys through its own UI; the REAL sysbridge's store is checked from the outside (mailbox -> sysbridge -> store).
# Both looks run on a DS console type with FreeBIOS (the DSi console needs the user's own files: settings-app/nds/run-melonds.sh --files does that
# check by hand). Scratch disk $ETERNALOS_WORK/applets-vm (mode 700) is deleted when the test ends.
#   tests/ds-dsi-applets.sh      needs melonds/build.sh + melonds/extra-libs.sh done, docker (BlocksDS image) and an image built from THIS branch
#                                ($ETERNALOS_WORK/out/eternalos.img with sysbridge + the new schema keys)
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
V=$ETERNALOS_WORK/applets-vm; export R=$V; T=$V/data-tree
mkdir -p $V/out; chmod 700 $V
cleanup() { [ -n "${KEEP:-}" ] && { echo "KEEP: VM left running in $V (kill $(cat $R/qemu.pid 2>/dev/null))"; return; }; p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null; sleep 1
  find "${V:?}" -mindepth 1 -delete 2>/dev/null; rmdir "$V" 2>/dev/null; true; }
trap cleanup EXIT
echo "== host tests"; tests/melonds/run.sh 2>&1 | tail -3 && tests/settings-app/nds/run.sh "$V/shots" 2>&1 | grep -E 'checks|FAIL' || exit 1
echo "== build applets"; settings-app/nds/build.sh $V/nds | tail -4 || exit 1
echo "== data disk"; mkdir -p $T/melonds $T/games $T/tests; cp $ETERNALOS_WORK/melonds-out/melonDS $T/melonds/; cp -R $ETERNALOS_WORK/melonds-out/libs $T/melonds/libs
mkdir -p $T/modes; tar -C modes --exclude __pycache__ -cf - . | tar -C $T/modes -xf -
cp $V/nds/eternalos-settings-ds-selftest.nds $V/nds/eternalos-settings-dsi-selftest.nds $T/games/
cp tests/guest/ds-dsi-applets-guest.py $T/tests/
docker run --rm -v $V:/d eternalos-tools bash -c 'mke2fs -q -t ext4 -d /d/data-tree -L dsdata /d/data.img 300M && echo disk ok' || exit 1
/bin/cp -c $ETERNALOS_WORK/out/eternalos.img $V/out/eternalos.img
export QEMU_EXTRA="-drive file=$V/data.img,if=none,id=hd1,format=raw,readonly=on -device virtio-blk-pci,drive=hd1"
host/mac/run.sh --headless --keep --two-screens | tail -1
gx() { python3 tools/gx.py "$@"; }
gx 'mkdir -p /mnt/dsdata /opt/eternalos/tests /opt/melonds /storage/games && mount -o ro /dev/disk/by-label/dsdata /mnt/dsdata && cp -R /mnt/dsdata/melonds/. /opt/melonds/ && cp -R /mnt/dsdata/modes/. /opt/eternalos/modes/ && cp /mnt/dsdata/games/*.nds /storage/games/ && chown -R kiosk:kiosk /storage/games && cp /mnt/dsdata/tests/* /opt/eternalos/tests/' | tail -1
gx -t 900 'python3 /opt/eternalos/tests/ds-dsi-applets-guest.py; echo "exit=$?"; grep -iE "EternalOS" /storage/eternalos/log/melonds.log | head -5' | tee $V/run.log | grep -vE '^\s*$'
grep -q '^exit=0' $V/run.log && echo "ds-dsi-applets: ALL PASS" || { echo "ds-dsi-applets: FAILURES"; cp $V/run.log /tmp/ds-dsi-applets-last.log; exit 1; }
