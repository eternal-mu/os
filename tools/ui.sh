#!/bin/bash
# ui.sh <name> [tap X Y]... : tap (in 1280x800 screen coords, 1.6x the 800px previews) then screenshot to $R/shots/<name>.png (+ <name>-s.png preview, bottom half cropped out)
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$0")" && pwd); N=$1; shift
while [ $# -ge 3 ] && [ "$1" = tap ]; do python3 $HERE/qmp.py $R/qmp.sock tap $2 $3; sleep ${TAPWAIT:-1.5}; shift 3; done
[ -z "$NOSHOT" ] || exit 0   # NOSHOT=1: the tap restarts or quits the guest (a screenshot then races the reboot and can sit at a login prompt for minutes)
for try in 1 2 3; do   # screenshots over serial are flaky on a loaded host: retry until the PNG decodes
  python3 $HERE/guestshot.py $R/ser.sock $R/shots/$N.png && convert $R/shots/$N.png -crop 906x800+187+0 -resize 560x $R/shots/$N-s.png 2>/dev/null && exit 0
  sleep 3
done; echo "ui.sh: screenshot $N failed" >&2; exit 1
