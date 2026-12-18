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
# ssh: root, key only, authorized_keys copied from ROCKNIX's root; host key persists in /data  # the key dir is outside /run/eternalos: that dir is 0777 (kiosk writes there) and dropbear refuses keys under a group/other-writable parent
mkdir -p /run/eternalos-usbssh /data/ssh; chmod 700 /run/eternalos-usbssh; cp $ST/.ssh/authorized_keys /run/eternalos-usbssh/authorized_keys 2>/dev/null; chmod 600 /run/eternalos-usbssh/authorized_keys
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
# --- no-fork checks begin (docs/performance.md 5.3: the 5 s loop forked ip, ss, awk, grep, tr: 22 s of child CPU in 19 min on the A55). Only shell builtins and reads of /sys and /proc;
# tests/unit/test_rgds_usbnet_ssh_listeners.py runs this block against fake trees with every external tool trapped.
NETD=${ETERNALOS_SYSNET:-/sys/class/net}; PNET=${ETERNALOS_PROCNET:-/proc/net}; H4=
init_checks() { # H4: $USBA as /proc/net/tcp prints a listening address (little-endian hex), computed once
  _o=$IFS; IFS=.; set -- $USBA; IFS=$_o; H4=$(printf '%02X%02X%02X%02X' "$4" "$3" "$2" "$1")
}
has_addr() { # $USBA is a local address and $UIF exists. fib_trie has no interface names; the address is ours alone, so that is the same check as ip addr show dev
  [ -d "$NETD/$UIF" ] || return 1
  _p=
  while read -r a b c; do
    case $a in "|--") _p=$b;; /32) [ "$_p" = "$USBA" ] && [ "$b $c" = "host LOCAL" ] && return 0;; esac
  done < "$PNET/fib_trie"
  return 1
}
listening() { # something LISTENs (state 0A) on :22 (0016) at the USB address or on every address, v4 or v6
  while read -r _ l _ st _; do
    [ "$st" = 0A ] && case $l in "$H4:0016"|00000000:0016) return 0;; esac
  done < "$PNET/tcp"
  [ -r "$PNET/tcp6" ] && while read -r _ l _ st _; do
    [ "$st" = 0A ] && case $l in 00000000000000000000000000000000:0016) return 0;; esac
  done < "$PNET/tcp6"
  return 1
}
v6() { # 32 hex digits (if_inet6) -> V6 as eight groups without leading zeros (no :: compression, still a valid literal)
  _h=$1; V6=
  while [ -n "$_h" ]; do _g=${_h%"${_h#????}"}; _h=${_h#????}; _g=${_g#0}; _g=${_g#0}; _g=${_g#0}; V6=$V6${V6:+:}${_g:-0}; done
}
# the USB gateway pings ff02::1 on the link and connects to the address that ANSWERS: the kernel's EUI-64 link-local (fe80::80ba:1cff:fe92:78b1, from the gadget MAC), not our fe80::2.
# So one key-only dropbear (v6 only, same host key and authorized_keys) on EVERY link-local address of the USB interface, started as each shows up. 2026-12-16 tries 2-3: listeners on
# 169.254.170.2 and fe80::2 only, the gateway's SYN went to the EUI-64 address (refused, never logged) and the lease said "the ssh tunnel does not reach the device".
ensure_ll6_listeners() {
  while read -r a _ _ _ _ n; do
    [ "$n" = "$UIF" ] || continue
    case $a in fe80*) ;; *) continue;; esac
    pf=/run/eternalos/dropbear6-$a.pid; _pid=
    [ -f "$pf" ] && read -r _pid < "$pf"
    { [ -n "$_pid" ] && kill -0 "$_pid" 2>/dev/null; } && continue
    v6 "$a"
    dropbear -E -s -D /run/eternalos-usbssh -r /data/ssh/host_ed25519 -P "$pf" -p "[$V6%$UIF]:22" 2>/dev/kmsg && echo "usbnet: ssh also on $V6%$UIF" > /dev/kmsg
  done < "$PNET/if_inet6"
}
# --- no-fork checks end
init_checks
bad=0
while :; do
  has_addr || { ip address add "$USBA/${ETERNALOS_USB_PLEN:-16}" dev "$UIF" 2>/dev/null; ip link set "$UIF" up 2>/dev/null; echo "usbnet: re-added $USBA on $UIF" > /dev/kmsg; }
  ensure_ll6_listeners
  if listening; then bad=0
  else
    bad=$((bad+1))
    _pid=; [ -f /run/eternalos/dropbear.pid ] && read -r _pid < /run/eternalos/dropbear.pid
    if [ $bad -ge 4 ] && ! { [ -n "$_pid" ] && kill -0 "$_pid" 2>/dev/null; }; then
      echo "usbnet: nothing listens on $USBA:22 after 20 s (ssh unit: $(systemctl is-active eternalos-ssh.service 2>&1)): own dropbear" > /dev/kmsg
      dropbear -E -s -D /run/eternalos-usbssh -r /data/ssh/host_ed25519 -P /run/eternalos/dropbear.pid -p "$USBA:22" 2>/dev/kmsg
    fi
  fi
  sleep 5
done
