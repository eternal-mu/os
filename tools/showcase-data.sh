#!/bin/bash
# Run on the HVF host. Build in a new private directory, never use an existing
# disk, primed home, user NAND tree or installed library as the base.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
work=${ETERNALOS_WORK:-$HOME/eternalos/work}
inputs=${ETERNALOS_PRIVATE:-$HOME/eternalos/private-src/mnt/build/eternalos/private}
system=${ETERNALOS_SYSTEM:-$work/ds-vm/data-tree/system}
images=${ETERNALOS_IMAGES:-$work/shared/img-out}
dir=${1:?new directory under ETERNALOS_WORK}
mkdir "$dir"
# Image-time extras for test images that predate the Games cart and launcher.
gamescart/build.sh "$dir/cart"
# Put the same free Settings app in the Homebrew Launcher as a .3dsx.
docker run --rm --network none -v "$PWD/settings-app:/work:ro" -v "$dir:/stage" eternalos-3ds-sdk bash -ec '
    cp -r /work /tmp/settings
    cd /tmp/settings/3ds
    make -j4 out/eternalos-settings.elf out/icon.icn
    3dsxtool out/eternalos-settings.elf /stage/Settings.3dsx --smdh=out/icon.icn
'
curl -fsSL --max-time 90 https://github.com/devkitPro/3ds-hbmenu/releases/download/v2.4.4/3ds-hbmenu-v2.4.4.zip -o "$dir/launcher.zip"
unzip -p "$dir/launcher.zip" boot.3dsx > "$dir/boot.3dsx"
echo "ee0759707f87bf16d17c5dbe3332d1c5f57bc80b27ef7eaf375b20fb7ec7aefb  $dir/boot.3dsx" | shasum -a 256 -c -
dsi=()
melon=${ETERNALOS_MELON_SRC:-$work/shared/melonds-src/src}
if [ -f "$system/dsi/nand.bin" ] && [ -f "$system/dsi/firmware.bin" ] && \
   [ -f "$system/dsi/bios7i.bin" ] && [ -f "$system/dsi/bios9i.bin" ] && \
   [ -f "$melon/DSi_NAND.cpp" ]; then
    dsi=(-v "$system/dsi:/dsi:ro" -v "$melon:/melon:ro")
fi
for part in boot-qemu-arm64 esp-qemu-arm64 system-arm64; do
    cp "$images/$part.img" "$dir/"
done
docker run --rm --network none -v "$PWD:/src:ro" -v "$dir:/work/out" \
    -v "$inputs/fixes/sysdata:/keys:ro" -v "$inputs/america:/cia:ro" \
    -v "$system/ds:/ds:ro" ${dsi[@]+"${dsi[@]}"} -w /src -e PYTHONDONTWRITEBYTECODE=1 \
    "${SHOWCASE_BUILDER:-eternalos-rgds-card}" bash -eu -c '
    mkdir -p /work/tmp /work/tree/system/3ds/{firmware,sysdata}
    U=/work/tree/home/kiosk/.local/share/azahar-emu
    mkdir -p "$U"/{nand,sdmc,sysdata}
    for name in aes_keys.txt boot9.bin boot11.bin shared_font.bin; do cp /keys/$name "$U/sysdata/"; done
    cp /keys/aes_keys.txt /work/tree/system/3ds/sysdata/
    for file in /cia/0004{0010,001B,0030,009B,00DB,0130,0138,8005,800F}????????.cia; do
        [ -f "$file" ] || continue
        python3 tools/decrypt_cia.py /keys/aes_keys.txt "$file" "/work/tmp/${file##*/}" >/dev/null
    done
    python3 tools/install_cias.py "$U/nand" /work/tmp/*.cia
    cp /cia/0004003000008F02.cia /work/tree/system/3ds/firmware/
    if [ -d /dsi ]; then bash tools/showcase-dsi.sh; fi
    PYTHONPATH=modes/common python3 tools/showcase_profile.py /work/tree /ds
    mkdir -p "$U/sdmc/3ds/Settings"
    cp /work/out/Settings.3dsx "$U/sdmc/3ds/Settings/"
    cp /work/out/boot.3dsx /work/tree/
    cp -r /work/out/cart /work/tree/
    cp modes/common/guestcfg.py tools/showcase_guest.py /work/tree/
    chown -R 1000:1000 /work/tree/home /work/tree/system /work/tree/cart /work/tree/boot.3dsx
    mke2fs -q -t ext4 -L eternalos-data -d /work/tree /work/out/data-private.img 1600M
    RAW_ONLY=1 T=/work/out bash image/assemble-disk.sh
'
qemu-img convert -O qcow2 "$dir/disk.raw" "$dir/showcase.qcow2"
find "${dir:?}" -mindepth 1 ! -name showcase.qcow2 -delete
