#!/bin/sh
# RG DS: clear a STALE Azahar "shader cache load crashed" marker, so HOME does not open the "Shader Cache Crash" dialog (and skip its cache) after a crash.
# Azahar creates <state>/shaders/vulkan/pipeline/<16 hex digits>-loading.flag when a title gets GPU rights and deletes it once its cache is loaded;
# a crash in between leaves it, and the next start shows the dialog. We only ever touch OUR state dir (the kiosk user's, bound from /storage/eternalos/data/azahar),
# never ROCKNIX's tree, and only files named exactly like the marker.   usage: clear-shader-flag.sh [state dir]   (default /home/kiosk/.local/share/azahar-emu)
# exit 0: done (or nothing to do); 2: refused (empty/relative/odd path, outside the pipeline dir, or one of ROCKNIX's trees).
S=${1-/home/kiosk/.local/share/azahar-emu}
refuse() { echo "clear-shader-flag: refusing: $1" >&2; exit 2; }
[ -n "$S" ] || refuse "empty state dir"
case $S in /*) ;; *) refuse "not an absolute path: $S";; esac
case $S in */../*|*/..|*/./*|*/.|*//*) refuse "odd path: $S";; esac
case $S in /|/storage|/storage/|/home|/home/|/etc|/usr|/var|/run) refuse "not a state dir: $S";; esac
case $S in /storage/.config|/storage/.config/*|/storage/games-internal|/storage/games-internal/*|/storage/roms|/storage/roms/*) refuse "ROCKNIX's tree: $S";; esac
D=$S/shaders/vulkan/pipeline
[ -d "$D" ] || exit 0
[ ! -L "$S" ] && [ ! -L "$S/shaders" ] && [ ! -L "$S/shaders/vulkan" ] && [ ! -L "$D" ] || refuse "symlink in the path under $S"
n=0
for f in "$D"/*-loading.flag; do
  [ -e "$f" ] || [ -L "$f" ] || continue
  b=${f##*/}; h=${b%-loading.flag}
  case $h in *[!0-9A-Fa-f]*) continue;; esac
  [ ${#h} -eq 16 ] || continue
  [ -f "$f" ] && [ ! -L "$f" ] || continue
  rm -f -- "$f" && n=$((n+1))
done
[ "$n" -eq 0 ] || echo "clear-shader-flag: removed $n stale marker(s) under $D"
exit 0
