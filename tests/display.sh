#!/bin/bash
# Item 4 headless check (Linux -> 3DS direction; see the notes at the bottom for what needs the real UI/hardware).
# The Linux volume / mute / brightness are the one source of truth: Azahar polls them from sysbridge and logs what it applied.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
LOG=/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt
alog() { gx -t 40 "grep -a '$1' $LOG | tail -1" | tail -1 | tr -d '\r'; }
vm_up; sleep 8
bridge '{"id":1,"cmd":"settings.set","key":"audio.volume","value":35}' >/dev/null; sleep 5
L=$(alog 'volume follows Linux'); echo "$L" | tail -1
check "volume 35% reaches the 3DS volume (HID slider / audio gain)" 'echo "$L" | grep -q "volume follows Linux: 35%"'
bridge '{"id":2,"cmd":"settings.set","key":"audio.mute","value":true}' >/dev/null; sleep 5
L=$(alog 'volume follows Linux'); echo "$L" | tail -1
check "mute reaches the 3DS (volume 0)" 'echo "$L" | grep -q "volume follows Linux: 0% (muted)"'
bridge '{"id":3,"cmd":"settings.set","key":"audio.mute","value":false}' >/dev/null; sleep 5
L=$(alog 'volume follows Linux'); echo "$L" | tail -1
check "unmute restores the volume" 'echo "$L" | grep -q "volume follows Linux: 35%"'
bridge '{"id":4,"cmd":"settings.set","key":"display.brightness","value":60}' >/dev/null; sleep 5
L=$(alog 'brightness follows Linux'); echo "$L" | tail -1
check "Linux brightness 60% reaches the 3DS (gsp::Lcd GetBrightness source)" 'echo "$L" | grep -q "brightness follows Linux: 60%"'
R=$(bridge '{"id":5,"cmd":"settings.get","key":"display.brightness"}'); echo "$R"
check "sysbridge keeps it as the one store" 'echo "$R" | grep -q "60"'
vm_down
[ $FAILED = 0 ] && echo "display: ALL PASS" || { echo "display: FAILURES"; exit 1; }
# Not driven headlessly: the 3DS-initiated direction (gsp::Lcd SetBrightness/SetBrightnessRaw -> display.brightness) is a few lines
# next to StoreBrightness and covered by the sysbridge settings.set tests; HOME's own brightness control has no reachable entry
# point in this firmware build under QEMU (Settings > Other Settings has no brightness page), and the volume slider is hardware.
