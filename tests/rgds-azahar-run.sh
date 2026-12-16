#!/bin/bash
# Test for devices/rgds/boot/eternalos-azahar-run.sh (relaunch loop, stale marker clearing, crash-log keeping) with a fake Azahar.  tests/rgds-azahar-run.sh
HERE=$(cd "$(dirname "$0")/.." && pwd); RUN=$HERE/devices/rgds/boot/eternalos-azahar-run.sh; CLR=$HERE/devices/rgds/boot/eternalos-clear-shader-flag.sh; fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
T0=${TMPDIR:-/tmp}; W=$(mktemp -d "${T0%/}/azrun.XXXXXX"); : "${W:?}"; trap 'find "${W:?}" -mindepth 1 -delete; rmdir "$W"' EXIT
ST=$W/state; mkdir -p "$ST/log" "$ST/shaders/vulkan/pipeline"
cat > "$W/clr" <<X
#!/bin/sh
exec "$CLR" "$ST"
X
cat > "$W/fake" <<'X'
#!/bin/bash
# fake eternalos-azahar: $FAKE_PLAN is a file with one exit code per line (consumed per start); each run leaves the stale marker and a log
n=$(wc -l < "$FAKE_PLAN" | tr -d ' '); [ "$n" -gt 0 ] || exit 0
rc=$(head -1 "$FAKE_PLAN"); tail -n +2 "$FAKE_PLAN" > "$FAKE_PLAN.t"; mv "$FAKE_PLAN.t" "$FAKE_PLAN"
if [ -e "$ST/shaders/vulkan/pipeline/0004003000008F02-loading.flag" ]; then echo MARKER-PRESENT-AT-START >> "$W/seen"; fi
: > "$ST/shaders/vulkan/pipeline/0004003000008F02-loading.flag"; echo "azahar log of run" > "$ST/log/azahar_log.txt"; echo "start" >> "$W/starts"
exit "$rc"
X
chmod +x "$W/clr" "$W/fake"
run() { # plan... ; env: $EXTRA
  rm -f "$W/starts" "$W/seen"; [ -d "$W/crash" ] && find "$W/crash" -mindepth 1 -delete; printf '%s\n' "$@" > "$W/plan"
  env FAKE_PLAN="$W/plan" ST="$ST" W="$W" ETERNALOS_AZAHAR_CMD="$W/fake" ETERNALOS_CLEAR_FLAG="$W/clr" ETERNALOS_RUN_DIR="$W/run" ETERNALOS_CRASH_DIR="$W/crash" ETERNALOS_AZLOG="$ST/log/azahar_log.txt" ETERNALOS_NO_SWAYMSG=1 $EXTRA \
    bash "$RUN" dual >/dev/null 2>&1; RC=$?; STARTS=$(grep -c start "$W/starts" 2>/dev/null); STARTS=${STARTS:-0}; }
EXTRA="ETERNALOS_AZAHAR_QUICK_S=1000"
run 0; [ $RC = 0 ] && [ "$STARTS" = 1 ] && ok "clean exit: one start, no handover" || bad "clean exit: rc=$RC starts=$STARTS"
run 139 139 0; [ $RC = 0 ] && [ "$STARTS" = 3 ] && ok "two quick crashes then a clean run: relaunched twice" || bad "relaunch: rc=$RC starts=$STARTS"
[ ! -s "$W/seen" ] && ok "stale marker was cleared before every start" || bad "a start saw the stale marker: $(cat "$W/seen")"
[ "$(ls "$W"/crash/azahar-*.log 2>/dev/null | wc -l | tr -d ' ')" = 2 ] && ok "the two crashed runs' Azahar logs were kept" || bad "crash logs: $(ls "$W/crash" 2>&1)"
run 139 139 139 139 139 139; [ $RC = 1 ] && [ "$STARTS" = 4 ] && ok "four quick deaths in a row: stops at 4 and hands over (exit 1)" || bad "cap: rc=$RC starts=$STARTS"
EXTRA="ETERNALOS_AZAHAR_QUICK_S=0"
run 139 0; [ $RC = 1 ] && [ "$STARTS" = 1 ] && ok "a run longer than the quick window that dies: no relaunch, hands over" || bad "late crash: rc=$RC starts=$STARTS"
EXTRA="ETERNALOS_AZAHAR_QUICK_S=1000 ETERNALOS_AZAHAR_TRIES=2"
run 1 1 0; [ $RC = 1 ] && [ "$STARTS" = 2 ] && ok "ETERNALOS_AZAHAR_TRIES honoured" || bad "tries: rc=$RC starts=$STARTS"
EXTRA="ETERNALOS_AZAHAR_QUICK_S=1000 ETERNALOS_AZAHAR_TRIES=12"; run 1 1 1 1 1 1 1 1 1 1 1 0; n=$(ls "$W"/crash/azahar-*.log 2>/dev/null | wc -l | tr -d ' ')
[ "$n" -le 8 ] && [ "$n" -ge 1 ] && ok "crash logs capped ($n kept)" || bad "crash log count $n"
[ $fail = 0 ] && echo "RGDS-AZAHAR-RUN: PASS" || echo "RGDS-AZAHAR-RUN: FAIL"; exit $fail
