#!/bin/bash
# Boot the eternalos image under QEMU/KVM (virtio-gpu GL, no audio, no window).
#   run.sh --headless --shot out.png [--wait SECS]   cold boot, wait, screenshot HOME, power off
#   run.sh --headless --keep                          boot, leave running with QMP at $R/qmp.sock (drive with tools/qmp.py)
#   run.sh --two-screens ...                          two virtio-gpu heads (Virtual-1 top, Virtual-2 bottom), a multitouch device on
#                                                     head 1 (id touchbot) and a tablet on head 0 (id touchtop) as the top panel's touch
set -euo pipefail
[ "$(uname)" = Darwin ] && exec "$(cd "$(dirname "$0")" && pwd)/host/mac/run.sh" "$@"   # macOS: arm64 guest under HVF
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
SHOT=; WAIT=6; KEEP=0; SNAP=on; TWO=0
while [ $# -gt 0 ]; do case $1 in --headless) ;; --shot) SHOT=$2; shift;; --wait) WAIT=$2; shift;; --keep) KEEP=1;; --persist) SNAP=off;; --two-screens) TWO=1;; esac; shift; done
cp /usr/share/OVMF/OVMF_VARS_4M.fd $R/out/vars.fd
SOCK=$R/qmp.sock; rm -f $SOCK
IMG=${IMG:-$R/out/eternalos.img}
RN=${RENDERNODE:-/dev/dri/renderD128}
if [ "$TWO" = 1 ]; then
  # Same two software heads as the Mac guest, inspectable via QMP.
  display=(-device virtio-vga,id=gpu0,max_outputs=2,xres=640,yres=480 -display none
           -device virtio-tablet-pci,id=touchtop,display=gpu0,head=0
           -device virtio-multitouch-pci,id=touchbot,display=gpu0,head=1)
else
  display=(-device virtio-vga-gl,id=gpu0,max_outputs=1,xres=640,yres=480
           -display egl-headless,rendernode="$RN" -device virtio-tablet-pci)
fi
qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 4 -m 4096 -name eternalos \
  -drive if=pflash,format=raw,readonly=on,file=/usr/share/OVMF/OVMF_CODE_4M.fd \
  -drive if=pflash,format=raw,file=$R/out/vars.fd \
  -drive file=$IMG,if=virtio,format=raw,snapshot=$SNAP \
  "${display[@]}" ${QEMU_EXTRA:-} -device virtio-keyboard-pci -nic none \
  -serial unix:$R/ser.sock,server=on,wait=off -qmp unix:$SOCK,server=on,wait=off -daemonize -pidfile $R/qemu.pid
T0=$(date +%s.%N)
read BT GUESTUP < <(python3 $HERE/tools/boottime.py $R/ser.sock $T0 ${BOOT_TIMEOUT:-120}) || { echo "no HOME frame"; [ $KEEP = 1 ] || kill $(cat $R/qemu.pid); exit 1; }
echo "power-on to first HOME frame: ${BT}s (guest uptime ${GUESTUP}s; includes OVMF)"
if [ -n "$SHOT" ]; then
  sleep "$WAIT"; rc=0; python3 $HERE/tools/guestshot.py $R/ser.sock "$SHOT" || rc=$?
  python3 $HERE/tools/qmp.py $SOCK cmd '{"name":"quit"}' >/dev/null || true
  for _ in $(seq 1 50); do pgrep -x -F $R/qemu.pid >/dev/null 2>&1 || break; sleep 0.2; done
  exit $rc
elif [ $KEEP = 0 ]; then echo "running, pid $(cat $R/qemu.pid), QMP $SOCK, serial $R/ser.sock"; fi
