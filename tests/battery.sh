#!/bin/bash
# Item 2 headless check: battery level/charging from a power_supply directory -> sysbridge -> Azahar status-bar icon.
# The guest kernel has no test_power module, so the fake is a directory of sysfs-style files (/run/fakebat) the profile points at.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
vm_up
gx 'mkdir -p /run/fakebat; echo 100 > /run/fakebat/capacity; echo Discharging > /run/fakebat/status; sed -i "s#/sys/class/power_supply/test_battery#/run/fakebat#" /etc/eternalos/device.json; systemctl restart sysbridge; sleep 2' >/dev/null
sleep 8
check "sysbridge reports 100% discharging" '[ "$(bridge "{\"id\":1,\"cmd\":\"power.status\"}" | jq_ "(d[\"result\"][\"percent\"], d[\"result\"][\"charging\"])")" = "(100, False)" ]'
TAPWAIT=1 tapseq bat-full >/dev/null
check "status-bar battery is full and blue (not charging)" '[ "$(hue bat-full 947 14)" = blue ]'
gx 'echo 40 > /run/fakebat/capacity; echo Charging > /run/fakebat/status' >/dev/null; sleep 6
check "sysbridge reports 40% charging" '[ "$(bridge "{\"id\":2,\"cmd\":\"power.status\"}" | jq_ "(d[\"result\"][\"percent\"], d[\"result\"][\"charging\"])")" = "(40, True)" ]'
TAPWAIT=1 tapseq bat-chg >/dev/null
check "status-bar battery turns orange (charging) when plugged in" '[ "$(hue bat-chg 947 14)" = orange ]'
gx 'echo 100 > /run/fakebat/capacity; echo Discharging > /run/fakebat/status' >/dev/null; sleep 6
TAPWAIT=1 tapseq bat-back >/dev/null
check "unplugging returns it to blue" '[ "$(hue bat-back 947 14)" = blue ]'
vm_down
[ $FAILED = 0 ] && echo "battery: ALL PASS" || { echo "battery: FAILURES"; exit 1; }
