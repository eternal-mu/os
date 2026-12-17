#!/bin/bash
# TEST ONLY: the data partition image for a test disk, holding the user's own 3DS files (decrypted and installed the way
# build.sh does). The files come from PRIVATE (a dir with fixes/ america/ game/) and end only in $OUT/data-private.img,
# never in the repo or in system-*.img. A real device gets its files from the installer (docs/installer.md).
#   PRIVATE=<dir> [OUT=/work/out] [T=/work/tmp] [SIZE=2000M] image/build-data.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); OUT=${OUT:-/work/out}; T=${T:-/work/tmp}; SIZE=${SIZE:-2000M}
: "${PRIVATE:?PRIVATE: dir with fixes/ america/ game/}"
D=$T/data; U=$D/home/kiosk/.local/share/azahar-emu
[ -d "$D" ] && sudo find "${D:?}" -mindepth 1 -delete
mkdir -p "$U" "$T/dec" "$OUT"
if [ -d "${PRIMED:-/work/primed}/azahar-emu" ]; then
  # a hand-primed user dir (host/mac/save-primed.sh; HOME's and the game's first-run dialogs dismissed, gifts unwrapped): it already holds the nand, sdmc and
  # sysdata the steps below would install, so the VM tests that tap HOME (games-vm, forwarders-vm, applets-vm ...) see no pop-up. Mac only (docs/mac.md).
  cp -r "${PRIMED:-/work/primed}/azahar-emu/." "$U/"
else
cp -r "$PRIVATE/fixes/nand" "$PRIVATE/fixes/sdmc" "$PRIVATE/fixes/sysdata" "$U/"
for f in "$PRIVATE"/america/*.cia; do python3 "$HERE/tools/decrypt_cia.py" "$PRIVATE/fixes/sysdata/aes_keys.txt" "$f" "$T/dec/$(basename "$f")" >/dev/null; done
python3 "$HERE/tools/install_cias.py" "$U/nand" "$T"/dec/*.cia
find "${T:?}/dec" -mindepth 1 -delete
# the settings app is NOT installed here: the system image carries it and eternalos-applets.service installs it on first boot (docs/image.md "Applets"), as on a real card
python3 "$HERE/tools/make_title.py" "$PRIVATE/game/game.3ds" "$U"
fi
# sysbridge/firstboot.py INSTALL_MARKER: without this empty file the session treats the 3DS files as not installed (phase "missing") and opens Azahar with no HOME
: > "$U/.firstboot-installed"
sudo chown -R 1000:1000 "$D/home"
rm -f "$OUT/data-private.img"; truncate -s "$SIZE" "$OUT/data-private.img"
sudo mkfs.ext4 -q -L eternalos-data -O ^has_journal -d "$D" "$OUT/data-private.img"
sudo find "${D:?}" -mindepth 1 -delete; du -h "$OUT/data-private.img"
