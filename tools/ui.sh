#!/bin/bash
# ui.sh <name> [tap X Y]... : tap (in 1280x800 screen coords, 1.6x the 800px previews) then screenshot to $R/shots/<name>.png (+ <name>-s.png preview, bottom half cropped out)
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); N=$1; shift
while [ $# -ge 3 ] && [ "$1" = tap ]; do python3 $HERE/qmp.py $R/qmp.sock tap $2 $3; sleep ${TAPWAIT:-1.5}; shift 3; done
python3 $HERE/guestshot.py $R/ser.sock $R/shots/$N.png && convert $R/shots/$N.png -crop 906x800+187+0 -resize 560x $R/shots/$N-s.png
