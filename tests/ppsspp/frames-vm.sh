#!/bin/bash
# tests/ppsspp/frames-vm.sh PPSSPP_OUT WORK [TITLE.pbp] : the PSP home draws frames on headless sway with software Vulkan (docker; arm64 VM or x86 host).
# Fails when the frame counter in the status file stops advancing: it must pass 120 frames, then rise by 60 or more over the next 10 s.
# The stall it caught: a display that reports a 0 Hz refresh rate made the menu throttle sleep INT_MAX us after frame 2 on arm64 (ppsspp/eternalos/display.h).
# With no title the PPSSPP menu runs, which draws the same way. WORK is scratch, deleted at the end. Needs docker and ppsspp/build.sh's output.
set -uo pipefail
OUT=$(realpath "${1:?ppsspp out}"); W=${2:?work dir}; T=${3:-}
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../.." && pwd)
mkdir -p "$W"; W=$(realpath "$W"); N=psp-frames-$$
cleanup() { docker exec "$N" find /d -mindepth 1 -delete >/dev/null 2>&1; docker rm -f "$N" >/dev/null 2>&1; [ -d "${W:?}" ] && { find "$W" -mindepth 1 -delete 2>/dev/null; rmdir "$W" 2>/dev/null; }; return 0; }
trap cleanup EXIT
[ -n "$T" ] && cp "$T" "$W/title.pbp"
docker build -q -t eternalos-psp-ds-run --build-arg PKGS="$(tr '\n' ' ' < "$OUT/runtime-packages.txt")" "$HERE/deepsleep" >/dev/null || exit 2
docker run -d --init --name "$N" --network none --user 0 --shm-size 2g -v "$REPO":/repo:ro -v "$OUT":/opt/ppsspp:ro -v "$W":/d eternalos-psp-ds-run sleep infinity >/dev/null || exit 2
docker exec -i "$N" bash -s <<'IN'
set -u
export XDG_RUNTIME_DIR=/tmp/xdg; mkdir -p $XDG_RUNTIME_DIR; chmod 700 $XDG_RUNTIME_DIR
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER=pixman sway -c /dev/null >/d/sway.log 2>&1 &
for _ in $(seq 50); do [ -S $XDG_RUNTIME_DIR/wayland-1 ] && break; sleep 0.2; done
D=/d/data; mkdir -p $D/memstick $D/config $D/run; printf '[Graphics]\nGraphicsBackend = 3 (VULKAN)\n' > $D/config/ppsspp.ini
ARG=; [ -f /d/title.pbp ] && ARG=/d/title.pbp
ETERNALOS_RUN=$D/run ETERNALOS_CTL=$D/run/ppsspp.sock SDL_VIDEODRIVER=wayland WAYLAND_DISPLAY=wayland-1 SDL_AUDIODRIVER=dummy \
  setsid /opt/ppsspp/PPSSPPSDL $ARG --memstick=$D/memstick --config=$D/config/ppsspp.ini >/d/ppsspp.log 2>&1 </dev/null &
frames() { python3 -B /repo/tests/ppsspp/deepsleep/ctl.py $D/run/ppsspp.sock status 2>/dev/null | sed -n 's/.*"frames":\([0-9]*\).*/\1/p'; }
f=0; for _ in $(seq 60); do f=$(frames); [ "${f:-0}" -ge 120 ] && break; sleep 1; done
f0=${f:-0}; [ "$f0" -ge 120 ] || { echo "FAIL frames stuck at ${f0:-none} (wanted 120) after 60 s"; tail -3 /d/ppsspp.log; exit 1; }
sleep 10; f1=$(frames); f1=${f1:-0}
[ $((f1 - f0)) -ge 60 ] && echo "PASS frames $f0 -> $f1 in 10 s" || { echo "FAIL frames stopped: $f0 -> $f1 in 10 s"; exit 1; }
IN
