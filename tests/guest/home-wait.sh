#!/bin/bash
# home-wait.sh <old azahar pid>: seconds until a NEW azahar process shows a HOME frame (same non-black/non-grey test as firstframe)
export XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0
t0=$(cut -d' ' -f1 /proc/uptime); old=${1:-0}
for i in $(seq 1 400); do
  pid=$(pgrep -n -x azahar)
  if [ -n "$pid" ] && [ "$pid" != "$old" ] && [ -S $XDG_RUNTIME_DIR/$WAYLAND_DISPLAY ]; then
    n=$(grim -s 0.05 -t ppm - 2>/dev/null | tail -c +12 | tr -d '\0' | wc -c)
    if [ "${n:-0}" -gt 1500 ] && [ "${n:-0}" -lt 6500 ]; then
      echo "HOME-AGAIN $(awk -v a=$(cut -d' ' -f1 /proc/uptime) -v b=$t0 'BEGIN{printf "%.1f", a-b}') pid=$pid"; exit 0
    fi
  fi
  sleep 0.2
done
echo "NO-HOME"; exit 1
