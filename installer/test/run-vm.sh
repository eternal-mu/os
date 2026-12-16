#!/bin/bash
# No-device installer test: boots a throwaway QEMU/KVM guest whose kernel has a virtual USB device controller
# (dummy_hcd), runs the real loader on it and drives it with the site's own JS modules (guest-test.mjs).
# Nothing is loaded on this host: the guest kernel and its modules come from Debian (prep-kernel.sh), and the guest
# sees this host's filesystem read-only over 9p, so Node, the `usb` npm package and the checkout are the same ones.
# Usage: bash run-vm.sh            (WORK=dir for the kernel cache, default /mnt/build/eternalos-installer-test)
#        GUEST_TEST=bridge-guest.mjs bash run-vm.sh   the running-OS bridge instead (usbbridge/usbd.py, NCM + vendor function)
set -euo pipefail
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); WORK=${WORK:-/mnt/build/eternalos-installer-test}
GUEST_TEST=${GUEST_TEST:-guest-test.mjs}
mkdir -p "$WORK" "$HERE/../build"
[ -f "$WORK/vmlinuz" ] || (cd "$WORK" && bash "$HERE/prep-kernel.sh")
gcc -O2 -Wall -static -o "$HERE/../build/eternalos-loader-x86_64" "$HERE/../loader/eternalos-loader.c" -lpthread
(cd "$HERE" && [ -d node_modules/usb ] || npm ci --no-audit --no-fund >/dev/null)

# initramfs: static busybox, the modules, an init that mounts this host's / read-only and runs the test in a chroot
R=$WORK/initramfs; mkdir -p "$R"; find "$R" -mindepth 1 -delete; mkdir -p "$R"/{bin,mods,proc,sys,dev,host}
cp "$(command -v busybox)" "$R/bin/busybox"; cp "$WORK"/mods/*.ko "$R/mods/"; cp "$WORK/modorder.txt" "$R/mods/order"
NODE=$(readlink -f "$(command -v node)")
cat > "$R/init" <<INIT
#!/bin/busybox sh
/bin/busybox --install -s /bin
mount -t proc proc /proc; mount -t sysfs sysfs /sys; mount -t devtmpfs dev /dev
for m in \$(cat /mods/order); do insmod /mods/\$m || echo "insmod \$m failed"; done
mount -t 9p -o trans=virtio,version=9p2000.L,ro,msize=1048576 hostroot /host || { echo "GUEST_EXIT=98"; poweroff -f; }
mount -o bind /proc /host/proc; mount -o bind /sys /host/sys; mount -o bind /dev /host/dev; mount -t tmpfs tmpfs /host/tmp
chroot /host /bin/sh -c 'mount -t configfs configfs /sys/kernel/config; cd "$HERE" && PYTHONDONTWRITEBYTECODE=1 TEST_WORK=/tmp/eternalos-test PATH="\$(dirname $NODE)":"\$PATH" node $GUEST_TEST'
echo "GUEST_EXIT=\$?"
poweroff -f
INIT
chmod +x "$R/init"
(cd "$R" && find . | cpio -o -H newc --quiet | gzip -1 > "$WORK/initramfs.cpio.gz")

LOG=$WORK/vm.log
timeout 900 qemu-system-x86_64 -machine q35,accel=kvm -cpu host -smp 2 -m 2048 -nographic -no-reboot \
  -kernel "$WORK/vmlinuz" -initrd "$WORK/initramfs.cpio.gz" \
  -append "console=ttyS0 quiet loglevel=3 panic=-1" \
  -virtfs local,path=/,mount_tag=hostroot,security_model=none,readonly=on,multidevs=remap \
  -nic none | tee "$LOG" | grep -E --line-buffered '^(PASS|FAIL|ALL PASS|FAILED|GUEST_EXIT|insmod)' || true
if grep -q '^GUEST_EXIT=0' "$LOG" && grep -q '^ALL PASS' "$LOG"; then echo "VM TEST PASSED"; exit 0; fi
echo "VM TEST FAILED (full log: $LOG)"; exit 1
