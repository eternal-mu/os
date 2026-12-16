#!/bin/bash
# devices/rgds/boot/eternalos-bench-mute.sh with a fake amixer: no flag = nothing touched; flag = every PLAYBACK control (not the capture Mic) set to 0% and muted.
set -u; HERE=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT; fail=0
mkdir -p "$T/bin"; cat > "$T/bin/amixer" <<'AM'
#!/bin/sh
[ "$1" = -c ] && shift 2; echo "$*" >> "$CALLS"
case $1 in
 scontrols) echo "Simple mixer control 'Master',0"; echo "Simple mixer control 'Mic',0";;
 sget) case $2 in Master*) echo "  Capabilities: pvolume pswitch";; *) echo "  Capabilities: cvolume cswitch";; esac;;
esac
AM
chmod +x "$T/bin/amixer"; printf ' 0 [rockchipes8388 ]: x - y\n' > "$T/cards"; export CALLS=$T/calls PATH="$T/bin:$PATH" ETERNALOS_ASOUND_CARDS=$T/cards ETERNALOS_BENCH_MUTE_ROUNDS=2 ETERNALOS_BENCH_MUTE_PAUSE=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
ETERNALOS_BENCH_MUTE_FLAG=$T/none sh "$HERE/devices/rgds/boot/eternalos-bench-mute.sh"; [ ! -s "$CALLS" ] && ok "no flag: amixer never called" || bad "no flag but amixer ran"
: > "$T/flag"; ETERNALOS_BENCH_MUTE_FLAG=$T/flag sh "$HERE/devices/rgds/boot/eternalos-bench-mute.sh"
grep -q '^-q sset Master,0 0%$' "$CALLS" && grep -q '^-q sset Master,0 mute$' "$CALLS" && ok "flag: Master set to 0% and muted" || bad "Master not muted: $(cat "$CALLS")"
grep -q 'sset Mic' "$CALLS" && bad "capture control Mic was touched" || ok "capture-only control left alone"
[ "$(grep -c 'sset Master,0 0%' "$CALLS")" = 2 ] && ok "repeated every round" || bad "rounds"
exit $fail
