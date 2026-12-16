#!/bin/bash
# TEST ONLY: the data partition image for a test disk, holding the user's own 3DS files (decrypted and installed the way
# build.sh does). The files come from PRIVATE (a dir with fixes/ america/ game/) and end only in $OUT/data-private.img,
# never in the repo or in system-*.img. A real device gets its files from the installer (docs/installer.md).
#   PRIVATE=<dir> [OUT=/work/out] [T=/work/tmp] [SIZE=2000M] image/build-data.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); OUT=${OUT:-/work/out}; T=${T:-/work/tmp}; SIZE=${SIZE:-2000M}
APP_CIA=${APP_CIA:-/work/app/eternalos-settings.cia}
: "${PRIVATE:?PRIVATE: dir with fixes/ america/ game/}"
D=$T/data; U=$D/home/kiosk/.local/share/azahar-emu
[ -d "$D" ] && sudo find "${D:?}" -mindepth 1 -delete
mkdir -p "$U" "$T/dec" "$OUT"
cp -r "$PRIVATE/fixes/nand" "$PRIVATE/fixes/sdmc" "$PRIVATE/fixes/sysdata" "$U/"
for f in "$PRIVATE"/america/*.cia; do python3 "$HERE/tools/decrypt_cia.py" "$PRIVATE/fixes/sysdata/aes_keys.txt" "$f" "$T/dec/$(basename "$f")" >/dev/null; done
python3 "$HERE/tools/install_cias.py" "$U/nand" "$T"/dec/*.cia
find "${T:?}/dec" -mindepth 1 -delete
[ -f "${APP_CIA:-}" ] && python3 "$HERE/tools/install_app.py" "$U" "$APP_CIA" "${APP_MEDIA:-sd}" >/dev/null   # test data only: the settings app as an installed HOME title
python3 "$HERE/tools/make_title.py" "$PRIVATE/game/game.3ds" "$U"
sudo chown -R 1000:1000 "$D/home"
rm -f "$OUT/data-private.img"; truncate -s "$SIZE" "$OUT/data-private.img"
sudo mkfs.ext4 -q -L eternalos-data -O ^has_journal -d "$D" "$OUT/data-private.img"
sudo find "${D:?}" -mindepth 1 -delete; du -h "$OUT/data-private.img"
