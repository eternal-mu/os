#!/bin/bash
# End-to-end proof: cold boot -> HOME -> launch the game -> frames advance -> a pad press changes the picture.
# Keys are the Azahar defaults sent as QMP key events (A=a, D-pad right=h).
set -euo pipefail
R=${R:-/mnt/build/eternalos}; HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); S=$R/shots
$HERE/../run.sh --headless --keep
k() { python3 $HERE/qmp.py $R/qmp.sock key "$1" 150; }
shot() { python3 $HERE/guestshot.py $R/ser.sock "$S/$1.png"; }
sleep 4; shot play-home
k a; sleep 4          # Open (game icon is selected in HOME)
k a; sleep 25         # "Start software?" -> yes; game boots
shot play-g1; sleep 3; shot play-g2
echo "frames advance (differing pixels between 3s-apart shots): $(compare -metric AE -fuzz 2% $S/play-g1.png $S/play-g2.png /dev/null 2>&1 || true)"
k a; sleep 4; shot play-g3
echo "pad press A changes the picture (differing pixels): $(compare -metric AE -fuzz 2% $S/play-g2.png $S/play-g3.png /dev/null 2>&1 || true)"
python3 $HERE/qmp.py $R/qmp.sock cmd '{"name":"quit"}' >/dev/null
