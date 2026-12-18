#!/bin/bash
# Bench, from the Linux workstation (device under ROCKNIX): put a prepared set of boot pieces onto /flash/eternalos, check each by sha256 ON the device, then arm the one-shot.
#   devices/rgds/boot/morning-stage.sh DIR [real|wdt|badkernel|hang] [failsafe-seconds]      (default real 600; reboot yourself afterwards)
# DIR holds Image initrd.img devpack.sqfs kver eternalos-boot.conf boot.scr tryboot.sh dtb/rk3568-anbernic-rg-ds.dtb. Nothing is moved into place unless every piece arrived intact.
# The system image (/storage/eternalos/system-arm64.img) is not touched here. When LOCK names a lock file each call waits on it (no lingering holder).
# Test hooks: SSH (default "ssh rgds-rocknix"), FLASH (/flash), NO_REMOUNT=1, LOCK.   devices/rgds.md STATUS 2026-12-17 "Next steps".
set -eu
SRC=${1:?usage: morning-stage.sh DIR [real|wdt|badkernel|hang] [seconds]}; MODE=${2:-real}; SECS=${3:-600}
SSH=${SSH:-ssh rgds-rocknix}; FLASH=${FLASH:-/flash}; LOCK=${LOCK:-}; D=$FLASH/eternalos
case $MODE in real|wdt|badkernel|hang) ;; *) echo "unknown mode $MODE" >&2; exit 2;; esac
case $SECS in ''|*[!0-9]*) echo "seconds must be a number" >&2; exit 2;; esac
# the devpack always carries the bench layer (failsafe, usbnet, rescue): a CI or release build's own does not (2026-12-17); the source set is never rewritten
TMPD=$(mktemp -d); trap 'find "${TMPD:?}" -mindepth 1 -delete; rmdir "$TMPD"' EXIT
"$(dirname "$0")/bench-devpack.sh" "$SRC/devpack.sqfs" "$TMPD/devpack.sqfs" || { echo "no bench layer for the devpack: nothing staged" >&2; exit 1; }
PIECES="Image initrd.img devpack.sqfs kver eternalos-boot.conf boot.scr tryboot.sh dtb/rk3568-anbernic-rg-ds.dtb"
src() { if [ "$1" = devpack.sqfs ]; then echo "$TMPD/devpack.sqfs"; else echo "$SRC/$1"; fi; }
for p in $PIECES; do [ -f "$SRC/$p" ] || { echo "missing $SRC/$p" >&2; exit 1; }; done
r() { if [ -n "$LOCK" ]; then flock -w 1800 "$LOCK" $SSH "$1"; else $SSH "$1"; fi; }
RW=:; RO=:; [ -n "${NO_REMOUNT:-}" ] || { RW="mount -o remount,rw $FLASH"; RO="sync; mount -o remount,ro $FLASH"; }
cleanup() { r "cd $D && rm -f Image.new initrd.img.new devpack.sqfs.new kver.new eternalos-boot.conf.new boot.scr.new tryboot.sh.new dtb/*.new; $RO" >/dev/null 2>&1 || true; }
r "$RW; mkdir -p $D/dtb"
trap 'cleanup; find "${TMPD:?}" -mindepth 1 -delete; rmdir "$TMPD" 2>/dev/null || true' EXIT
for p in $PIECES; do cat "$(src "$p")" | r "cat > $D/$p.new"; done
for p in $PIECES; do
  want=$(sha256sum "$(src "$p")" | cut -d' ' -f1); got=$(r "sha256sum $D/$p.new" | cut -d' ' -f1)
  [ "$want" = "$got" ] || { echo "$p arrived damaged ($got, wanted $want): nothing changed" >&2; exit 1; }
  echo "ok $(echo "$want" | cut -c1-16) $p"
done
r "cd $D && for f in $PIECES; do mv \$f.new \$f; done; chmod 755 tryboot.sh; sync"
r "$RO"
r "$D/tryboot.sh $MODE $SECS"
