#!/bin/bash
# The RP5's device layer (what becomes devpack-rp5.sqfs on the one-card build): profile, screens map (the buttons profile is already in the system image: image/build-system.sh), kernel modules, firmware.
#   layer.sh LAYER_DIR        env: K = the RP5 kernel output (modroot/lib/modules/<KVER>), F = firmware tree (usr/lib/firmware, optional), KVER
# UNVERIFIED on a device (docs/rp5.md, docs/one-card.md): every path in device.json is a first-run guess.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/../../.." && pwd)
L=${1:?usage: layer.sh LAYER_DIR}; : "${K:?}" "${KVER:?}"
mkdir -p "$L/etc/eternalos" "$L/usr/lib/modules"
cp "$HERE/devices/rp5/device.json" "$L/etc/eternalos/device.json"
python3 "$HERE/tools/screens_conf.py" "$HERE/devices/rp5.screens.toml" "$L"
cp -a "$K/modroot/lib/modules/$KVER" "$L/usr/lib/modules/$KVER"; rm -f "$L/usr/lib/modules/$KVER/build" "$L/usr/lib/modules/$KVER/source"
[ -d "${F:-}/usr/lib/firmware" ] && cp -a "$F/usr/lib/firmware" "$L/usr/lib/firmware"
exit 0
