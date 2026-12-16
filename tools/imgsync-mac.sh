#!/bin/bash
# macOS twin of imgsync.sh: layer the repo's sysbridge/, ota/, tools/ota-make-release, tests/guest/ and (optionally) an Azahar binary
# onto an existing arm64 image IN PLACE, without loop mounts: e2fsprogs' debugfs in the eternalos-tools container writes into the ext4 partition.
#   tools/imgsync-mac.sh IMG [AZAHAR_BIN]     IMG and AZAHAR_BIN must sit under $ETERNALOS_WORK (the colima mount, default ~/eternalos/work)
# Does not touch /home/kiosk (the primed HOME state) or anything else. Files are root-owned, modes copied from the repo.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd); W=${ETERNALOS_WORK:-$HOME/eternalos/work}
IMG=$(cd "$(dirname "$1")" && pwd)/$(basename "$1"); AZ=${2:-}
case $IMG in $W/*) ;; *) echo "IMG must be under $W"; exit 2;; esac
OFF=$(( (200 + 1) * 1048576 ))   # root partition = after the 1 MiB gap + 200 MiB ESP (host/mac/mkimage.sh)
S=$W/imgsync-stage; mkdir -p $S; find "${S:?}" -mindepth 1 -delete
mkdir -p $S/opt/eternalos/tests $S/opt/eternalos/tools
cp -R $HERE/sysbridge $S/opt/eternalos/sysbridge; cp -R $HERE/ota $S/opt/eternalos/ota; cp $HERE/tools/ota-make-release $S/opt/eternalos/tools/
cp -R $HERE/tests/guest/. $S/opt/eternalos/tests/ 2>/dev/null || true
chmod +x $S/opt/eternalos/sysbridge/sysbridge.py $S/opt/eternalos/tools/* $S/opt/eternalos/tests/*.sh $S/opt/eternalos/tests/*.py 2>/dev/null || true  # as imgsync.sh does
find $S -name __pycache__ -type d | while read -r d; do find "${d:?}" -mindepth 1 -delete; rmdir "$d"; done
[ -z "$AZ" ] || { mkdir -p $S/opt/azahar/usr/bin; cp "$AZ" $S/opt/azahar/usr/bin/azahar; }
docker run -i --rm -v $W:/w eternalos-tools python3 - "/w/${IMG#$W/}" "/w/imgsync-stage" $OFF <<'PY'
import os, subprocess, sys
img, stage, off = sys.argv[1], sys.argv[2], sys.argv[3]
cmds = []
for root, ds, fs in os.walk(stage):
    rel = os.path.relpath(root, stage)
    if rel != ".":
        cmds.append(f"mkdir /{rel}")
    for f in fs:
        src, dst = os.path.join(root, f), "/" + os.path.normpath(os.path.join(rel, f))
        cmds += [f"rm {dst}", f"write {src} {dst}"]
        if os.access(src, os.X_OK):
            cmds.append(f"set_inode_field {dst} mode 0100755")
open("/tmp/cmds", "w").write("\n".join(cmds) + "\n")
p = subprocess.run(["debugfs", "-w", "-f", "/tmp/cmds", f"{img}?offset={off}"], capture_output=True, text=True)
bad = [l for l in (p.stdout + p.stderr).splitlines() if not l.startswith("debugfs:") and ("rror" in l or "ailed" in l) and "already exists" not in l and "ext2_lookup" not in l]
print(f"debugfs: {len(cmds)} commands, rc={p.returncode}"); print("\n".join(bad[:10]))
sys.exit(1 if bad else 0)
PY
find "${S:?}" -mindepth 1 -delete
echo "imgsync-mac done"
