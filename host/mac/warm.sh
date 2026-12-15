#!/bin/bash
# One persistent boot of the built image to warm Azahar's caches (shader cache, HOME's first-run writes), clean poweroff, then
# save that user dir as $ETERNALOS_WORK/primed (host/mac/save-primed.sh). Rebuilding the image then bakes it in: boots go ~24 s -> ~16 s.
# (The HOME first-run dialogs are NOT dismissed by this; see docs/mac.md "Priming".)
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); source "$HERE/env.sh"; T=$HERE/../../tools
"$HERE/run.sh" --headless --keep --persist; sleep "${WARM_SECS:-45}"
python3 $T/gx.py poweroff >/dev/null 2>&1 || true
PID=$(cat $R/qemu.pid)
for _ in $(seq 1 60); do kill -0 $PID 2>/dev/null || break; sleep 1; done
kill -0 $PID 2>/dev/null && { echo "poweroff did not finish; killing (image may need fsck: rebuild)"; kill $PID; exit 1; }
"$HERE/save-primed.sh"
