#!/bin/bash
set -euo pipefail
: "${PYCGFX:?set PYCGFX to the pycgfx checkout}"
tmp=$(mktemp -d)
trap 'find "${tmp:?}" -depth -delete' EXIT
blender -b --factory-startup --python-exit-code 1 -P tools/brand/fold3d/model.py -- "$tmp"
python3 "$PYCGFX/main.py" "$tmp/home.glb" "$tmp/home.cgfx"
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
install -Dm644 "$tmp/banner.bnr" assets/banner/fold.bnr
