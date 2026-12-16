#!/bin/sh
# RG DS, file mode: NCM gadget like ROCKNIX's usbgadget, dropbear (key only), boot_ok marker. Runs as a systemd service; /run/eternalos/storage is the ROCKNIX /storage.
ST=/run/eternalos/storage
mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config
g=/sys/kernel/config/usb_gadget/eternalos; mkdir -p $g
echo 0x1d6b > $g/idVendor; echo 0x0104 > $g/idProduct
SERIAL=$(cat $ST/.cache/systemd-machine-id 2>/dev/null); [ -n "$SERIAL" ] || SERIAL=000000000000000000000000
mkdir -p $g/strings/0x409 $g/configs/c.1/strings/0x409 $g/functions/ncm.usb0
echo ROCKNIX > $g/strings/0x409/manufacturer; echo "$(tr -d '\0' < /sys/firmware/devicetree/base/model)" > $g/strings/0x409/product; echo "$SERIAL" > $g/strings/0x409/serialnumber
echo ncm > $g/configs/c.1/strings/0x409/configuration
smac=$(echo $SERIAL | cut -b 1-12)
echo 82ba1c9278b1 > $g/functions/ncm.usb0/dev_addr; echo "12$(echo $smac | cut -b 3-)" > $g/functions/ncm.usb0/host_addr
ln -sf $g/functions/ncm.usb0 $g/configs/c.1/
echo "$(ls /sys/class/udc | head -n1)" > $g/UDC
IF=$(cat $g/functions/ncm.usb0/ifname)
# qemu preflight only (eternalos.fakeusb=1): no UDC, so two virtio NICs stand in for the gadget interface (usb0) and for Wi-Fi (wlan0): the rescue listener must answer on the first and not on the second
case " $(cat /proc/cmdline) " in *" eternalos.fakeusb=1 "*) for q in 01:usb0 02:wlan0; do n=$(grep -l "52:54:00:aa:00:${q%%:*}" /sys/class/net/*/address | head -1 | cut -d/ -f5); [ -n "$n" ] && ip link set "$n" down && ip link set "$n" name "${q#*:}"; done; ip link set wlan0 up; ip address add 192.168.77.2/24 dev wlan0; IF=usb0;; esac
ip address add 169.254.170.2/16 dev $IF; ip -6 address add fe80::2/64 dev $IF scope link; ip link set $IF up
printf 'interface %s\nstart 169.254.170.1\nend 169.254.170.1\nopt subnet 255.255.0.0\nopt lease 86400\nmax_leases 1\nlease_file /dev/null\npidfile /run/udhcpd.pid\nremaining no\n' $IF > /run/udhcpd.conf
busybox udhcpd -S /run/udhcpd.conf
# ssh: root, key only, authorized_keys copied from ROCKNIX's root; host key persists in /data
mkdir -p /run/eternalos/ssh /data/ssh; chmod 700 /run/eternalos/ssh; cp $ST/.ssh/authorized_keys /run/eternalos/ssh/authorized_keys 2>/dev/null; chmod 600 /run/eternalos/ssh/authorized_keys
[ -f /data/ssh/host_ed25519 ] || dropbearkey -t ed25519 -f /data/ssh/host_ed25519 >/dev/null
# boot_ok: marker on the ROCKNIX /storage side (the one-shot flag itself was consumed by U-Boot before the kernel started)
echo "boot_ok $(date -u +%FT%TZ) uptime $(cut -d. -f1 /proc/uptime)s kernel $(uname -r)" > $ST/eternalos/boot_ok; sync
echo "ETERNALOS boot_ok" > /dev/kmsg
case " $(cat /proc/cmdline) " in *" eternalos.selftest=1 "*) /etc/eternalos/selftest.sh;; *" eternalos.selftest=wdt-hang "*|*" eternalos.selftest=wdt-panic "*) /etc/eternalos/selftest-wdt.sh;; esac
# main's eternalos-ssh.service (docs/dev.md) owns port 22 only once it is ACTIVE (its unit exists in the image but only starts after sysbridge writes /run/eternalos-ssh/env;
# 2026-12-16 the unit existed, sysbridge never wrote it, and port 22 was refused): wait up to 20 s for it, else keep our own dropbear. eternalos-rescue.service (port 2222) is separate.
if [ -e /etc/systemd/system/eternalos-ssh.service ] || [ -e /usr/lib/systemd/system/eternalos-ssh.service ]; then i=0; while [ $i -lt 20 ]; do systemctl is-active --quiet eternalos-ssh.service && exit 0; i=$((i+1)); sleep 1; done; fi
exec dropbear -F -E -s -D /run/eternalos/ssh -r /data/ssh/host_ed25519 -p 22
