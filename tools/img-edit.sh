#!/bin/bash
# Run a shell snippet as root against the guest root filesystem of a (monolithic) EternalOS image, then unmount. One helper for both hosts:
#   tools/img-edit.sh IMG 'shell with $G = the guest root'
# Linux: losetup -P + mount of partition 2 (needs sudo). macOS: the privileged eternalos-tools container does the loop mount at the root
# partition's offset (the pattern of tools/imgsync-mac.sh); nothing is mounted on the Mac. IMG, and anything the snippet reads from the host
# (env vars it uses must be exported), must sit under $ETERNALOS_WORK (default ~/eternalos/work, the colima mount) or under $IMG_EDIT_EXTRA_RO
# (a path mounted read-only at the same path; the user's own files for tests/firstboot.sh). IMG_EDIT_MODE=linux|mac overrides the host check.
# The snippet's exit status is returned; the image is unmounted either way.
set -u
IMG=${1:?usage: img-edit.sh IMG 'script'}; SCRIPT=${2:?usage: img-edit.sh IMG 'script'}
[ -f "$IMG" ] || { echo "img-edit: no image at $IMG" >&2; exit 2; }
MODE=${IMG_EDIT_MODE:-$([ "$(uname)" = Darwin ] && echo mac || echo linux)}
case $MODE in
linux)
  M=$(mktemp -d) || exit 1
  L=$(sudo losetup -fP --show "$IMG") || { rmdir "${M:?}"; exit 1; }
  sudo mount "${L}p2" "$M" || { sudo losetup -d "$L"; rmdir "${M:?}"; exit 1; }
  sudo env G="$M" bash -c "$SCRIPT"; rc=$?
  sync; sudo umount "$M"; sudo losetup -d "$L"; rmdir "${M:?}"; exit $rc;;
mac)
  W=${ETERNALOS_WORK:-$HOME/eternalos/work}; OFF=$(( (200 + 1) * 1048576 ))   # after the 1 MiB gap + 200 MiB ESP (host/mac/mkimage.sh)
  IMG=$(cd "$(dirname "$IMG")" && pwd)/$(basename "$IMG")
  case $IMG in "$W"/*) ;; *) echo "img-edit: IMG must be under $W" >&2; exit 2;; esac
  EX=(); [ -z "${IMG_EDIT_EXTRA_RO:-}" ] || EX=(-v "$IMG_EDIT_EXTRA_RO:$IMG_EDIT_EXTRA_RO:ro")
  docker run --rm --privileged -v "$W:$W" "${EX[@]}" -e SCRIPT="$SCRIPT" -e IMG="$IMG" -e OFF="$OFF" \
    -e PRIV="${PRIV:-}" -e AZ="${AZ:-}" -e sc="${sc:-}" -e need="${need:-}" eternalos-tools sh -c '
    mkdir -p /m; mount -o loop,offset=$OFF "$IMG" /m || exit 1
    G=/m bash -c "$SCRIPT"; rc=$?
    sync -f /m; umount /m; exit $rc';;
*) echo "img-edit: unknown mode $MODE" >&2; exit 2;;
esac
