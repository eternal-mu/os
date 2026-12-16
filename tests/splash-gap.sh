#!/bin/bash
# No black gap between the boot animation and HOME: cold-boot the two-screen VM and sample both heads over QMP the whole way.
# Fails on >50%-black samples lasting 0.1 s on either head after the splash shows (tools/splashwatch.py), and on a modeset at the
# sway handoff (the compositor logs 'splash handoff <output> adopted|modeset').
#   [R=<work dir>] tests/splash-gap.sh     (Mac: ~45 s; Linux: run through like the other VM tests)
set -uo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); [ "$(uname)" = Darwin ] && . $HERE/../host/mac/env.sh
R=${R:-/mnt/build/eternalos}; S=${S:-$R/shots/splash-gap}; mkdir -p "$S"

(${RUN:-$HERE/../run.sh} --headless --keep --two-screens >$S/run.log 2>&1 &)
for _ in $(seq 1 100); do [ -S $R/qmp.sock ] && break; sleep .1; done
python3 $HERE/../tools/splashwatch.py $R/qmp.sock $S - ${DUR:-40} 2>&1 | tee $S/watch.log; rc=${PIPESTATUS[0]}
python3 $HERE/../tools/ser.py $R/ser.sock "journalctl -b -o cat | grep 'splash handoff'" 20 2>&1 | grep '^splash handoff' | tee $S/handoff.log
python3 $HERE/../tools/qmp.py $R/qmp.sock cmd '{"name":"quit"}' >/dev/null 2>&1
head -1 $S/run.log
# wlroots must adopt the CRTC mode the splash left, else its first commit is a kernel modeset that blanks the panel.
grep -q 'handoff.*adopted' $S/handoff.log && ! grep -q modeset $S/handoff.log; hrc=$?
if [ $rc = 0 ] && [ $hrc = 0 ] && grep -q first-splash-pixel $S/watch.log; then echo "PASS no black gap from splash to HOME"; else echo "FAIL black gap or no splash (see $S/watch.log)"; exit 1; fi
