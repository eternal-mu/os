#!/bin/bash
# HOME banners from the Fold model (README.md). Run from the repo root with PYCGFX set.
#   tools/banner/build.sh              assets/banner/settings.bnr: Fold left, "EternalOS Settings" right (the settings app)
#   TITLE_FIX=billboard (default)|none|constant|detached: how the title plane is kept still (convert.py); BANNER_OUT overrides the output path
#   tools/banner/build.sh plain        assets/banner/fold.bnr: the Fold alone (the forwarders)
set -euo pipefail
: "${PYCGFX:?set PYCGFX to the pycgfx checkout}"
variant=${1:-settings}
case "$variant" in settings) out=assets/banner/settings.bnr; arg=;; plain) out=assets/banner/fold.bnr; arg=plain;; *) echo "usage: $0 [settings|plain]" >&2; exit 2;; esac
out=${BANNER_OUT:-$out}
tmp=$(mktemp -d)
trap 'find "${tmp:?}" -depth -delete' EXIT
blender -b --factory-startup --python-exit-code 1 -P tools/brand/fold3d/model.py -- "$tmp" $arg
python3 tools/banner/convert.py "$tmp/home.glb" "$tmp/home.cgfx" "${TITLE_FIX:-billboard}"
test "$(wc -c < "$tmp/home.cgfx")" -le 524288
grep -aq CANM "$tmp/home.cgfx"
# bannertool requires an audio stream. Supply a short silent stereo PCM clip.
python3 - "$tmp/silent.wav" <<'PY'
import sys, wave
with wave.open(sys.argv[1], 'wb') as w:
    w.setparams((2, 2, 32000, 0, 'NONE', ''))
    w.writeframes(bytes(3200*4))
PY
if command -v bannertool >/dev/null; then
    banner=(bannertool)
else
    banner=(docker run --rm -v "$tmp:$tmp" eternalos-3ds-sdk bannertool)
fi
"${banner[@]}" makebanner -ci "$tmp/home.cgfx" -a "$tmp/silent.wav" -o "$tmp/banner.bnr"
install -Dm644 "$tmp/banner.bnr" "$out"
echo "$out: $(wc -c < "$out") bytes, CGFX $(wc -c < "$tmp/home.cgfx") of 524288"
