#!/bin/bash
# usage: runvsh-keys.sh DELAY NAME "T:key T:key ..." [extra args] - like runvsh.sh but injects xdotool keys at wall times T (s after launch)
d=$1; name=$2; keys=$3; shift 3
cd ~/private/psp-spike
timeout $((d+80)) gamescope --backend headless -W 960 -H 544 -w 960 -h 544 -- bash -c '
 ( s=0; for k in '"$keys"'; do t=${k%%:*}; key=${k#*:}; sleep $((t-s)); s=$t; xdotool key --delay 150 $key; done ) &
 exec flatpak --user run --filesystem=$HOME/private --command=/app/bin/PPSSPPSDL org.ppsspp.PPSSPP --vsh --nand=$HOME/private/psp-spike/nand --screenshot-save=$HOME/private/psp-spike-shots/'"$name"'.png --screenshot-delay='"$d"' "$@"' _ "$@"
