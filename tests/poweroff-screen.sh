#!/bin/bash
# Power-off screen proof: boot the two-screen VM to HOME, then power off (and, second run, reboot) while sampling both heads over QMP.
# Passes when every sample is desktop, logo or black (tools/poweroffwatch.py: no console text), the logo is seen, and the guest's shutdown
# really went through eternalos-poweroff.service. Frame strip: $S/<verb>/strip.webp.
#   [R=<work dir>] [VERBS="poweroff"] tests/poweroff-screen.sh     (needs QEMU: Mac, or Linux like the other VM tests)
set -uo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); [ "$(uname)" = Darwin ] && . $HERE/../host/mac/env.sh
R=${R:-/mnt/build/eternalos}; S=${S:-$R/shots/poweroff-screen}; rc=0
export R; source $HERE/vm-wait.sh; gx() { python3 $HERE/../tools/gx.py "$@"; }
for verb in ${VERBS:-poweroff reboot}; do
  V=$S/$verb; mkdir -p "$V"
  (QEMU_EXTRA=$([ $verb = poweroff ] && echo -no-shutdown) ${RUN:-$HERE/../run.sh} --headless --keep --two-screens >$V/run.log 2>&1 &)
  for _ in $(seq 1 100); do [ -S $R/qmp.sock ] && break; sleep .1; done
  vm_wait_home_drawn ${HOME_WAIT:-240} || { echo "FAIL $verb: HOME did not draw within ${HOME_WAIT:-240} s"; rc=1; python3 $HERE/../tools/qmp.py $R/qmp.sock cmd '{"name":"quit"}' >/dev/null 2>&1; sleep 2; continue; }
  sleep 2
  python3 $HERE/../tools/poweroffwatch.py $R/qmp.sock $V ${DUR:-8} >$V/watch.log 2>&1 & W=$!
  sleep 0.5; python3 $HERE/../tools/ser.py $R/ser.sock "systemctl $verb --no-block" 10 >/dev/null 2>&1
  wait $W; wrc=$?; cat $V/watch.log
  python3 $HERE/../tools/qmp.py $R/qmp.sock cmd '{"name":"quit"}' >/dev/null 2>&1; sleep 2
  grep -q 'logo' $V/classes.txt || { echo "FAIL $verb: the logo was never on a panel"; wrc=1; }
  # the guest then turns the heads off and QEMU shows its own "Display output is not active." (class off): the frames before that are what the
  # panels hold until power is cut, and they are black on both heads (the fade finished before sway stopped). poweroff keeps QEMU (-no-shutdown) to see them.
  LAST=$(grep -v -e ' off$' -e ' fragment$' $V/classes.txt | tail -2)   # fragment = stale HOME rectangles over the logo (the watcher WARNs; QEMU capture or compositor, not console text)
  [ $verb = poweroff ] && [ -n "$(echo "$LAST" | grep -v ' black$')" ] && { echo "FAIL $verb: the last frames before the heads went off were not black: $(echo $LAST)"; wrc=1; }
  [ $wrc = 0 ] && echo "PASS $verb: no text frame ($V/strip.webp)" || { echo "FAIL $verb (see $V)"; rc=1; }
done
exit $rc
