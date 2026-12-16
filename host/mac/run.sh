#!/bin/bash
# macOS (Apple silicon) twin of ../../run.sh: arm64 guest under QEMU + HVF, UEFI, no GPU passthrough (guest renders with Mesa llvmpipe).
#   run.sh --headless --shot out.png [--wait SECS]   cold boot, wait, screenshot HOME, power off
#   run.sh --two-screens ...                          two virtio-gpu heads (Virtual-1 top, Virtual-2 bottom, 640x480), as on the RG DS; the image needs
#                                                     the sway session (devices/qemu.screens.toml), which host/mac/build.sh now bakes in
#   run.sh --headless --keep                          boot, leave running with QMP at $R/qmp.sock (drive with tools/qmp.py)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); TOOLS=$HERE/../../tools; source "$HERE/env.sh"
SHOT=; WAIT=6; KEEP=0; SNAP=on; TWO=0
while [ $# -gt 0 ]; do case $1 in --headless) ;; --shot) SHOT=$2; shift;; --wait) WAIT=$2; shift;; --keep) KEEP=1;; --persist) SNAP=off;; --two-screens) TWO=1;; esac; shift; done
FW=$(brew --prefix qemu)/share/qemu
[ -f $R/out/vars.fd ] && [ -n "${KEEP_VARS:-}" ] || { rm -f $R/out/vars.fd; truncate -s 64M $R/out/vars.fd; }
SOCK=$R/qmp.sock; rm -f $SOCK $R/ser.sock $R/serial.log   # serial.log: everything the guest wrote to its console (a hung guest keeps its last words)
if [ $TWO = 1 ]; then
  DISP=(-device virtio-gpu-pci,id=gpu0,max_outputs=2,xres=640,yres=480 -device virtio-keyboard-pci
        -device virtio-tablet-pci,id=touchtop,display=gpu0,head=0 -device virtio-multitouch-pci,id=touchbot,display=gpu0,head=1)
else
  DISP=(-device virtio-gpu-pci,id=gpu0,max_outputs=1,xres=640,yres=480 -device virtio-keyboard-pci -device virtio-tablet-pci)
fi
qemu-system-aarch64 -machine virt,highmem=on -accel hvf -cpu host -smp 4 -m ${VM_MEM:-4096} -name eternalos \
  -drive if=pflash,format=raw,readonly=on,file=$FW/edk2-aarch64-code.fd \
  -drive if=pflash,format=raw,file=$R/out/vars.fd \
  -drive file=$R/out/eternalos.img,if=none,id=hd0,format=raw,snapshot=$SNAP -device virtio-blk-pci,drive=hd0 \
  "${DISP[@]}" ${QEMU_EXTRA:-} -display none -nic none \
  -chardev socket,id=ser0,path=$R/ser.sock,server=on,wait=off,logfile=$R/serial.log -serial chardev:ser0 -qmp unix:$SOCK,server=on,wait=off -daemonize -pidfile $R/qemu.pid
T0=$(python3 -c 'import time; print(f"{time.time():.3f}")'); echo $T0 > $R/t0
read BT GUESTUP < <(python3 $TOOLS/boottime.py $R/ser.sock $T0 ${BOOT_TIMEOUT:-180}) || { echo "no HOME frame"; [ $KEEP = 1 ] || kill $(cat $R/qemu.pid); exit 1; }
echo "power-on to first HOME frame: ${BT}s (guest uptime ${GUESTUP}s; includes UEFI)"
if [ -n "$SHOT" ]; then
  sleep "$WAIT"; rc=0; python3 $TOOLS/guestshot.py $R/ser.sock "$SHOT" || rc=$?
  python3 $TOOLS/qmp.py $SOCK cmd '{"name":"quit"}' >/dev/null || true
  for _ in $(seq 1 50); do kill -0 "$(cat $R/qemu.pid)" 2>/dev/null || break; sleep 0.2; done
  exit $rc
elif [ $KEEP = 0 ]; then echo "running, pid $(cat $R/qemu.pid), QMP $SOCK, serial $R/ser.sock"; fi
