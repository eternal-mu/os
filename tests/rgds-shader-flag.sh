#!/bin/bash
# Test for devices/rgds/boot/eternalos-clear-shader-flag.sh (runs anywhere with a POSIX sh):  tests/rgds-shader-flag.sh
# Covers: removes only <16 hex>-loading.flag in <state>/shaders/vulkan/pipeline; keeps caches and look-alikes; refuses empty/relative/odd paths, symlinks and ROCKNIX's trees.
HERE=$(cd "$(dirname "$0")/.." && pwd); SH=$HERE/devices/rgds/boot/eternalos-clear-shader-flag.sh; fail=0
ok() { echo "PASS  $*"; }; bad() { echo "FAIL  $*"; fail=1; }
T0=${TMPDIR:-/tmp}; W=$(mktemp -d "${T0%/}/shflag.XXXXXX"); : "${W:?}"; trap 'find "${W:?}" -mindepth 1 -delete; rmdir "$W"' EXIT
mk() { mkdir -p "$1/shaders/vulkan/pipeline"; P=$1/shaders/vulkan/pipeline
  : > "$P/0004003000008F02-loading.flag"; : > "$P/0004003000008f02-ABCD.bin"; : > "$P/0004003000008F03-loading.flag"; : > "$P/short-loading.flag"; : > "$P/0004003000008F0Z-loading.flag"; : > "$P/0004003000008F02-loading.flag.bak"; mkdir -p "$P/0004003000008F04-loading.flag"; }
S=$W/state; mk "$S"; "$SH" "$S" >/dev/null; r=$?
[ $r = 0 ] && ok "exit 0 on a state dir" || bad "exit $r"
[ ! -e "$S/shaders/vulkan/pipeline/0004003000008F02-loading.flag" ] && [ ! -e "$S/shaders/vulkan/pipeline/0004003000008F03-loading.flag" ] && ok "stale markers removed" || bad "markers still there"
for k in 0004003000008f02-ABCD.bin short-loading.flag 0004003000008F0Z-loading.flag 0004003000008F02-loading.flag.bak 0004003000008F04-loading.flag; do [ -e "$S/shaders/vulkan/pipeline/$k" ] && ok "kept $k" || bad "removed $k"; done
"$SH" "$S" >/dev/null; [ $? = 0 ] && ok "second run is a no-op" || bad "second run failed"
"$SH" "$W/none" >/dev/null; [ $? = 0 ] && ok "missing state dir: nothing to do" || bad "missing dir failed"
# refusals: nothing may be deleted
R=$W/rock; mk "$R/storage/.config/azahar"; F=$R/storage/.config/azahar/shaders/vulkan/pipeline/0004003000008F02-loading.flag
for a in "" "relative/dir" "$S/../state" "$S/./" "//$S" "/" "/storage" "/storage/.config/azahar" "/storage/games-internal/roms/3ds/azahar"; do
  "$SH" "$a" >/dev/null 2>&1; r=$?; [ $r = 2 ] && ok "refused '$a'" || bad "'$a' exit $r (want 2)"; done
[ -e "$F" ] && ok "marker outside our state untouched" || bad "marker outside our state deleted"
# symlinked path component: a link to another tree must not be followed
L=$W/linked; mkdir -p "$L/shaders"; mk "$W/target"; ln -s "$W/target/shaders/vulkan" "$L/shaders/vulkan"
"$SH" "$L" >/dev/null 2>&1; [ $? = 2 ] && [ -e "$W/target/shaders/vulkan/pipeline/0004003000008F02-loading.flag" ] && ok "symlinked pipeline path refused, target untouched" || bad "followed a symlink"
# a marker that is itself a symlink is left alone (could point anywhere)
S2=$W/s2; mkdir -p "$S2/shaders/vulkan/pipeline"; : > "$W/victim"; ln -s "$W/victim" "$S2/shaders/vulkan/pipeline/0004003000008F02-loading.flag"
"$SH" "$S2" >/dev/null 2>&1; [ -e "$W/victim" ] && [ -L "$S2/shaders/vulkan/pipeline/0004003000008F02-loading.flag" ] && ok "symlink marker left alone" || bad "symlink marker removed"
# no argument: default is the kiosk user's dir (absent here: no-op, no refusal)
"$SH" </dev/null >/dev/null 2>&1; [ $? = 0 ] && ok "default dir, absent: ok" || bad "default dir failed"
[ $fail = 0 ] && echo "RGDS-SHADER-FLAG: PASS" || echo "RGDS-SHADER-FLAG: FAIL"; exit $fail
