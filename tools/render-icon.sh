#!/bin/bash
# Render the infinity mark (assets/upstream.svg, unmodified copy of the private app repo site/web/public/favicon.svg
# at origin/develop) to the 3DS SMDH icon sizes and a banner, on a plain background that reads on HOME.
#   tools/render-icon.sh [out dir]    needs rsvg-convert (brew install librsvg) and ImageMagick
# Outputs: icon48.png (large), icon24.png (small), banner.png (256x128), icon-preview.png (both icons enlarged, for a quick look)
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); A=$HERE/settings-app/3ds/assets; O=${1:-$A}
BG=${ICON_BG:-#F3F0FA}
mkdir -p "$O"; T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "${T:?}"' EXIT
rsvg-convert -w 1024 -h 1024 "$A/upstream.svg" -o "$T/mark.png"
tile() {  # size, mark percent of the tile, out
  magick -depth 8 -size ${1}x${1} "xc:$BG" \( "$T/mark.png" -resize $(( $1 * $2 / 100 ))x$(( $1 * $2 / 100 )) \) -gravity center -composite "$3"
}
tile 48 78 "$O/icon48.png"
tile 24 82 "$O/icon24.png"
magick -depth 8 -size 256x128 "xc:$BG" \( "$T/mark.png" -resize 96x96 \) -gravity center -composite "$O/banner.png"
magick -depth 8 "$O/icon48.png" "$O/icon24.png" -background "$BG" +append -scale 400% "$O/icon-preview.png"
echo "rendered to $O"
