#!/bin/bash
# mic-setup.sh <selftest 1|0>: a 1 kHz tone plays into the loopback card (the "mic"); the default ALSA capture is the loopback's
# other end; kiosk restarts with (or without) the Azahar mic selftest hook (ETERNALOS_MIC_SELFTEST). Guest-side helper of tests/audio.sh.
# The loopback's two ends must agree on rate/channels/format/period: dsnoop pins the capture end (and lets several readers share it);
# plug on top converts whatever the 3DS mic path asks for.
cat > /etc/asound.conf <<'EOC'
pcm.lbcap { type dsnoop
  ipc_key 4711
  slave { pcm "hw:Loopback,1,0"
    rate 16360
    channels 1
    format S16_LE
    period_size 512
    buffer_size 4096 } }
pcm.!default { type asym
  playback.pcm "plughw:Intel,0"
  capture.pcm { type plug slave.pcm "lbcap" } }
EOC
if [ ! -f /tmp/tone.wav ]; then python3 - <<'PY'
import math, struct, wave
w = wave.open("/tmp/tone.wav", "wb"); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16360)
w.writeframes(b"".join(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 1000 * i / 16360))) for i in range(16360 * 90)))
PY
fi
[ -f /run/aplay.pid ] && kill $(cat /run/aplay.pid) 2>/dev/null
nohup aplay -q -D hw:Loopback,0,0 -f S16_LE -r 16360 -c 1 --period-size=512 --buffer-size=4096 /tmp/tone.wav >/tmp/aplay.log 2>&1 &
echo $! > /run/aplay.pid
mkdir -p /run/systemd/system/kiosk.service.d
if [ "${1:-1}" = 1 ]; then printf '[Service]\nEnvironment=ETERNALOS_MIC_SELFTEST=1 CUBEB_BACKEND=alsa\n' > /run/systemd/system/kiosk.service.d/mic.conf
else rm -f /run/systemd/system/kiosk.service.d/mic.conf; fi
systemctl daemon-reload; systemctl restart kiosk
