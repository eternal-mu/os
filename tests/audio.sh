#!/bin/bash
# Audio routing + mic check. QEMU gets a virtual sound card (intel-hda duplex on a silent audiodev: no real speaker is ever driven);
# the guest gets a test jack (uinput switch, tests/guest/jack.py) and a loopback card (snd-aloop) carrying a 1 kHz tone as the "mic".
#   speaker/headphone route flips both ways and the per-output volume is kept; Azahar sees the jack (DSP headphone status);
#   Azahar's 3DS mic input (selftest hook ETERNALOS_MIC_SELFTEST, same backend a game's MIC service uses) records the tone,
#   and records silence when audio.mic is off.
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
export QEMU_EXTRA="${QEMU_EXTRA:--audiodev none,id=snd0 -device intel-hda -device hda-duplex,audiodev=snd0}"
LOG=/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt
alog() { gx -t 40 "grep -a '$1' $LOG | tail -1" | tail -1 | tr -d '\r'; }
# Azahar's HLE poll runs on emulated time, which is slow under software rendering: wait up to ~100 s for a log line
await() { local i L; for i in $(seq 25); do L=$(alog "$1"); [ -n "$L" ] && break; sleep 4; done; echo "$L"; }
st() { bridge '{"id":1,"cmd":"audio.status"}' | tail -1; }
sv() { bridge "{\"id\":2,\"cmd\":\"settings.set\",\"key\":\"$1\",\"value\":$2}" >/dev/null; }
amx() { gx "amixer -c Intel sget $1" | grep -o '\[[0-9]*%\]' | head -1 | tr -d '[]%'; }
jack() { gx "echo $1 > /run/jack-state" >/dev/null; sleep 2; }
vm_up; sleep 8
gx 'modprobe snd-aloop; modprobe uinput; grep -c "\[" /proc/asound/cards' | tail -1
gx '[ -f /run/jack.pid ] && kill $(cat /run/jack.pid) 2>/dev/null; echo 0 > /run/jack-state; (setsid nohup /opt/eternalos/tests/jack.py >/tmp/jack.log 2>&1 &); sleep 1; systemctl restart sysbridge; sleep 3' >/dev/null
sleep 2
R1=$(st); echo "$R1"
check "speaker route at start (jack out)" 'echo "$R1" | grep -q "\"output\": \"speaker\"" && [ "$(amx Master)" = 80 ]'
sv audio.volume 70; sleep 1
check "volume 70 reaches the sound card (PCM)" '[ "$(amx PCM)" = 70 ]'
jack 1; R2=$(st); echo "$R2"
check "headphones in: output flips to headphones, route command ran" 'echo "$R2" | grep -q "\"jack\": true" && echo "$R2" | grep -q "\"output\": \"headphones\"" && [ "$(amx Master)" -ge 38 ] && [ "$(amx Master)" -le 42 ]'
check "headphones start at their own volume (30), speaker 70 kept" '[ "$(amx PCM)" = 30 ] && echo "$R2" | grep -q "\"speaker\": 70"'
sv audio.volume 20; sleep 1
jack 0; R3=$(st); echo "$R3"
check "headphones out: back to speakers at 70" 'echo "$R3" | grep -q "\"output\": \"speaker\"" && [ "$(amx Master)" = 80 ] && [ "$(amx PCM)" = 70 ]'
jack 1
check "headphones back in: their 20 is kept" '[ "$(amx PCM)" = 20 ]'
EV=$(bridge '{"id":3,"cmd":"audio.events","since":0}' | tail -1); echo "$EV" | cut -c1-200
check "events report jack changes" 'echo "$EV" | grep -q "\"type\": \"jack\"" && echo "$EV" | grep -q "\"type\": \"output\""'
L=$(await 'headphones follow Linux jack')
check "3DS side sees the jack (DSP GetHeadphoneStatus source)" 'echo "$L" | grep -q "plugged"'
jack 0
# --- mic on: Azahar's real mic input records the 1 kHz tone
sv audio.mic true
gx -t 90 '/opt/eternalos/tests/mic-setup.sh 1' >/dev/null; sleep 5
M=$(await 'mic selftest: samples'); echo "$M"
check "mic on: 3DS mic path records the 1 kHz tone" 'echo "$M" | python3 -c "import re,sys; m=re.search(r\"samples=(\d+) rms=(\d+) freq=(\d+)\", sys.stdin.read()); sys.exit(0 if m and int(m[1])>16000 and int(m[2])>3000 and 900<int(m[3])<1100 else 1)"'
# --- mic off: games get silence, no error
sv audio.mic false
gx -t 90 '/opt/eternalos/tests/mic-setup.sh 1' >/dev/null; sleep 5
M=$(await 'mic selftest: samples'); echo "$M"; alog 'mic follows Linux'
check "mic off: 3DS mic path gives silence (no error)" 'echo "$M" | python3 -c "import re,sys; m=re.search(r\"samples=(\d+) rms=(\d+)\", sys.stdin.read()); sys.exit(0 if m and int(m[2])==0 else 1)"'
vm_down
[ $FAILED = 0 ] && echo "audio: ALL PASS" || { echo "audio: FAILURES"; exit 1; }
# Needs the real RG DS: the physical jack switch and its ALSA/ROCKNIX mixer controls (profile audio.route), the device mic source name.
