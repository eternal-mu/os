#!/bin/bash
# usage: run-home-flow.sh SECS LOG
# Boots the home, swipes the start screen open, taps the test app's bubble, its gate, and waits for the
# home to come back. The swipe is not always taken (the home must be ready for it), so a boot where
# the bubbles have not drawn by UNLOCK_WAIT seconds is stopped and tried again, up to TRIES times.
# Needs the test app installed and in the database (docs/spikes/vita-home.md, "Shell gate 5 run").
# Screenshots land under $V3K_HOME/xdg/Vita3K/screenshots/ (private; never publish).
. "$(dirname "$0")/common.sh"
secs=${1:-90}; log=${2:-$V3K_HOME/flow.log}
tries=${TRIES:-5}; unlock_wait=${UNLOCK_WAIT:-45}
here=$(cd "$(dirname "$0")" && pwd)
gate_x=${GATE_X:-450}; gate_y=${GATE_Y:-255}
bubble=${BUBBLE:-452,288}
drag() { python3 - "$@" <<'PY'
import sys
t, dur, n = float(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
x0, y0, x1, y1 = [float(a) for a in sys.argv[4:8]]
out = []
for i in range(n):
    f = i / (n - 1)
    out.append("l%.3f-%.3f:%d,%d" % (t + dur * i / n, t + dur * (i + 1) / n, x0 + (x1 - x0) * f, y0 + (y1 - y0) * f))
out.append("l%.3f-%.3f:%d,%d" % (t + dur, t + dur + 1, x1, y1))
print(",".join(out))
PY
}
# lock-screen swipes are only live while the home is locked; the others count from the first bubbles
script="$(drag 20 8 40 900 70 60 500),$(drag 36 8 40 900 70 60 500),u6-6.3:${bubble},u14-14.3:138,182,u22-22.3:${gate_x},${gate_y}"
for try in $(seq 1 "$tries"); do
  rm -f "${V3K_HOME:?}"/xdg/Vita3K/screenshots/*/*.jpg
  V3K_HOME_APP=${V3K_HOME_APP:-SHELL0001} V3K_TOUCH="$script" setsid bash "$here/run-shell.sh" "$secs" "$log" > /dev/null &
  pid=$!
  waited=0
  while [ "$waited" -lt "$unlock_wait" ] && ! grep -q "the home has drawn its bubbles" "$log" 2>/dev/null; do sleep 3; waited=$((waited+3)); done
  if grep -q "the home has drawn its bubbles" "$log" 2>/dev/null; then
    wait "$pid"
    echo "flow: try $try unlocked"
    exit 0
  fi
  echo "flow: try $try did not unlock, retrying" >&2
  podman ps -q --filter ancestor=localhost/v3k-build | xargs -r podman kill > /dev/null 2>&1
  wait "$pid" 2> /dev/null
done
echo "flow: no unlock in $tries tries" >&2
exit 1
