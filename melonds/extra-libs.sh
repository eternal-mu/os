#!/bin/bash
# Libraries melonDS needs that the guest image (built for Azahar's runtime-packages.txt) does not have, copied out of the builder
# container into $ETERNALOS_WORK/melonds-out/libs. For VM tests only: the real image should apt-install the packages listed in
# melonds-out/runtime-packages.txt instead (docs/ds-dsi-integration.md, "Built" notes).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); source "$HERE/../host/mac/env.sh"; O=$ETERNALOS_WORK/melonds-out
comm -13 <(sort $ETERNALOS_WORK/azahar-out/runtime-packages.txt) <(sort $O/runtime-packages.txt) > $O/extra-packages.txt
mkdir -p $O/libs; find "${O:?}/libs" -mindepth 1 -delete
docker run --rm -v $O:/out eternalos-melonds-builder bash -c '
  for p in $(cat /out/extra-packages.txt); do dpkg -L $p | grep -E "\.so[.0-9]*$" ; done | while read f; do [ -e "$f" ] && cp -a "$f" /out/libs/; done
  ls /out/libs | wc -l'
