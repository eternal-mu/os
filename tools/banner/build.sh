#!/bin/bash
set -euo pipefail
: "${PYCGFX:?set PYCGFX to the pycgfx checkout}"
tmp=$(mktemp -d)
trap 'find "${tmp:?}" -depth -delete' EXIT
git -C "${MARKETING:-$HOME/GitHub/marketing}" show 99aadc6:models/upstream/assets/upstream-mark.glb > "$tmp/mark.glb"
blender -b --factory-startup --python-exit-code 1 -P tools/banner/model.py -- "$tmp/mark.glb" "$tmp/home.glb"
python3 "$PYCGFX/main.py" "$tmp/home.glb" "$tmp/home.cgfx"
test "$(wc -c < "$tmp/home.cgfx")" -le 524288
grep -aq CANM "$tmp/home.cgfx"
python3 tools/banner/jingle.py "$tmp/jingle.wav"
bannertool makebanner -ci "$tmp/home.cgfx" -a "$tmp/jingle.wav" -o "$tmp/banner.bnr"
install -m644 "$tmp/banner.bnr" assets/banner/upstream.bnr
