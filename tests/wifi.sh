#!/bin/bash
# Item 1 headless check: real Wi-Fi (mac80211_hwsim + hostapd) driven through the 3DS System Settings UI.
# Boots the VM, then asserts sysbridge/NetworkManager state, Azahar's log and status-bar pixels. Screenshots -> $R/shots.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
vm_up; fixture_up; sleep 25
R1=$(bridge '{"id":1,"cmd":"wifi.scan","fresh":true}')
check "sysbridge scan lists the 4 real networks (incl. WPA3)" '[ "$(echo "$R1" | jq_ "len(d[\"result\"][\"networks\"])")" = 4 ]'
check "status: radio on, not linked" '[ "$(bridge "{\"id\":2,\"cmd\":\"wifi.status\"}" | jq_ "(d[\"result\"][\"enabled\"], d[\"result\"][\"linked\"])")" = "(True, False)" ]'
shot0=$(TAPWAIT=1 tapseq st-before >/dev/null; pill st-before)
check "status bar idle before any connection" '[ "$shot0" = idle ]'

nav_search_ap; sleep 4
check "Azahar ScanAPs: 3 networks (WPA3 hidden)" 'aclog 60 | grep -q "ScanAPs size=1300 -> 3 access points"'
TAPWAIT=5 tapseq wifi-pick tap 591 566 >/dev/null            # DUO-CAFE (open)
TAPWAIT=12 tapseq wifi-ok tap 770 744 >/dev/null              # "save as Connection 1?" -> OK
check "Settings save created NM profile eternalos-slot1" 'gx "nmcli -t -f NAME con show" | grep -q "^eternalos-slot1"'
check "joined DUO-CAFE on Linux" '[ "$(bridge "{\"id\":3,\"cmd\":\"wifi.status\"}" | jq_ "d[\"result\"][\"ssid\"]")" = DUO-CAFE ]'
check "status bar shows Internet pill" '[ "$(pill wifi-ok)" = internet ]'
TAPWAIT=20 tapseq wifi-test tap 640 744 >/dev/null          # OK -> connection test
check "3DS connection test reports success (top-screen icons turn blue)" '[ "$(blue wifi-test 413 259)" = blue ]'

# wrong password (WPA2), then the right one, WPA3, rfkill: sysbridge API as Settings would call it
E=$(bridge '{"id":4,"cmd":"wifi.slot_set","slot":2,"ssid":"DUO-LOCKED","security":"wpa2","passphrase":"not-the-password"}'); 
E=$(bridge '{"id":5,"cmd":"wifi.connect","slot":2}')
check "wrong password -> bad_password" '[ "$(echo "$E" | jq_ "d[\"error\"]")" = bad_password ]'
bridge '{"id":6,"cmd":"wifi.slot_set","slot":3,"ssid":"DUO-HOME","security":"wpa2","passphrase":"eternalos-home-pw"}' >/dev/null
bridge '{"id":7,"cmd":"wifi.connect","slot":3}' >/dev/null
check "right WPA2 password joins DUO-HOME (DHCP lease, default route via the AP)" '[ "$(bridge "{\"id\":8,\"cmd\":\"wifi.status\"}" | jq_ "d[\"result\"][\"ssid\"]")" = DUO-HOME ] && gx "ip -c=never -4 route show default" | grep -q "via 10.10.1.1"'
check "WPA3 slot refused (not representable in 3DS settings)" '[ "$(bridge "{\"id\":9,\"cmd\":\"wifi.slot_set\",\"slot\":1,\"ssid\":\"DUO-SAE\",\"security\":\"wpa3\",\"passphrase\":\"x\"}" | jq_ "d[\"error\"]")" = unsupported ]'
bridge '{"id":10,"cmd":"wifi.enable","enabled":false}' >/dev/null; TAPWAIT=3 tapseq st-off >/dev/null
RF=$(gx "rfkill -n -o ID,SOFT" | tr -s ' \r' ' ' | tr '\n' ,)
check "rfkill blocks only the station radio (AP radios keep beaconing)" 'echo "$RF" | grep -q "0 blocked" && ! echo "$RF" | grep -q "[1-4] blocked"'
check "status bar idle with radio off" '[ "$(pill st-off)" = idle ]'
bridge '{"id":11,"cmd":"wifi.enable","enabled":true}' >/dev/null; sleep 20; TAPWAIT=1 tapseq st-on >/dev/null
check "radio back on re-joins and the pill returns" '[ "$(pill st-on)" = internet ]'
vm_down
[ $FAILED = 0 ] && echo "wifi: ALL PASS" || { echo "wifi: FAILURES"; exit 1; }
