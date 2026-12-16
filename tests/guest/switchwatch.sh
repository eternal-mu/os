#!/bin/bash
# In the VM: run `eternalos-mode <args>` as the session user and, while it runs, sample both panels for the transition logo every ~0.3 s
# (tests/guest/logostat.py). Writes /tmp/watch.log (one "<seconds> <top verdict> | <bottom verdict>" line per sample), /tmp/dm.out, /tmp/dm.rc.
# On the first sample with the logo on both panels it also keeps a full screenshot of each in /tmp/mid-{top,bot}.ppm (private, stays in the guest).
: > /tmp/watch.log; rm -f /tmp/mid-top.ppm /tmp/mid-bot.ppm
runuser -u kiosk -- eternalos-mode "$@" > /tmp/dm.out 2>&1 & p=$!
t0=$(date +%s.%N); kept=0
while kill -0 $p 2>/dev/null; do
  a=$(python3 /opt/eternalos/tests/logostat.py Virtual-1); b=$(python3 /opt/eternalos/tests/logostat.py Virtual-2)
  echo "$(awk -v a=$(date +%s.%N) -v b=$t0 "BEGIN{printf \"%.1f\", a-b}") ${a#* } | ${b#* }" >> /tmp/watch.log
  if [ $kept = 0 ] && [[ $a == *" logo "* && $b == *" logo "* ]]; then
    eternalos-ctl grim -o Virtual-1 /tmp/mid-top.ppm 2>/dev/null; eternalos-ctl grim -o Virtual-2 /tmp/mid-bot.ppm 2>/dev/null; kept=1
  fi
done
wait $p; echo $? > /tmp/dm.rc
