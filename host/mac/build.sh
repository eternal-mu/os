#!/bin/bash
# One command: arm64 ds-os image on macOS (Apple silicon).  host/mac/build.sh [--azahar-only] [--jobs N]
# Everything Linux-y (apt, the Azahar compile, image assembly) runs in colima containers; no root, no loop devices, no mounts on the Mac.
#   1. Azahar (azahar/PIN) + azahar/patches/*.patch  -> $ETERNALOS_WORK/azahar-out/azahar       (ccache volume: rebuilds are fast)
#   2. firmware + game from $ETERNALOS_PRIVATE        -> $ETERNALOS_WORK/userdata/azahar-emu      (tools/userdata.sh, same step as Linux build.sh)
#   3. arm64 Debian rootfs (stage/Dockerfile with arm64 kernel/grub + sysbridge + Wi-Fi bits) -> $ETERNALOS_WORK/out/eternalos.img
set -euo pipefail
export COPYFILE_DISABLE=1   # macOS tar/cp would add ._* AppleDouble files to everything staged below
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd); source "$HERE/env.sh"
JOBS=$(sysctl -n hw.performancecpu 2>/dev/null || sysctl -n hw.ncpu 2>/dev/null || nproc); ONLY=0
while [ $# -gt 0 ]; do case $1 in --azahar-only) ONLY=1;; --jobs) JOBS=$2; shift;; esac; shift; done
W=$ETERNALOS_WORK; mkdir -p $W/out $W/azahar-out $W/userdata $W/primed $W/shots

# the repo files the containers need, snapshotted under $W (the only writable colima mount, so any checkout path works)
S=$W/repo; mkdir -p $S; find $S -mindepth 1 -delete
cp -R $REPO/devices $S/devices; cp -R $REPO/stage $S/stage
cp -R $REPO/tools $S/tools; cp -R $REPO/azahar/patches $S/patches; cp -R $REPO/azahar/overlay $S/overlay; cp -R $HERE $S/host

# 0. container runtime
if command -v colima >/dev/null && ! colima status >/dev/null 2>&1; then   # no colima (an arm64 Linux CI runner): docker is already the native engine
  colima start --vm-type vz --arch aarch64 --cpu "${COLIMA_CPU:-8}" --memory "${COLIMA_MEM:-12}" --disk "${COLIMA_DISK:-60}" \
    --mount "$W:w" --mount "$ETERNALOS_PRIVATE:ro"
fi
command -v colima >/dev/null && docker context use colima >/dev/null || true
docker build -q -t eternalos-tools -f $HERE/Dockerfile.tools $HERE >/dev/null
docker build -q -t eternalos-azahar-builder -f $HERE/Dockerfile.azahar $HERE >/dev/null

# 1. Azahar for arm64
. "$HERE/../../azahar/PIN"   # repo= tag= commit= (the one place the Azahar version is pinned)
[ -d $W/azahar-src/.git ] || git clone --depth 1 --branch "$tag" --recurse-submodules --shallow-submodules -j8 "$repo" $W/azahar-src
AZVOL=${ETERNALOS_AZ_VOLUME:-eternalos-azahar-build}; docker volume create $AZVOL >/dev/null; docker volume create eternalos-ccache >/dev/null
docker run --rm -e CCACHE_DIR=/ccache -e AZAHAR_PIN_COMMIT=$commit -v $S/tools:/tools:ro -v $W/azahar-src:/src -v $AZVOL:/build -v eternalos-ccache:/ccache \
  -v $W/azahar-out:/out -v $S/patches:/patches:ro -v $S/overlay:/overlay:ro -v $S/host:/host:ro -w /build eternalos-azahar-builder /host/azahar-build.sh $JOBS
[ $ONLY = 1 ] && exit 0

# 2. the user's own files -> Azahar user dir (inside a container: needs python3-cryptography, keeps the Mac clean)
docker run --rm -v "$ETERNALOS_PRIVATE:/private:ro" -v $W/userdata:/userdata -v $S:/repo:ro eternalos-tools \
  /repo/tools/userdata.sh /private /userdata/azahar-emu /userdata/.dec

# 2b. the settings app CIA (devkitARM container), installed into the image's emulated storage by mkimage.sh
mkdir -p $W/app; $REPO/settings-app/3ds/build.sh $W/app >/dev/null

# 3. rootfs image (stage/Dockerfile, arm64) + disk image
X=$W/rootfs-ctx; mkdir -p $X; find $X -mindepth 1 -delete
sed 's/linux-image-amd64/linux-image-arm64/; s/grub-efi-amd64-bin/grub-efi-arm64-bin/' $REPO/stage/Dockerfile > $X/Dockerfile
cat $HERE/Dockerfile.rootfs.tail >> $X/Dockerfile
cp $W/azahar-out/runtime-packages.txt $X/; cp -R $REPO/stage/overlay $X/overlay; cp $REPO/stage/customize.sh $X/
# DS/DSi modes: the mode scripts and, when melonds/build.sh + melonds/extra-libs.sh ran, the pinned melonDS and its runtime packages
cp -R $REPO/modes $X/modes; find $X/modes -name __pycache__ -type d -prune -exec find {} -delete \;; mkdir -p $X/melonds; : > $X/melonds/runtime-packages.txt
[ -x $W/melonds-out/melonDS ] && cp $W/melonds-out/melonDS $W/melonds-out/runtime-packages.txt $X/melonds/
$REPO/third_party/ewdb/build.sh $X/ewdb arm64 >/dev/null; mkdir -p $X/usbbridge $X/games $X/saves $X/music $X/themes; cp -R $REPO/usbbridge/. $X/usbbridge/; cp -R $REPO/games/. $X/games/; cp -R $REPO/saves/. $X/saves/; cp -R $REPO/music/. $X/music/; cp -R $REPO/themes/. $X/themes/
cp -R $REPO/sysbridge $X/sysbridge; find $S $X -name "._*" -type f -delete 2>/dev/null; find $S $X -name .DS_Store -type f -delete 2>/dev/null; cp -R $REPO/ota $X/ota; cp -R $REPO/tests/guest $X/tests-guest
# screen map + boot splash for DEVICE (default qemu): sway.conf/screens.json/splash.conf, eternalos-splash binary, splash images
docker run --rm -e DEVICE=${DEVICE:-qemu} -v $S:/repo:ro -v $X/overlay:/o eternalos-tools bash -c \
  'T=/repo/devices/$DEVICE.screens.toml; /repo/stage/splash/build.sh $T /o'
docker build -q -t eternalos-rootfs-arm64 $X >/dev/null
cid=$(docker create eternalos-rootfs-arm64 /bin/true)
docker export $cid | docker run -i --rm -e SIZE_MB="${SIZE_MB:-4500}" -v $W/out:/work -v $W/userdata:/userdata:ro -v $W/primed:/primed:ro -v $W/azahar-out:/out:ro \
  -v $W/app:/app:ro -v $S/tools:/repotools:ro -v $S/host/mkimage.sh:/mkimage.sh:ro eternalos-tools /mkimage.sh
docker rm $cid >/dev/null
echo "image: $W/out/eternalos.img   boot it: host/mac/run.sh --headless --shot home.png"
