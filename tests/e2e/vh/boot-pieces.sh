#!/bin/bash
# Rebuild the QEMU arm64 boot pieces (esp-qemu-arm64.img + boot-qemu-arm64.img) from THIS checkout, so the virtual handheld runs the same device layer files
# (devices/rgds/card/overlay/etc: the storage service, ota.json) as the RG DS card does. The cached pieces under ~/.cache/eternalos-build-vm/out are whatever the last
# tools/build-vm.sh image run made: older than the card's system image, with an older storage service. Runs devices/qemu-arm64/boot/build.sh in a Debian container (colima).
#   tests/e2e/vh/boot-pieces.sh OUT_DIR
set -euo pipefail
OUT=${1:?usage: boot-pieces.sh OUT_DIR}; HERE=$(cd "$(dirname "$0")/../../.." && pwd); mkdir -p "$OUT"
# colima shares the home folder read-only, so the pieces are copied out of the container instead of written through a mount
NAME=vh-boot-pieces-$$; trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT
docker run --name "$NAME" --platform linux/arm64 -v "$HERE:/repo:ro" -e OUT=/out -e T=/tmp/t -e HERE=/repo -e DEBIAN_FRONTEND=noninteractive debian:trixie sh -c '
  set -e
  echo "deb http://deb.debian.org/debian trixie-backports main" > /etc/apt/sources.list.d/backports.list
  apt-get update -qq >/dev/null
  apt-get install -y -qq --no-install-recommends squashfs-tools kmod dosfstools mtools grub-efi-arm64-bin grub-common busybox-static cpio zstd xz-utils python3 ca-certificates >/dev/null
  mkdir -p /tmp/t && cd /repo && bash devices/qemu-arm64/boot/build.sh'
docker cp "$NAME:/out/boot-qemu-arm64.img" "$OUT/" && docker cp "$NAME:/out/esp-qemu-arm64.img" "$OUT/"
ls -l "$OUT"/boot-qemu-arm64.img "$OUT"/esp-qemu-arm64.img
