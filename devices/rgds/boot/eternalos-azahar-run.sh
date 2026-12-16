#!/bin/bash
# RG DS: sway's exec target for the HOME Menu (build.sh rewrites the generated sway.conf to call this instead of eternalos-azahar directly).
#  - Azahar gets the Mali Vulkan libraries only (/usr/lib/eternalos-gpu); the sway-only EGL/GBM dir (/usr/lib/eternalos-gpu/egl) is not in its path
#  - before every start: clear a stale "shader cache load crashed" marker (clear-shader-flag.sh), so no "Shader Cache Crash" dialog
#  - if Azahar dies (signal or non-zero) within QUICK_S seconds of starting, start it again (max TRIES tries in a row, like ROCKNIX's launcher);
#    after that, or when it runs longer then dies, `swaymsg exit`: kiosk.service (Restart=always) brings up a fresh sway and a fresh Azahar
#  - every start/exit goes to the journal and /run/eternalos/azahar-run.log; the crashed run's Azahar log is kept in /data/crash (private, on the device only)
# /data/azahar.env (optional, root-written over ssh): KEY=VALUE lines, e.g. VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.aarch64.json to run Azahar on Mesa's
# software Vulkan instead of libmali (tells libmali-specific crashes from the rest).   ETERNALOS_TEST_* variables exist for the preflight tests.
TRIES=${ETERNALOS_AZAHAR_TRIES:-4}; QUICK_S=${ETERNALOS_AZAHAR_QUICK_S:-20}
AZ=${ETERNALOS_AZAHAR_CMD:-/usr/local/bin/eternalos-azahar}; CLR=${ETERNALOS_CLEAR_FLAG:-/etc/eternalos/clear-shader-flag.sh}
RUN=${ETERNALOS_RUN_DIR:-/run/eternalos}; KEEP=${ETERNALOS_CRASH_DIR:-/data/crash}; AZLOG=${ETERNALOS_AZLOG:-/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt}
mkdir -p "$RUN" 2>/dev/null; LOG=$RUN/azahar-run.log
log() { echo "azahar-run: $*" >&2; echo "$(date +%T) $*" >> "$LOG" 2>/dev/null; }
export LD_LIBRARY_PATH=/usr/lib/eternalos-gpu
[ -r /data/azahar.env ] && { set -a; . /data/azahar.env; set +a; log "using /data/azahar.env"; }
quit() { [ -n "${ETERNALOS_NO_SWAYMSG:-}" ] || swaymsg exit >/dev/null 2>&1; exit "${1:-0}"; }
n=0
while :; do
  n=$((n+1)); [ -x "$CLR" ] && "$CLR" 2>&1 | while read -r l; do log "$l"; done
  t0=$SECONDS; log "start $n/$TRIES"
  "$AZ" "$@"; rc=$?; dt=$((SECONDS - t0))
  log "exit rc=$rc after ${dt}s (try $n)"
  [ "$rc" -eq 0 ] && exit 0
  if [ -s "$AZLOG" ] && mkdir -p "$KEEP" 2>/dev/null; then
    cp "$AZLOG" "$KEEP/azahar-$(date +%s)-rc$rc.log" 2>/dev/null
    ls -1t "$KEEP"/azahar-*.log 2>/dev/null | tail -n +9 | while read -r old; do [ -n "$old" ] && rm -f -- "$old"; done
  fi
  [ "$dt" -ge "$QUICK_S" ] && { log "ran ${dt}s: handing over to kiosk.service (sway exit)"; quit 1; }
  [ "$n" -ge "$TRIES" ] && { log "$n quick deaths in a row: handing over to kiosk.service (sway exit)"; quit 1; }
  # the window of the dead run is gone; the fade script runs again for the new one (the base eternalos-azahar starts it itself when it knows how)
  rm -f "$RUN/splash-done"; grep -q splash-fade "$AZ" 2>/dev/null || { /usr/local/bin/eternalos-splash-fade >/dev/null 2>&1 & }
  sleep 1
done
