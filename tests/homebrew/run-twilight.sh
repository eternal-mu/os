#!/usr/bin/env bash
# TWiLight Menu++ (DSi pack, extracted under $HB/dl/twl/x) booted in our melonDS build in DSi mode, DSi SD = a copy of that folder (FolderSync).
# Private scratch only: uses the Mac's own DSi BIOS/firmware/NAND (read-only mount, copied inside the container). Optional $1: a .nds from $HB/dl to
# put in roms/nds first; then the script taps through the menu (Start/A) to try a launch. Shots <tag>-N every 20 s up to 6, in $HB/shots.
set -uo pipefail
HB="${HB:-$HOME/eternalos/work/hb-scratch}"; MEL="${MELONDS_OUT:-$HOME/eternalos/work/melonds-out}"; GAME="${1:-}"; TAG="${2:-twl}"
mkdir -p "$HB/shots"
docker run --rm -v "$MEL:/out:ro" -v "$HB:/h" -v "$HOME/eternalos/private-src/ds-dsi:/p:ro" -e SL="${SLEEP:-20}" -e GAME="$GAME" -e TAG="$TAG" --entrypoint bash eternalos-nds-run -c '
mkdir -p /tmp/cfg/melonDS /tmp/home /tmp/sd; cp -r /h/dl/twl/x/. /tmp/sd/; [ -n "$GAME" ] && cp "/h/dl/$GAME" /tmp/sd/roms/nds/game.nds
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
FolderSync = true
FolderPath = "/tmp/sd"
ReadOnly = false
[3D]
Renderer = 0
[Screen]
UseGL = false
VSync = false
T
Xvfb :9 -screen 0 640x800x24 >/dev/null 2>&1 & sleep 2
export DISPLAY=:9 XDG_CONFIG_HOME=/tmp/cfg HOME=/tmp/home QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 LC_ALL=C.UTF-8 LD_LIBRARY_PATH=/out/libs
/out/melonDS /tmp/sd/BOOT.NDS >/tmp/log 2>&1 & P=$!
for i in 1 2 3; do sleep $SL; import -window root -crop 256x400+0+0 /h/shots/$TAG-$i.png; done
if [ -n "$GAME" ]; then for k in Return Return; do xdotool key x; sleep 1; done; fi
for i in 4 5 6; do sleep $SL; import -window root -crop 256x400+0+0 /h/shots/$TAG-$i.png; done
kill -0 $P 2>/dev/null && echo alive=1 || echo alive=0
grep -v -E "ALSA|Failed to open" /tmp/log | tail -4 | cut -c1-160'
