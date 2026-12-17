#!/bin/bash
# Fetch the rcheevos release pinned in melonds/PIN into $1 (replaced): the sources end up in $1/{src,include}. The tarball is cached and its sha256 is checked every time.
#   melonds/fetch-rcheevos.sh DEST
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); . "$HERE/PIN"
DEST=${1:?usage: fetch-rcheevos.sh DEST}
C=${RCHEEVOS_CACHE:-$HOME/.cache/eternalos/rcheevos}; mkdir -p "$C"
TB=$C/rcheevos-$rcheevos_tag.tar.gz
sha() { if command -v sha256sum >/dev/null; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
if [ ! -f "$TB" ] || [ "$(sha "$TB")" != "$rcheevos_sha256" ]; then
  python3 -I "$HERE/../tools/fetch_pinned.py" "$TB" "$rcheevos_sha256" "https://github.com/RetroAchievements/rcheevos/archive/refs/tags/$rcheevos_tag.tar.gz" || { echo "rcheevos tarball download failed" >&2; exit 1; }
fi
[ "$(sha "$TB")" = "$rcheevos_sha256" ] || { echo "rcheevos tarball sha256 mismatch (pinned $rcheevos_sha256)" >&2; exit 1; }
mkdir -p "$DEST"; find "${DEST:?}" -mindepth 1 -delete
tar -xzf "$TB" -C "$DEST" --strip-components=1
[ -f "$DEST/include/rc_client.h" ] || { echo "rcheevos tarball has no include/rc_client.h" >&2; exit 1; }
