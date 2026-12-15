#!/bin/sh
# Run on the RG DS: seconds from launch to the first rendered HOME frame on both outputs (grim PNG > 3 kB = not black).
# usage: measure-home.sh   (kills any running azahar first, leaves azahar running for 60 s)
export XDG_RUNTIME_DIR=/var/run/0-runtime-dir WAYLAND_DISPLAY=wayland-1 SWAYSOCK=/var/run/0-runtime-dir/sway-ipc.0.sock
kill -9 $(pidof azahar) $(pidof gptokeyb) 2>/dev/null; while pidof azahar >/dev/null; do sleep 0.5; done; sleep 2
t0=$(cut -d' ' -f1 /proc/uptime)
(/tmp/azahar-home.sh 60 >/tmp/az-measure.log 2>&1 &)
got1=; got2=
while :; do
  now=$(cut -d' ' -f1 /proc/uptime)
  s1=$(grim -o DSI-1 - 2>/dev/null | wc -c); s2=1
  [ -z "$got1" ] && [ "$s1" -gt 3000 ] && got1=$now
  [ -n "$got1" ] && break
  sleep 0.5
  [ "$(echo "$now $t0" | awk '{print ($1-$2>50)}')" = 1 ] && break
done
# The bottom output is black until Azahar draws (ES lives on the top output), so its time is the HOME time.
echo "HOME on bottom (DSI-1) after $(echo "$got1 $t0" | awk '{print $1-$2}') s"
