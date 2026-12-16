#!/bin/sh
# usage: run.sh <nand-file> <tag> <launch:0|1>   (runs in the container; paths are the scratch dir)
sed "s#/w/nand-work.bin#/w/$1#" /w/cfg/melonDS/melonDS.toml > /tmp/c.toml; mkdir -p /tmp/cfg/melonDS; cp /tmp/c.toml /tmp/cfg/melonDS/melonDS.toml
Xvfb :9 -screen 0 640x800x24 >/dev/null 2>&1 &
export DISPLAY=:9 XDG_CONFIG_HOME=/tmp/cfg HOME=/w/home QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1
mkdir -p /w/home /w/shots; sleep 2
/out/melonDS -b always >/w/melon-$2.log 2>&1 &
sleep 25
xdotool mousemove 128 330 click 1; sleep 70
xdotool mousemove 246 391 mousedown 1; sleep 0.5; xdotool mouseup 1; sleep 8
import -window root -crop 256x215+0+185 /w/shots/$2-end.png
if [ "$3" = 1 ]; then
  xdotool mousemove 128 318 mousedown 1; sleep 1; xdotool mouseup 1; sleep 6
  import -window root -crop 256x400+0+0 /w/shots/$2-sel.png
  xdotool mousemove 128 318 mousedown 1; sleep 1; xdotool mouseup 1
  for t in 1 2 3 4 5 6; do sleep 10; import -window root -crop 256x400+0+0 /w/shots/$2-go$t.png; done
fi
touch /w/shots/$2-done
