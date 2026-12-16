#!/bin/bash
# No black gap between the boot animation and HOME: cold-boot the two-screen VM and sample both heads over QMP the whole way.
# Any sampled frame with >50% black pixels after the splash first shows, on either screen, fails (tools/splashwatch.py).
#   [R=<work dir>] tests/splash-gap.sh     (Mac: ~45 s; Linux: run through like the other VM tests)
set -uo pipefail
HERE=$(cd "$(dirname "$(readlink -f "$0")")" && pwd); [ "$(uname)" = Darwin ] && . $HERE/../host/mac/env.sh
R=${R:-/mnt/build/eternalos}; S=${S:-$R/shots/splash-gap}; mkdir -p "$S"

(${RUN:-$HERE/../run.sh} --headless --keep --two-screens >$S/run.log 2>&1 &)
for _ in $(seq 1 100); do [ -S $R/qmp.sock ] && break; sleep .1; done
python3 $HERE/../tools/splashwatch.py $R/qmp.sock $S - ${DUR:-40} 2>&1 | tee $S/watch.log; rc=${PIPESTATUS[0]}
python3 $HERE/../tools/qmp.py $R/qmp.sock cmd '{"name":"quit"}' >/dev/null 2>&1
head -1 $S/run.log
if [ $rc = 0 ] && grep -q first-splash-pixel $S/watch.log; then echo "PASS no black gap from splash to HOME"; else echo "FAIL black gap or no splash (see $S/watch.log)"; exit 1; fi
