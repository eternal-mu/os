#!/bin/bash
# Build the forwarder template in the eternalos-3ds-sdk container (settings-app/3ds/Dockerfile: devkitARM + libctru + makerom + bannertool).
#   forwarder/build.sh [out dir]        default out dir: forwarder/out
# Output: forwarder.tpl (the NCCH, named .tpl: the release guard refuses *.cxi) and forwarder.elf. image/build-system.sh ships it as FWD_DIR/forwarder.tpl.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/.." && pwd); OUT=${1:-$HERE/out}
docker image inspect eternalos-3ds-sdk >/dev/null 2>&1 || docker build -q -t eternalos-3ds-sdk -f "$REPO/settings-app/3ds/Dockerfile" "$REPO/settings-app/3ds" >/dev/null
mkdir -p "$HERE/out" "$OUT"
mkdir -p "$HERE/out" && cp "$REPO/assets/banner/fold.bnr" "$HERE/out/banner.bnr"   # not `install -D`: BSD install on the Mac has no -D
# the container sees the whole repo (the app shares sbproto.c and the eos:sb transport with the settings app)
docker run --rm -v "$REPO:/work" -w /work/forwarder eternalos-3ds-sdk make -j4 OUT=/work/forwarder/out
cp "$HERE/out/forwarder.cxi" "$OUT/forwarder.tpl"
# the patcher must find exactly one marker in .code: check the build the way games/forwarder.py will
python3 -c "
import sys; sys.path.insert(0, '$REPO')
from games import forwarder as F
b = open('$OUT/forwarder.tpl', 'rb').read()
print('template ok:', len(F.build(b, '0004000000D5C000', '0123456789abcdef', 'ds', 'Check', None)), 'bytes patched')"
ls -la "$OUT/forwarder.tpl"
