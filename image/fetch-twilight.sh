#!/bin/bash
# Fetch the TWiLight Menu++ release pack pinned below into $1 (replaced) and unpack it: $1 ends up with BOOT.NDS and _nds/ (unmodified upstream release).
# The 7z is cached and its sha256 is checked every time. GPL-3.0 notice + source offer: licences/components.toml (ids twilight, nds-bootstrap),
# and README-GPL.txt written next to the pack.   Usage: image/fetch-twilight.sh DEST   (needs 7z or 7zz)   Then: TWILIGHT_DIR=DEST image/build-system.sh
set -euo pipefail
tag=v27.25.1; sha256=979980aa9ad13a6803abebd853006230d0654816ea515dd2134dc7cc8e1b4272
commit=8d3a32ff0b5cb7e588b9d030ab6e88bc2412f1bc; nb_tag=v2.17.0
DEST=${1:?usage: fetch-twilight.sh DEST}
C=${TWILIGHT_CACHE:-$HOME/.cache/eternalos/twilight}; mkdir -p "$C"
AR=$C/TWiLightMenu-DSi-$tag.7z
sha() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
if [ ! -f "$AR" ] || [ "$(sha "$AR")" != "$sha256" ]; then
  python3 -I "$(dirname "$0")/../tools/fetch_pinned.py" "$AR" "$sha256" "https://github.com/DS-Homebrew/TWiLightMenu/releases/download/$tag/TWiLightMenu-DSi.7z" || { echo "TWiLight Menu++ pack download failed" >&2; exit 1; }
fi
[ "$(sha "$AR")" = "$sha256" ] || { echo "TWiLight Menu++ pack sha256 mismatch (pinned $sha256)" >&2; exit 1; }
Z=$(command -v 7zz || command -v 7z || command -v 7za) || { echo "needs 7z (p7zip-full / 7zip)" >&2; exit 1; }
mkdir -p "$DEST"; find "${DEST:?}" -mindepth 1 -delete
X=$(mktemp -d); "$Z" x -y -o"$X" "$AR" >/dev/null
# the pack's top level is the card root: BOOT.NDS, _nds/, (roms/, hiya/ and other card-root dirs we do not use)
[ -f "$X/BOOT.NDS" ] && [ -d "$X/_nds/TWiLightMenu" ] || { echo "TWiLight Menu++ pack has no BOOT.NDS or _nds/TWiLightMenu" >&2; exit 1; }
cp -R "$X/BOOT.NDS" "$X/_nds" "$DEST/"   # the pack's title/ (a DSi NAND install of the launcher) is not used and tools/release check refuses installed-title paths
find "${X:?}" -mindepth 1 -delete; rmdir "$X"
cat > "$DEST/README-GPL.txt" <<EOT
TWiLight Menu++ $tag and nds-bootstrap $nb_tag are free software under the GNU GPL v3 (see licences/ on the card).
They are shipped here exactly as released upstream, unmodified (pack sha256 $sha256).
Source: https://github.com/DS-Homebrew/TWiLightMenu (commit $commit) and https://github.com/DS-Homebrew/nds-bootstrap (tag $nb_tag);
the same source is included in each EternalOS release's source bundle (tools/source-release.py), or ask us for a copy.
EOT
echo "twilight $tag -> $DEST"
