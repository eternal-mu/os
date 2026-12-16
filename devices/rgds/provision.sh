#!/bin/sh
# Host side (Linux): copy the primed Azahar state (3DS system files, HOME Menu, completed first-run setup) and the test game to
# the RG DS's microSD over ssh. Private data: it only ever moves between /mnt/build/eternalos and the device's /storage,
# never into the repo. Needs the primed image from build.sh (out/eternalos.img) and `ssh rgds-rocknix`.
set -eu
export COPYFILE_DISABLE=1   # a Mac tar would add ._* AppleDouble files
R=${R:-/mnt/build/eternalos}; OFF=$(( (2048 + 200*2048) * 512 )); D=$R/scratch/rgds-primed; DEV=rgds-rocknix
mkdir -p "$D"
for p in nand sdmc sysdata; do   # debugfs reads the ext4 root of the image without root or a mount
  debugfs -R "rdump /home/kiosk/.local/share/azahar-emu/$p $D" "$R/out/eternalos.img?offset=$OFF" >/dev/null
done
# nand/sdmc live on the SD under roms/3ds/azahar (start_azahar.sh links them into /storage/.config/azahar), sysdata next to qt-config.ini
tar --exclude='._*' --exclude=.DS_Store -C "$D" -cf - nand sdmc    | ssh $DEV 'mkdir -p /storage/roms/3ds/azahar && tar -xf - -C /storage/roms/3ds/azahar'
tar --exclude='._*' --exclude=.DS_Store -C "$D" -cf - sysdata      | ssh $DEV 'tar -xf - -C /storage/.config/azahar'
tar --exclude='._*' --exclude=.DS_Store -C "$R/private/game" -cf - game.3ds | ssh $DEV 'mkdir -p /storage/private && tar -xf - -C /storage/private'
ssh $DEV 'chown -R root:root /storage/roms/3ds/azahar /storage/.config/azahar/sysdata /storage/private'
