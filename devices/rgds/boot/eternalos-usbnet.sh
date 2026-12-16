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
  ip address add 10.0.2.15/24 dev "$TIF"; ip link set "$TIF" up; echo "usbnet: test net on $TIF" > /dev/kmsg;; esac
# ssh: root, key only, authorized_keys copied from ROCKNIX's root; host key persists in /data
mkdir -p /run/eternalos/ssh /data/ssh; chmod 700 /run/eternalos/ssh; cp $ST/.ssh/authorized_keys /run/eternalos/ssh/authorized_keys 2>/dev/null; chmod 600 /run/eternalos/ssh/authorized_keys
[ -f /data/ssh/host_ed25519 ] || dropbearkey -t ed25519 -f /data/ssh/host_ed25519 >/dev/null
# boot_ok: marker on the ROCKNIX /storage side (the one-shot flag itself was consumed by U-Boot before the kernel started)
echo "boot_ok $(date -u +%FT%TZ) uptime $(cut -d. -f1 /proc/uptime)s kernel $(uname -r)" > $ST/eternalos/boot_ok; sync
echo "EternalOS boot_ok" > /dev/kmsg
case " $(cat /proc/cmdline) " in *" eternalos.selftest=1 "*) /etc/eternalos/selftest.sh;; *" eternalos.selftest=wdt-hang "*|*" eternalos.selftest=wdt-panic "*) /etc/eternalos/selftest-wdt.sh;; esac
# ssh on the USB link. main's eternalos-ssh.service (sysbridge) is welcome to serve it, but "active" is not "reachable": the 2026-12-16 real try had eternalos-ssh active and
# port 22 closed on usb0 (while rescue on 2222 answered). So this script stays up as a supervisor: it checks that something LISTENS on the USB address :22 and,
# when nothing has for 20 s, starts its own key-only dropbear bound to that address (never 0.0.0.0, which would clash with a listener on another address).
# It also puts the address back if something (NetworkManager) removed it. Stays running: udhcpd and the checks live in this unit's cgroup.
USBA=${ETERNALOS_USB_ADDR:-169.254.170.2}; [ -n "${TIF:-}" ] && USBA=10.0.2.15; UIF=${TIF:-$IF}
listening() { ss -ltn 2>/dev/null | awk -v a="$USBA:22" '$4==a || $4=="0.0.0.0:22" || $4=="*:22" || $4=="[::]:22" {f=1} END{exit !f}'; }
bad=0
while :; do
  ip -4 -o addr show dev "$UIF" 2>/dev/null | grep -q " $USBA/" || { ip address add "$USBA/${ETERNALOS_USB_PLEN:-16}" dev "$UIF" 2>/dev/null; ip link set "$UIF" up 2>/dev/null; echo "usbnet: re-added $USBA on $UIF" > /dev/kmsg; }
  # the  pings ff02::1 on the link and connects to the address that ANSWERS: the kernel's EUI-64 link-local (fe80::80ba:1cff:fe92:78b1, from the gadget MAC), not our fe80::2.
  # So one key-only dropbear (v6 only, same host key and authorized_keys) on EVERY link-local address of the USB interface, started as each shows up. 2026-12-16 tries 2-3: listeners on
  # 169.254.170.2 and fe80::2 only, the gateway's SYN went to the EUI-64 address (refused, never logged) and the lease said "the ssh tunnel does not reach the device".
  for a6 in $(ip -6 -o addr show dev "$UIF" 2>/dev/null | grep " fe80:" | awk '{sub(/\/.*/,"",$4); print $4}'); do
    pf=/run/eternalos/dropbear6-$(echo "$a6" | tr -c 'a-f0-9\n' _).pid
    { [ -f "$pf" ] && kill -0 "$(cat "$pf")" 2>/dev/null; } || { dropbear -E -s -D /run/eternalos/ssh -r /data/ssh/host_ed25519 -P "$pf" -p "[$a6%$UIF]:22" 2>/dev/kmsg && echo "usbnet: ssh also on $a6%$UIF" > /dev/kmsg; }
  done
  if listening; then bad=0
  else
    bad=$((bad+1))
    if [ $bad -ge 4 ] && ! { [ -f /run/eternalos/dropbear.pid ] && kill -0 "$(cat /run/eternalos/dropbear.pid)" 2>/dev/null; }; then
      echo "usbnet: nothing listens on $USBA:22 after 20 s (ssh unit: $(systemctl is-active eternalos-ssh.service 2>&1)): own dropbear" > /dev/kmsg
      dropbear -E -s -D /run/eternalos/ssh -r /data/ssh/host_ed25519 -P /run/eternalos/dropbear.pid -p "$USBA:22" 2>/dev/kmsg
    fi
  fi
  sleep 5
done
