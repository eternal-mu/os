#!/usr/bin/env bash
# usage: ra-sway.sh <tag> <ds|dsi> <native|direct> <secs> <content> ; headless sway with two stacked 640x480 outputs (like docs/screens.md), RA floating across both
set -u
T=$1; CM=$2; BM=$3; SEC=$4; CONTENT=$5; H=$HOME/spike-ra; C=$H/cfg/$T; mkdir -p $C $H/shots $H/logs
OPT="$H/home/.config/retroarch/config/melonDS DS"; mkdir -p "$OPT"
cat > "$OPT/melonDS DS.opt" <<CFG
melonds_console_mode = "$CM"
melonds_boot_mode = "$BM"
melonds_render_mode = "software"
melonds_jit_enable = "disabled"
melonds_show_bios_warnings = "disabled"
${CORE_OPTS:-}
CFG
cat > $C/retroarch.cfg <<CFG
system_directory = "$H/system"
savefile_directory = "$H/saves"
libretro_directory = "$H/dl"
video_driver = "gl"
audio_driver = "null"
audio_enable = "false"
video_vsync = "false"
log_verbosity = "true"
cheevos_enable = "false"
config_save_on_exit = "false"
video_fullscreen = "false"
video_scale_integer = "false"
video_aspect_ratio_auto = "false"
aspect_ratio_index = "21"
video_window_opacity = "100"
video_window_show_decorations = "false"
${RA_CFG:-}
CFG
cat > $C/sway.conf <<CFG
output HEADLESS-1 mode 640x480 pos 0 0
output HEADLESS-2 mode 640x480 pos 0 480
default_border none
for_window [app_id="com.libretro.RetroArch"] floating enable, border none, move absolute position 0 0, resize set 640 960
CFG
cat > $C/inner.sh <<INNER
export XDG_RUNTIME_DIR=$H/xdg; mkdir -p \$XDG_RUNTIME_DIR; chmod 700 \$XDG_RUNTIME_DIR
export LIBGL_ALWAYS_SOFTWARE=1 __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json MESA_LOADER_DRIVER_OVERRIDE=swrast
export WLR_BACKENDS=headless WLR_HEADLESS_OUTPUTS=2 WLR_RENDERER=pixman WLR_LIBINPUT_NO_DEVICES=1 HOME=$H/home XDG_CONFIG_HOME=$H/home/.config
sway --unsupported-gpu -c $C/sway.conf >$H/logs/$T.sway.log 2>&1 &
S=\$!; sleep 2
export SWAYSOCK=\$(ls \$XDG_RUNTIME_DIR/sway-ipc.* | head -1)
export WAYLAND_DISPLAY=\$(ls \$XDG_RUNTIME_DIR | grep -E '^wayland-[0-9]+\$' | head -1)
LD_LIBRARY_PATH=$H/squashfs-root/usr/lib $H/squashfs-root/usr/bin/retroarch -L $H/dl/melondsds_libretro.so --config $C/retroarch.cfg --verbose --log-file $H/logs/$T.log ${RA_ARGS:-} "$CONTENT" &
P=\$!
sleep 4; swaymsg -s \$SWAYSOCK '[app_id="com.libretro.RetroArch"] floating enable, resize set 640 960, move absolute position 0 0' >$H/logs/$T.swaymsg 2>&1; sleep $SEC
grim -o HEADLESS-1 $H/shots/${T}_top.png; grim -o HEADLESS-2 $H/shots/${T}_bot.png
swaymsg -s \$SWAYSOCK -t get_tree 2>&1 | head -c 300 > $H/logs/$T.treeraw; swaymsg -s \$SWAYSOCK -t get_tree | python3 -c "import json,sys
t=json.load(sys.stdin)
def w(n):
  for c in n.get('nodes',[])+n.get('floating_nodes',[]):
    if c.get('app_id'): print(c['app_id'],c['rect'],c.get('shell'))
    w(c)
w(t)" > $H/logs/$T.tree
kill \$P; kill \$S; wait 2>/dev/null
INNER
unshare -rn bash -c "ip link set lo up; bash $C/inner.sh"
