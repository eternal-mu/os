#!/bin/sh
# Bench only: bind every file under /storage/eternalos/bench-overlay/<rel> over /opt/eternalos/<rel> (read-only image) at boot, so a fix can be tried on a
# bench card without rebuilding the image or the devpack. /storage/eternalos/bench-overlay-opt/<rel> does the same over /opt/<rel> (the emulator
# binaries: /opt/melonds/melonDS). Only files the image already has are bound (nothing is created), empty files and half-copied *.part files are
# skipped. DELETE the directories when the next image carries the fix: a stale overlay would keep overriding a newer image file.
# Test hooks: BENCH_OVERLAY_SRC / _DST / _OPT_SRC / _OPT_DST / _MOUNT.
MNT=${BENCH_OVERLAY_MOUNT:-mount}
bind_tree() {
  SRC=$1; DST=$2
  [ -d "$SRC" ] || return 0
  find "$SRC" -type f ! -name '*.part' | while IFS= read -r f; do
    rel=${f#"$SRC"/}
    [ -f "$DST/$rel" ] || { echo "bench-overlay: skip $rel (not in the image)"; continue; }
    [ -s "$f" ] || { echo "bench-overlay: skip $rel (empty)"; continue; }
    "$MNT" --bind "$f" "$DST/$rel" && echo "bench-overlay: $rel"
  done
}
bind_tree "${BENCH_OVERLAY_SRC:-/storage/eternalos/bench-overlay}" "${BENCH_OVERLAY_DST:-/opt/eternalos}"
bind_tree "${BENCH_OVERLAY_OPT_SRC:-/storage/eternalos/bench-overlay-opt}" "${BENCH_OVERLAY_OPT_DST:-/opt}"
exit 0
