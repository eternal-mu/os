#!/bin/bash
# Fake Wi-Fi world in the VM: mac80211_hwsim radios, APs (hostapd) + DHCP (dnsmasq) in netns "apns". phy0 stays the station.
#   wifi-fixture.sh up | down
# DUO-HOME  WPA2  pw "eternalos-home-pw"    DUO-CAFE  open    DUO-LOCKED WPA2 pw "locked-network-1"   DUO-SAE WPA3 (sae) pw "sae-only-pw-1"
set -u
D=/run/wififix
case ${1:-up} in
up)
  mkdir -p $D; modprobe mac80211_hwsim radios=5 || exit 1
  rfkill unblock wifi
  ip netns add apns 2>/dev/null
  i=0
  for spec in "DUO-HOME:wpa2:eternalos-home-pw:1" "DUO-CAFE:open:-:6" "DUO-LOCKED:wpa2:locked-network-1:11" "DUO-SAE:sae:sae-only-pw-1:3"; do
    i=$((i+1)); IFS=: read ssid sec pw ch <<<"$spec"
    iw phy phy$i set netns name apns || exit 2
    ifn=$(ip netns exec apns iw dev | awk -v p=phy#$i '$1==p{f=1} f&&$1=="Interface"{print $2; exit}')
    ip netns exec apns ip addr add 10.10.$i.1/24 dev $ifn; ip netns exec apns ip link set $ifn up
    { echo "interface=$ifn"; echo "driver=nl80211"; echo "ssid=$ssid"; echo "country_code=US"
      if [ $ch -ge 36 ]; then echo "hw_mode=a"; else echo "hw_mode=g"; fi; echo "channel=$ch"
      case $sec in wpa2) echo "wpa=2"; echo "wpa_key_mgmt=WPA-PSK"; echo "rsn_pairwise=CCMP"; echo "wpa_passphrase=$pw";;
        sae) echo "wpa=2"; echo "wpa_key_mgmt=SAE"; echo "rsn_pairwise=CCMP"; echo "ieee80211w=2"; echo "sae_password=$pw";; esac; } > $D/ap$i.conf
    ip netns exec apns hostapd -B -P $D/hostapd$i.pid $D/ap$i.conf >$D/hostapd$i.log 2>&1 || { cat $D/hostapd$i.log; exit 3; }
    ip netns exec apns dnsmasq --interface=$ifn --bind-interfaces --dhcp-range=10.10.$i.10,10.10.$i.50,12h --no-resolv --no-hosts --conf-file=/dev/null --pid-file=$D/dnsmasq$i.pid --log-facility=$D/dnsmasq$i.log
  done
  echo fixture up;;
down)
  for p in $D/*.pid; do [ -f $p ] && kill $(cat $p) 2>/dev/null; done; sleep 1
  ip netns del apns 2>/dev/null; rmmod mac80211_hwsim 2>/dev/null; find $D -mindepth 1 -delete 2>/dev/null; echo fixture down;;
esac
