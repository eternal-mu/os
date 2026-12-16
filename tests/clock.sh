#!/bin/bash
# Item 3 headless check, both directions. Linux -> 3DS: the console clock follows Linux zone and wall-clock changes
# (Azahar logs "ConsoleClock rebased" with the console time it computed). 3DS -> Linux: Settings > Date & Time sets the Linux clock.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
hm() { echo "$1" | cut -d: -f1,2; }
mins() { IFS=: read h m <<<"$1"; echo $((10#$h * 60 + 10#$m)); }
near() { d=$(( $(mins "$1") - $(mins "$2") )); [ $d -lt 0 ] && d=$((-d)); [ $d -le 1 ] || [ $d -ge 1439 ]; }   # within a minute, wrapping midnight
vm_up; sleep 10
bridge '{"id":1,"cmd":"settings.set","key":"time.zone","value":"UTC"}' >/dev/null; sleep 4
bridge '{"id":2,"cmd":"settings.set","key":"time.zone","value":"Asia/Tokyo"}' >/dev/null; sleep 5
WANT=$(gx -t 30 'TZ=Asia/Tokyo date +%H:%M' | tail -1 | tr -d '\r'); GOT=$(consoleclock)
echo "zone Asia/Tokyo: linux says $WANT, console computed $GOT"
check "Linux time zone change reaches the 3DS clock (Tokyo)" '[ -n "$GOT" ] && near "$(hm $GOT)" "$WANT"'
bridge '{"id":3,"cmd":"settings.set","key":"time.zone","value":"America/Chicago"}' >/dev/null; sleep 5
WANT=$(gx -t 30 'TZ=America/Chicago date +%H:%M' | tail -1 | tr -d '\r'); GOT=$(consoleclock)
echo "zone America/Chicago: linux says $WANT, console computed $GOT"
check "...and back (Chicago, DST rules applied by Linux)" '[ -n "$GOT" ] && near "$(hm $GOT)" "$WANT"'
TNOW=$(gx -t 30 'date -u +%s' | tail -1 | tr -d '\r')
bridge "{\"id\":4,\"cmd\":\"time.set\",\"epoch\":$((TNOW + 10800))}" >/dev/null; sleep 5
WANT=$(gx -t 30 'date +%H:%M' | tail -1 | tr -d '\r'); GOT=$(consoleclock)
echo "linux clock +3 h: linux says $WANT, console computed $GOT"
check "Linux clock change (+3 h) reaches the 3DS clock" '[ -n "$GOT" ] && near "$(hm $GOT)" "$WANT"'
# 3DS -> Linux through the real Settings UI
bridge '{"id":5,"cmd":"settings.set","key":"time.zone","value":"UTC"}' >/dev/null; sleep 3
B=$(gx -t 30 'date -u +%s' | tail -1 | tr -d '\r')
nav_current_time
TAPWAIT=1 tapseq clk-up tap 569 498 tap 569 498 >/dev/null
TAPWAIT=8 tapseq clk-ok tap 810 773 >/dev/null
A=$(gx -t 30 'date -u +%s' | tail -1 | tr -d '\r'); D=$((A - B))
echo "Linux clock moved by ${D}s after setting +2 h on the 3DS"
check "Settings > Date & Time (+2 h) sets the Linux clock" '[ $D -gt 7000 ] && [ $D -lt 7400 ]'
vm_down
[ $FAILED = 0 ] && echo "clock: ALL PASS" || { echo "clock: FAILURES"; exit 1; }
