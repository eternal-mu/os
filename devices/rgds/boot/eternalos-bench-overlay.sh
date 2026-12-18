#!/bin/sh
# Bench only: bind every file under /storage/eternalos/bench-overlay/<rel> over /opt/eternalos/<rel> (read-only image) at boot, so a fix can be tried on a
# bench card without rebuilding the image or the devpack. Only files the image already has are bound (nothing is created), empty files and half-copied
# *.part files are skipped. DELETE the directory when the next image carries the fix: a stale overlay would keep overriding a newer image file.
# Test hooks: BENCH_OVERLAY_SRC / _DST / _MOUNT.
SRC=${BENCH_OVERLAY_SRC:-/storage/eternalos/bench-overlay}; DST=${BENCH_OVERLAY_DST:-/opt/eternalos}; MNT=${BENCH_OVERLAY_MOUNT:-mount}
[ -d "$SRC" ] || exit 0
find "$SRC" -type f ! -name '*.part' | while IFS= read -r f; do
  rel=${f#"$SRC"/}
  [ -f "$DST/$rel" ] || { echo "bench-overlay: skip $rel (not in the image)"; continue; }
  [ -s "$f" ] || { echo "bench-overlay: skip $rel (empty)"; continue; }
  "$MNT" --bind "$f" "$DST/$rel" && echo "bench-overlay: $rel"
done
exit 0
