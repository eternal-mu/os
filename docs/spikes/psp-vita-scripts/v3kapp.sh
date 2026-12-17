#!/bin/bash
# usage: v3kapp.sh SECS "T:key ..." args... - Vita3K in nested headless gamescope, keys via xdotool, log to stdout
secs=$1; keys=$2; shift 2
cd ~/private/vita-spike
timeout $((secs+40)) gamescope --backend headless -W 960 -H 544 -w 960 -h 544 -- bash -c '
 ( s=0; for k in '"$keys"'; do t=${k%%:*}; key=${k#*:}; sleep $((t-s)); s=$t; xdotool key --delay 150 $key; done ) &
 ./v3k.sh "$@" & p=$!; sleep '"$secs"'; kill $p' _ "$@"
