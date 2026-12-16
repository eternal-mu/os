#!/usr/bin/env bash
# TWiLight Menu++ from a real FAT32 SD *image* (not FolderSync) in our melonDS build, DSi mode. Private scratch only (Mac's own DSi files).
# Needs $HB/dl/twl/sd.img (mkfs.fat -F 32 + mcopy -s of the unpacked TWiLightMenu-DSi.7z; see docs/homebrew.md 2.2).
# Env: WAIT=seconds total (default 900), STEP=seconds between shots (default 60), BOOT=1 direct-boot BOOT.NDS (default), 0 = DSi firmware menu.
# BOOT.NDS is read from $HB/dl/twl/x (the unpacked pack, same bytes as on the image).
# FOLDER=<dir>: FolderSync from that host folder instead of the image (the way EternalOS runs it; the dir is mounted at the same path so symlinks resolve).
# KEYS="45:x 3:x ..." = "<seconds to wait>:<xdotool key>" steps run first (melonDS defaults: x=A z=B Return=Start BackSpace=Select, arrows); then shots every STEP.
# Shots <tag>-N in $HB/shots; the SD image is copied (the original stays clean) and written back to $HB/dl/twl/sd-after.img to inspect what TWiLight wrote.
set -uo pipefail
HB="${HB:-$HOME/eternalos/work/hb-scratch}"; MEL="${MELONDS_OUT:-$HOME/eternalos/work/melonds-out}"; TAG="${1:-twlimg}"
mkdir -p "$HB/shots"
docker run --rm -v "$MEL:/out:ro" -v "$HB:/h" -v "$HOME/eternalos/private-src/ds-dsi:/p:ro" -e WAIT="${WAIT:-900}" -e STEP="${STEP:-60}" -e TAG="$TAG" -e BOOT="${BOOT:-1}" -e KEYS="${KEYS:-}" -e FOLDER="${FOLDER:-}" -v "$HB:$HB" --entrypoint bash eternalos-nds-run -c '
mkdir -p /tmp/cfg/melonDS /tmp/home; FS=false; BOOTNDS=/h/dl/twl/x/BOOT.NDS; if [ -n "$FOLDER" ]; then FS=true; BOOTNDS="$FOLDER/BOOT.NDS"; else cp /h/dl/twl/sd.img /tmp/sd.img; fi
cp /p/biosnds7.bin /p/biosnds9.bin /p/dsfirmware.bin /p/biosdsi7.bin /p/biosdsi9.bin /p/dsifirmware.bin /p/dsinand.bin /tmp/
cat > /tmp/cfg/melonDS/melonDS.toml <<T
[Emu]
ConsoleType = 1
DirectBoot = true
ExternalBIOSEnable = true
[DS]
BIOS9Path = "/tmp/biosnds9.bin"
BIOS7Path = "/tmp/biosnds7.bin"
FirmwarePath = "/tmp/dsfirmware.bin"
[DSi]
BIOS9Path = "/tmp/biosdsi9.bin"
BIOS7Path = "/tmp/biosdsi7.bin"
FirmwarePath = "/tmp/dsifirmware.bin"
NANDPath = "/tmp/dsinand.bin"
[DSi.SD]
Enable = true
ImagePath = "/tmp/sd.img"
ImageSize = 0
ReadOnly = false
FolderSync = $FS
FolderPath = "$FOLDER"
[Instance0]
[Instance0.Keyboard]
A = 88
B = 90
X = 83
Y = 65
L = 81
R = 87
Start = 16777220
Select = 16777219
Up = 16777235
Down = 16777237
Left = 16777234
Right = 16777236
[3D]
Renderer = 0
[Screen]
UseGL = false
VSync = false
T
Xvfb :9 -screen 0 640x800x24 >/dev/null 2>&1 & sleep 2
export DISPLAY=:9 XDG_CONFIG_HOME=/tmp/cfg HOME=/tmp/home QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 LC_ALL=C.UTF-8 LD_LIBRARY_PATH=/out/libs
if [ "$BOOT" = 1 ]; then /out/melonDS "$BOOTNDS" >/tmp/log 2>&1 & else /out/melonDS >/tmp/log 2>&1 & fi
P=$!; n=0; t=0
for k in $KEYS; do sleep ${k%%:*}; W=$(xdotool search --onlyvisible --class melonDS | head -1); xdotool mousemove 120 200; xdotool windowfocus $W 2>/dev/null; xdotool keydown ${k#*:}; sleep 0.6; xdotool keyup ${k#*:}; sleep 1; n=$((n+1)); import -window root -crop 256x400+0+0 /h/shots/$TAG-k$n.png; done
while [ $t -lt $WAIT ]; do sleep $STEP; t=$((t+STEP)); n=$((n+1)); import -window root -crop 256x400+0+0 /h/shots/$TAG-$n.png; kill -0 $P 2>/dev/null || { echo died_at=$t; break; }; done
kill -0 $P 2>/dev/null && echo alive=1 || echo alive=0
cp /tmp/cfg/melonDS/melonDS.toml /h/shots/$TAG.toml; sync; kill $P 2>/dev/null; sleep 2; [ -n "$FOLDER" ] || cp /tmp/sd.img /h/dl/twl/sd-after.img
cp /tmp/log /h/shots/$TAG.log; grep -v -E "ALSA|Failed to open" /tmp/log | tail -6 | cut -c1-160'
