#!/bin/sh
# Run on the RG DS (ROCKNIX, BusyBox sh): Azahar on the 3DS HOME Menu, top screen on DSI-2, bottom screen on DSI-1.
# usage: azahar-home.sh [seconds]   (default 300: azahar is killed after that so a run never outlives its lock)
export XDG_RUNTIME_DIR=/var/run/0-runtime-dir WAYLAND_DISPLAY=wayland-1 SWAYSOCK=/var/run/0-runtime-dir/sway-ipc.0.sock
APP=/storage/roms/3ds/azahar/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app
# ROCKNIX's start_azahar.sh links /storage/.local/share/azahar to the config dir; without this the ln fails on a fresh
# SD (no .local/share), Azahar then creates a private empty user dir and finds no nand.
mkdir -p /storage/.local/share
# ROCKNIX's EmulationStation (essway) is a second fullscreen window on the top output and also reads every pad
# (BackgroundJoystickInput), so it can pop over Azahar. Stop it for the run, start it again at the end.
systemctl stop essway
# Stop Azahar by PID: TERM, wait up to 3 s, then KILL if it is still there (it has ignored TERM). gptokeyb is stopped the same way.
stop_azahar() {
  pids="$(pidof azahar) $(pidof gptokeyb)"
  [ "$pids" = " " ] && return 0
  kill -TERM $pids 2>/dev/null
  i=0; while [ $i -lt 3 ]; do
    alive=; for p in $pids; do kill -0 $p 2>/dev/null && alive=1; done
    [ -z "$alive" ] && return 0
    sleep 1; i=$((i + 1))
  done
  for p in $pids; do kill -0 $p 2>/dev/null && kill -KILL $p 2>/dev/null; done
}
trap 'stop_azahar; systemctl start essway' EXIT
# Window placement (rules apply to windows created after this). Top = main window "Azahar <ver> [| game]" on workspace 1
# (DSI-2); bottom = "Azahar" on HOME / "... | Secondary Window" in a game, on workspace 2 (DSI-1).
# A panel left off (DPMS or bl_power) makes HOME look black: turn every output and backlight on before launching.
swaymsg 'output * power on' >/dev/null
for bl in /sys/class/backlight/*/bl_power; do [ -e "$bl" ] && echo 0 > "$bl"; done
swaymsg 'for_window [app_id="org.azahar_emu.Azahar"] move container to workspace 1, fullscreen enable' >/dev/null
swaymsg 'for_window [app_id="org.azahar_emu.Azahar" title="^Azahar$"] move container to workspace 2, fullscreen enable' >/dev/null
swaymsg 'for_window [app_id="org.azahar_emu.Azahar" title="Secondary Window$"] move container to workspace 2, fullscreen enable' >/dev/null
# libmali's Wayland WSI intermittently hands Azahar an empty surface-format list at start (assert in
# vk::SurfaceFormatKHR vector, about 1 launch in 4); a relaunch works, so retry when it dies within 20 s.
# `timeout` on start_azahar.sh would leave azahar itself running (it only signals the script), so kill azahar by PID.
cd /storage
now() { cut -d. -f1 /proc/uptime; }
end=$(( $(now) + ${1:-300} ))
for try in 1 2 3 4; do
  t=$(now)
  /usr/bin/start_azahar.sh "${2:-$APP}" 3ds &
  while [ "$(now)" -lt "$end" ] && kill -0 $! 2>/dev/null; do sleep 1; done
  if kill -0 $! 2>/dev/null; then stop_azahar; break; fi   # time is up
  [ $(( $(now) - t )) -gt 20 ] && break
  echo "azahar died in under 20 s (try $try), relaunching" >&2
done
