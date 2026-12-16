#!/usr/bin/env bash
# Renders the settings app's 3DS SMDH icons (48x48 large, 24x24 small) and a
# banner-sized copy from the infinity mark. Source of truth is the CL
# repo's favicon; this script fetches it verbatim (assets/icon/upstream-mark.svg)
# and composes it on a plain light background that reads on HOME.
# Usage: tools/render-app-icon.sh [path-to-the private app repo]   needs rsvg-convert
set -euo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"
cl="${1:-$HOME/Documents/GitHub/the private app repo}"
out="$here/assets/icon"; mkdir -p "$out"
git -C "$cl" show origin/develop:site/web/public/favicon.svg > "$out/upstream-mark.svg"
# Inner mark: strip the outer <svg> wrapper so it nests inside our tile.
inner="$(sed -e 's/^<svg[^>]*>//' -e 's#</svg>\s*$##' "$out/upstream-mark.svg")"
tile() { # $1 = mark scale inside a 32x32 tile
  cat <<SVG
<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32">
<defs><linearGradient id="bg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#FFFFFF"/><stop offset="1" stop-color="#E9E4F5"/></linearGradient></defs>
<rect width="32" height="32" fill="url(#bg)"/>
<g transform="translate(16 16) scale($1) translate(-16 -16)">$inner</g>
</svg>
SVG
}
tile 1.0 > "$out/icon-tile.svg"
tile 1.08 > "$out/icon-tile-small.svg"   # a touch larger so the 24px stays legible
rsvg-convert -w 48 -h 48 "$out/icon-tile.svg" -o "$out/icon-48.png"
rsvg-convert -w 24 -h 24 "$out/icon-tile-small.svg" -o "$out/icon-24.png"
rsvg-convert -w 128 -h 128 "$out/upstream-mark.svg" -o "$out/banner-mark-128.png"
echo "rendered: $(ls "$out")"
