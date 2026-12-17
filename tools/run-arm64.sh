#!/bin/bash
# Boot the arm64 test disk (image/assemble-disk.sh, qemu-arm64 boot piece) under qemu-system-aarch64 (hvf on a Mac, kvm on arm64
# Linux). Same interface as run.sh: --headless --shot out.png | --keep | --two-screens | --persist. Two virtio-gpu heads
# (Virtual-1 top, Virtual-2 bottom), multitouch on head 1 (bottom panel), tablet on head 0 (the top panel's controller).
# No GL on this host path: the guest renders with llvmpipe, so HOME is slower than on the x86 virgl VM.
#   R=<run dir (sockets, vars)> DISK=<disk-qemu-arm64.qcow2> [QEMU_EXTRA='extra qemu args, e.g. a second -drive'] tools/run-arm64.sh --headless --keep --two-screens
set -euo pipefail
R=${R:-$HOME/.cache/eternalos-run}; HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); mkdir -p "$R"
DISK=${DISK:-$HOME/.cache/eternalos-build-vm/out/disk-qemu-arm64.qcow2}
SHOT=; WAIT=6; KEEP=0; SNAP=on; TWO=0
while [ $# -gt 0 ]; do case $1 in --headless) ;; --shot) SHOT=$2; shift;; --wait) WAIT=$2; shift;; --keep) KEEP=1;; --persist) SNAP=off;; --two-screens) TWO=1;; esac; shift; done
ACC=tcg; case "$(uname -s)" in Darwin) ACC=hvf;; Linux) [ -w /dev/kvm ] && ACC=kvm;; esac
for d in /opt/homebrew/share/qemu /usr/share/qemu /usr/share/AAVMF; do
  for c in edk2-aarch64-code.fd AAVMF_CODE.fd; do [ -f $d/$c ] && CODE=$d/$c; done; for v in edk2-arm-vars.fd AAVMF_VARS.fd; do [ -f $d/$v ] && VARS=$d/$v; done; done
cp "$VARS" "$R/vars.fd"; SOCK=$R/qmp.sock; rm -f "$SOCK" "$R/ser.sock"
if [ $TWO = 1 ]; then
  DISP=(-device virtio-gpu-pci,id=gpu0,max_outputs=2,xres=640,yres=480
        -device virtio-keyboard-pci -device virtio-tablet-pci,id=touchtop,display=gpu0,head=0
        -device virtio-multitouch-pci,id=touchbot,display=gpu0,head=1)
else DISP=(-device virtio-gpu-pci,xres=640,yres=480 -device virtio-keyboard-pci -device virtio-tablet-pci); fi
qemu-system-aarch64 -machine virt,gic-version=3 -accel $ACC -cpu host -smp ${CPUS:-4} -m ${MEM:-4096} -name eternalos-arm64 \
  -drive if=pflash,format=raw,readonly=on,file="$CODE" -drive if=pflash,format=raw,file="$R/vars.fd" \
  -drive file="$DISK",if=virtio,format=${DISK_FORMAT:-qcow2},snapshot=$SNAP \
  "${DISP[@]}" ${QEMU_EXTRA:-} -display none -nic none \
  -serial unix:$R/ser.sock,server=on,wait=off -qmp unix:$SOCK,server=on,wait=off -daemonize -pidfile $R/qemu.pid
T0=$(date +%s.%N)
read BT GUESTUP < <(python3 $HERE/boottime.py $R/ser.sock $T0 ${BOOT_TIMEOUT:-180}) || { echo "no HOME frame"; [ $KEEP = 1 ] || kill $(cat $R/qemu.pid); exit 1; }
echo "power-on to first HOME frame: ${BT}s (guest uptime ${GUESTUP}s; includes UEFI)"
if [ -n "$SHOT" ]; then
  sleep "$WAIT"; rc=0; python3 $HERE/guestshot.py $R/ser.sock "$SHOT" || rc=$?
  python3 $HERE/qmp.py $SOCK cmd '{"name":"quit"}' >/dev/null || true; exit $rc
fi
