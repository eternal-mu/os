#!/bin/bash
# The user's own firmware + game -> Azahar user dir (decrypted CIAs installed into the NAND dir, game as an SD title).
#   userdata.sh <private dir> <azahar-emu user dir> [work dir]      private dir layout: fixes/ america/*.cia game/game.3ds
# Idempotent: does nothing once the firmware is installed. Nothing from <private dir> is logged or copied anywhere else.
set -euo pipefail
P=$1; U=$2; W=${3:-$U/../.dec}; HERE=$(cd "$(dirname "$0")" && pwd)
if [ ! -d $U/nand/00000000000000000000000000000000/title/00040030 ]; then
  mkdir -p $U $W
  cp -r $P/fixes/nand $P/fixes/sdmc $P/fixes/sysdata $U/
  for f in $P/america/*.cia; do python3 $HERE/decrypt_cia.py $P/fixes/sysdata/aes_keys.txt $f $W/$(basename $f) >/dev/null; done
  python3 $HERE/install_cias.py $U/nand $W/*.cia
  find $W -mindepth 1 -delete
fi
if [ ! -d "$U/sdmc/Nintendo 3DS/00000000000000000000000000000000/00000000000000000000000000000000/title" ]; then
  python3 $HERE/make_title.py $P/game/game.3ds $U   # game as an SD title so HOME lists it
fi
