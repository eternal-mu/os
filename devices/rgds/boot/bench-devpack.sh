#!/bin/bash
# Bench, on Linux: bench-devpack.sh IN.sqfs OUT.sqfs  -> OUT is IN with the RG DS bench layer (usbnet + ssh, rescue, failsafe, mute, host key, report, state copy,
# the bench first-boot storage config) merged in. IN already carrying the failsafe unit and its enable link is copied byte for byte.
# Why: 2026-12-17 (fulltest.17) staged a CI build's own devpack, which has no bench layer: the failsafe never ran, there was no usbnet and no rescue, so the RG DS
# stayed on EternalOS with no way back. The layer is the same one the build uses (devices/rgds/layer/install.sh --bench) and never lands in build output.
set -euo pipefail
IN=${1:?usage: bench-devpack.sh IN.sqfs OUT.sqfs}; OUT=${2:?usage: bench-devpack.sh IN.sqfs OUT.sqfs}
HERE=${HERE:-$(cd "$(dirname "$0")/../../.." && pwd)}; D=$HERE/devices/rgds/boot
[ -f "$IN" ] || { echo "bench-devpack: no such file: $IN" >&2; exit 1; }
[ "$(realpath -m "$IN")" != "$(realpath -m "$OUT")" ] || { echo "bench-devpack: the output must be a new file" >&2; exit 1; }
L=$(unsquashfs -ll "$IN" 2>/dev/null) || { echo "bench-devpack: $IN is not a squashfs" >&2; exit 1; }
if grep -q ' squashfs-root/etc/systemd/system/eternalos-bench-failsafe.service$' <<<"$L" && grep -q ' squashfs-root/etc/systemd/system/multi-user.target.wants/eternalos-bench-failsafe.service ->' <<<"$L"; then
  cp "$IN" "$OUT.part" && mv "$OUT.part" "$OUT"; echo "bench-devpack: $IN already has the bench layer"; exit 0
fi
T=$(mktemp -d); trap 'find "${T:?}" -mindepth 1 -delete; rmdir "$T"' EXIT
mkdir -p "$T/layer" && HERE=$HERE "$HERE/devices/rgds/layer/install.sh" "$T/layer" --bench >/dev/null
mksquashfs "$T/layer" "$T/bench.sqfs" -quiet -no-progress -noappend -all-root -comp zstd >/dev/null
python3 -B "$D/merge-devpack.py" "$IN" "$T/bench.sqfs" "$OUT"
