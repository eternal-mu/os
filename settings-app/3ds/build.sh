#!/bin/bash
# Build the settings app CIA in the eternalos-3ds-sdk container (devkitARM + libctru + citro2d + makerom + bannertool).
#   settings-app/3ds/build.sh [out dir]        default out dir: settings-app/3ds/out
# Output: eternalos-settings.cia (+ .elf) and eternalos-settings.manifest.json (title id, sha256, source commit; the id must be in settings-app/titles.conf). Regenerates the page model first so the CIA always matches sysbridge/schema.py.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd); OUT=${1:-$HERE/out}
python3 "$REPO/tools/gen-pages.py"
docker image inspect eternalos-3ds-sdk >/dev/null 2>&1 || docker build -q -t eternalos-3ds-sdk -f "$HERE/Dockerfile" "$HERE" >/dev/null
mkdir -p "$OUT"
name=eternalos-settings
if [ "${SILENT_BENCH:-0}" = 1 ]; then name=eternalos-settings-silent; fi
# the animated HOME banner (the Fold and "EternalOS Settings") replaces the generated one (the Makefile has no rule to make it)
mkdir -p "$HERE/out" && cp "$REPO/assets/banner/settings.bnr" "$HERE/out/banner.bnr"   # not `install -D`: BSD install on the Mac has no -D
# the container sees the settings-app tree only; the output dir must be under it or a colima-mounted path
docker run --rm -v "$REPO/settings-app:/work" -w /work/3ds eternalos-3ds-sdk make -j4 SILENT_BENCH="${SILENT_BENCH:-0}" OUT=/work/3ds/out
[ "$OUT" = "$HERE/out" ] || cp "$HERE/out/$name.cia" "$OUT/"
# the build manifest (title id, sha256, source commit) next to the CIA: tools/release check accepts our CIA on a card only by this, never by name
python3 "$REPO/tools/applet-manifest" "$OUT/$name.cia"
ls -la "$OUT/$name.cia"
