#!/usr/bin/env bash
# usage: [CORE_OPTS=..] [ACT='sleep 10; xdotool ...'] [CHEEVOS=true|false] ra-run.sh <tag> <ds|dsi> <native|direct> <total-seconds> [content]
# RetroArch + melonDS DS core headless (Xvfb software GL) inside a no-network namespace; records the screen (ffmpeg x11grab 20 fps). Private dir only.
set -u
T=$1; CM=$2; BM=$3; SEC=$4; CONTENT=${5:-}
H=$HOME/spike-ra; C=$H/cfg/$T; mkdir -p "$C" $H/shots $H/logs $H/vid
cat > $C/retroarch.cfg <<CFG
system_directory = "$H/system"
savefile_directory = "$H/saves"
savestate_directory = "$H/saves"
libretro_directory = "$H/dl"
video_driver = "gl"
audio_driver = "null"
audio_enable = "false"
menu_driver = "rgui"
video_fullscreen = "false"
video_vsync = "false"
log_verbosity = "true"
cheevos_enable = "${CHEEVOS:-true}"
cheevos_hardcore_mode_enable = "true"
cheevos_username = "spiketest"
cheevos_password = "spiketest"
cheevos_verbose_enable = "true"
cheevos_start_active = "false"
config_save_on_exit = "false"
pause_nonactive = "false"
quit_press_twice = "false"
video_window_save_positions = "false"
${RA_CFG:-}
CFG
OPT="$H/home/.config/retroarch/config/melonDS DS"; mkdir -p "$OPT"
cat > "$OPT/melonDS DS.opt" <<CFG
melonds_console_mode = "$CM"
melonds_boot_mode = "$BM"
melonds_render_mode = "software"
melonds_jit_enable = "disabled"
melonds_show_bios_warnings = "disabled"
melonds_show_unsupported_features = "disabled"
${CORE_OPTS:-}
CFG
cat > $C/inner.sh <<INNER
export HOME=$H/home XDG_CONFIG_HOME=$H/home/.config
cd $H/home
t0=\$(date +%s.%N)
ffmpeg -loglevel error -y -f x11grab -framerate 20 -video_size ${SCREEN:-512x768} -i \$DISPLAY -c:v libx264 -preset ultrafast -crf 20 $H/vid/$T.mp4 &
F=\$!
sleep 0.3
t1=\$(date +%s.%N)
LD_LIBRARY_PATH=$H/squashfs-root/usr/lib $H/squashfs-root/usr/bin/retroarch -L $H/dl/melondsds_libretro.so --config $C/retroarch.cfg --verbose --log-file $H/logs/$T.log ${RA_ARGS:-} ${CONTENT:+"$CONTENT"} &
P=\$!
echo "ffmpeg_start=\$t0 ra_start=\$t1" > $H/logs/$T.times
( ${ACT:-true} ) &
sleep $SEC
import -window root $H/shots/${T}_end.png
kill \$P 2>/dev/null; sleep 1; kill -INT \$F 2>/dev/null; wait 2>/dev/null
INNER
unshare -rn bash -c "ip link set lo up 2>/dev/null; xvfb-run -n ${XN:-97} -s '-screen 0 ${SCREEN:-512x768}x24 -nolisten tcp' bash $C/inner.sh"
echo done $T
