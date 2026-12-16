#!/bin/bash
# Run on the RG DS (ROCKNIX), under the lock (flock -w 1800 /tmp/device.lock): Azahar's memory per state, in a memory-capped scope.
# usage: azahar-mem.sh <label> <home|game|homegame> [memmax_mb=2300] [game_s=75] [home_s=25]
#   home      the HOME Menu alone
#   game      the test game started directly (ROCKNIX's own Azahar, not our image)
#   homegame  the game, then a HOME press (virtual DualSense, /tmp/padtap.py): HOME over the game
# Writes /tmp/azmem/<label>.{csv,rollup,top}: csv = t_s state pid VmHWM VmRSS RssAnon RssFile RssShmem cg_current cg_peak MemAvail (all kB),
# rollup = /proc/<pid>/smaps_rollup at the end of each state, top = the 12 biggest mappings by Rss at the end of each state.
# The scope (MemorySwapMax=0) means an overrun kills only Azahar; the device keeps running. Never writes a title name: the game is the one
# installed 0004 0000 title that is not ds-os (low id 00d5b100). essway is stopped for the run and started again at the end.
L=${1:?label}; MODE=${2:?mode}; MAX=${3:-2300}; GS=${4:-75}; HS=${5:-25}
export XDG_RUNTIME_DIR=/var/run/0-runtime-dir WAYLAND_DISPLAY=wayland-1 SWAYSOCK=/var/run/0-runtime-dir/sway-ipc.0.sock
NAND=/storage/roms/3ds/azahar/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app
SDT="/storage/roms/3ds/azahar/sdmc/Nintendo 3DS/00000000000000000000000000000000/00000000000000000000000000000000/title/00040000"
GAME=$(ls "$SDT" | grep -vi '^00d5b100$' | head -1); GAME="$SDT/$GAME/content/00000000.app"
O=/tmp/azmem; mkdir -p "$O"; : "${O:?}"; CSV=$O/$L.csv; RU=$O/$L.rollup; TOP=$O/$L.top; : > "$CSV"; : > "$RU"; : > "$TOP"
case $MODE in home) APP=$NAND;; *) APP=$GAME;; esac
[ -e "$APP" ] || { echo "no app: $MODE"; exit 2; }
systemctl stop essway
mkdir -p /storage/.local/share
swaymsg 'output * power on' >/dev/null
for bl in /sys/class/backlight/*/bl_power; do [ -e "$bl" ] && echo 0 > "$bl"; done
swaymsg 'for_window [app_id="org.azahar_emu.Azahar"] move container to workspace 1, fullscreen enable' >/dev/null
swaymsg 'for_window [app_id="org.azahar_emu.Azahar" title="^Azahar$"] move container to workspace 2, fullscreen enable' >/dev/null
swaymsg 'for_window [app_id="org.azahar_emu.Azahar" title="Secondary Window$"] move container to workspace 2, fullscreen enable' >/dev/null
STATE=boot; PID=
az_pid() { pidof azahar | cut -d' ' -f1; }
sample() {
  local p=$(az_pid) t=$(( $(cut -d. -f1 /proc/uptime) - T0 )) cg cur pk av
  [ -n "$p" ] && [ -r /proc/$p/status ] || return 0
  cg=/sys/fs/cgroup$(sed -n 's/^0:://p' /proc/$p/cgroup); cur=$(cat "$cg/memory.current" 2>/dev/null); pk=$(cat "$cg/memory.peak" 2>/dev/null)
  av=$(awk '/^MemAvailable/{print $2}' /proc/meminfo)
  echo "$t $STATE $p $(awk '/^VmHWM/{h=$2}/^VmRSS/{r=$2}/^RssAnon/{a=$2}/^RssFile/{f=$2}/^RssShmem/{s=$2}END{print h,r,a,f,s}' /proc/$p/status) $((${cur:-0}/1024)) $((${pk:-0}/1024)) $av" >> "$CSV"
}
snap() { # end-of-state detail (+ both panels as PNGs in /tmp/azmem when SHOTS=1; they stay on the device, private)
  local p=$(az_pid); [ -n "$p" ] || return 0
  [ -n "${SHOTS:-}" ] && { grim -o DSI-2 "$O/$L-$STATE-top.png"; grim -o DSI-1 "$O/$L-$STATE-bot.png"; } 2>/dev/null
  { echo "== $STATE t=$(( $(cut -d. -f1 /proc/uptime) - T0 ))"; cat /proc/$p/smaps_rollup; } >> "$RU"
  { echo "== $STATE"; awk '/^[0-9a-f]+-[0-9a-f]+ /{name=$6; if(name=="")name="[anon]"; r=$1" "$2" "name} /^Rss:/{if($2>2048)print $2, r}' /proc/$p/smaps | sort -rn | head -12; } >> "$TOP"
}
run_for() { local end=$(( $(cut -d. -f1 /proc/uptime) + $1 )); while [ "$(cut -d. -f1 /proc/uptime)" -lt "$end" ]; do sample; sleep 2; done; snap; }
cleanup() { pids="$(pidof azahar) $(pidof gptokeyb)"; [ "$pids" = " " ] || { kill -TERM $pids 2>/dev/null; sleep 3; kill -KILL $pids 2>/dev/null; }; wait 2>/dev/null; systemctl start essway; }
trap cleanup EXIT
T0=$(cut -d. -f1 /proc/uptime)
cd /storage
systemd-run --scope --quiet --unit="azmem-$L" -p MemoryMax=${MAX}M -p MemorySwapMax=0 -p MemoryAccounting=yes /usr/bin/start_azahar.sh "$APP" 3ds >"$O/$L.log" 2>&1 &
for _ in $(seq 40); do [ -n "$(az_pid)" ] && break; sleep 0.5; done
[ -n "$(az_pid)" ] || { echo "azahar did not start"; exit 3; }
case $MODE in
  home) STATE=home; run_for "$GS";;
  game) STATE=game; run_for "$GS";;
  homegame) STATE=game; run_for "$GS"; STATE=home-over-game; python3 /tmp/padtap.py 0.5 ${PADSEQ:-home:0.3} >/dev/null 2>&1; run_for "$HS";;
esac
alive=$(az_pid); echo "done $L mode=$MODE alive=${alive:-NO (killed or crashed)} oom_kill=$(grep -h oom_kill /sys/fs/cgroup/system.slice/azmem-$L.scope/memory.events 2>/dev/null)"
dmesg | grep -ci 'out of memory\|oom-kill' | sed 's/^/dmesg oom lines: /'
