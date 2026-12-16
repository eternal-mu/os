export SCREEN=720x1080
export RA_CFG='fps_show = "true"
input_driver = "x"
input_pointer_enable = "true"
video_fullscreen = "false"'
tap(){ echo "xdotool mousemove $1 $2; sleep 0.2; xdotool mousedown 1; sleep 0.25; xdotool mouseup 1;"; }
