#!/bin/bash
# Inside the container: start (or restart) the patched PPSSPP home like the keeper does. `home.sh stop` quits it through the control line.
export XDG_RUNTIME_DIR=/tmp/xdg D=/d/data
C="python3 -B /repo/tests/ppsspp/deepsleep/ctl.py /d/data/run/ppsspp.sock"
if [ "${1:-}" = stop ]; then $C quit >/dev/null 2>&1; for _ in $(seq 200); do pgrep -x PPSSPPSDL >/dev/null || exit 0; sleep 0.5; done; exit 1; fi
rm -f $D/run/ppsspp.sock
ETERNALOS_RUN=$D/run ETERNALOS_CTL=$D/run/ppsspp.sock ETERNALOS_GAMES=$D/storage/games ETERNALOS_SYSBRIDGE=/d/sb.sock \
  SDL_VIDEODRIVER=wayland WAYLAND_DISPLAY=wayland-1 \
  SDL_AUDIODRIVER=dummy setsid /opt/ppsspp/PPSSPPSDL --vsh --nand=$D/nand --memstick=$D/memstick --config=$D/config/ppsspp.ini --fullscreen >> /d/ppsspp.log 2>&1 < /dev/null &
for _ in $(seq 200); do $C status 2>/dev/null | grep -q '"frames":[1-9]' && exit 0; sleep 0.5; done
echo "no frames"; tail -5 /d/ppsspp.log; exit 1
