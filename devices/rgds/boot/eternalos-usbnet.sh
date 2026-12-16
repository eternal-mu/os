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
case " $(cat /proc/cmdline) " in *" eternalos.fakeusb=1 "*) for q in 01:usb0 02:wlan0; do n=$(grep -l "52:54:00:aa:00:${q%%:*}" /sys/class/net/*/address | head -1 | cut -d/ -f5); [ -n "$n" ] && ip link set "$n" down && ip link set "$n" name "${q#*:}"; done; ip link set wlan0 up; ip address add 192.168.77.2/24 dev wlan0; IF=usb0; ip address add 169.254.170.2/16 dev usb0; ip link set usb0 up; ip route add 10.0.2.0/24 dev usb0;; esac  # slirp connects from 10.0.2.2: a listener not bound to the device (dropbear on port 22) needs a route back
ip address add 169.254.170.2/16 dev $IF; ip -6 address add fe80::2/64 dev $IF scope link; ip link set $IF up
printf 'interface %s\nstart 169.254.170.1\nend 169.254.170.1\nopt subnet 255.255.0.0\nopt lease 86400\nmax_leases 1\nlease_file /dev/null\npidfile /run/udhcpd.pid\nremaining no\n' $IF > /run/udhcpd.conf
busybox udhcpd -S /run/udhcpd.conf
case " $(cat /proc/cmdline) " in *" eternalos.testnet=1 "*) # preflight only (qemu -M virt has no USB gadget): the first NIC at slirp's guest address; ssh below is the same dropbear path
  for n in /sys/class/net/*; do [ "$(basename "$n")" = lo ] || { TIF=$(basename "$n"); break; }; done
  ip address add 10.0.2.15/24 dev "$TIF"; ip link set "$TIF" up; echo "eternalos-usbnet: test net on $TIF" > /dev/kmsg;; esac
# ssh: root, key only, authorized_keys copied from ROCKNIX's root; host key persists in /data
mkdir -p /run/eternalos/ssh /data/ssh; chmod 700 /run/eternalos/ssh; cp $ST/.ssh/authorized_keys /run/eternalos/ssh/authorized_keys 2>/dev/null; chmod 600 /run/eternalos/ssh/authorized_keys
[ -f /data/ssh/host_ed25519 ] || dropbearkey -t ed25519 -f /data/ssh/host_ed25519 >/dev/null
# boot_ok: marker on the ROCKNIX /storage side (the one-shot flag itself was consumed by U-Boot before the kernel started)
echo "boot_ok $(date -u +%FT%TZ) uptime $(cut -d. -f1 /proc/uptime)s kernel $(uname -r)" > $ST/eternalos/boot_ok; sync
echo "ETERNALOS boot_ok" > /dev/kmsg
case " $(cat /proc/cmdline) " in *" eternalos.selftest=1 "*) /etc/eternalos/selftest.sh;; *" eternalos.selftest=wdt-hang "*|*" eternalos.selftest=wdt-panic "*) /etc/eternalos/selftest-wdt.sh;; esac
# ssh: our own dropbear on the USB link, unless main's eternalos-ssh.service is ACTIVE. The unit file existing is not enough: it has
# ConditionPathExists=/run/eternalos-ssh/env (written only by sysbridge) and no [Install], so it may never start (the 2026-12-16 wdt try had no ssh at all).
# If the unit exists, give sysbridge ~20 s to bring it up; otherwise (or when it is not active by then) serve ssh here.
if [ -e /etc/systemd/system/eternalos-ssh.service ] || [ -e /usr/lib/systemd/system/eternalos-ssh.service ]; then
  i=0; while [ $i -lt 20 ]; do systemctl is-active --quiet eternalos-ssh.service && exit 0; i=$((i+1)); sleep 1; done
  echo "eternalos-usbnet: eternalos-ssh.service not active after 20 s: dropbear on the USB link" > /dev/kmsg
fi
exec dropbear -F -E -s -D /run/eternalos/ssh -r /data/ssh/host_ed25519 -p 22
