#!/bin/bash
# Save the HOME state of the image's kiosk user (first-run wizard/tutorials dismissed) so later builds bake it in.
# Flow: run.sh --headless --keep --persist; dismiss the HOME dialogs with tools/qmp.py taps; `tools/gx.py poweroff`; then this script.
# mkimage.sh prefers $ETERNALOS_WORK/primed/azahar-emu over the freshly installed userdata. Delete that dir to go back to an unprimed build.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); source "$HERE/env.sh"
OFF=$((201 * 1024 * 1024))        # ESP starts at 1 MiB, 200 MiB long; root partition follows (see mkimage.sh)
mkdir -p $ETERNALOS_WORK/primed; find $ETERNALOS_WORK/primed -mindepth 1 -delete
docker run --rm -v $ETERNALOS_WORK/out:/work:ro -v $ETERNALOS_WORK/primed:/dst eternalos-tools \
  debugfs -R "rdump /home/kiosk/.local/share/azahar-emu /dst" "/work/eternalos.img?offset=$OFF"
find $ETERNALOS_WORK/primed/azahar-emu/log -mindepth 1 -delete
echo "saved $(du -sh $ETERNALOS_WORK/primed/azahar-emu | cut -f1) to $ETERNALOS_WORK/primed/azahar-emu"
