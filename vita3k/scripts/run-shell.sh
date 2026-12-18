#!/bin/bash
# usage: [V3K_TITLE=ID] run-shell.sh SECS LOG
# Boot the real SceShell (installed as scratch title SHELL0001, see README) for SECS seconds in
# Xvfb with software Vulkan. V3K_AUTOSHOT=2 saves a Vita3K screenshot every 2 s under
# $V3K_HOME/xdg/Vita3K/screenshots/ (private; never publish).
. "$(dirname "$0")/common.sh"
secs=${1:-30}; log=${2:-$V3K_HOME/shell.log}
mkdir -p "$V3K_HOME/xdg" "$V3K_HOME/xdgc" "$V3K_HOME/xdgcache"
timeout $((secs+30)) podman run --rm --userns=keep-id --device /dev/dri -v "$V3K_HOME":/w:Z -v "$V3K_FW_DIR":/fw:ro,Z \
  -e HOME=/tmp -e SDL_AUDIODRIVER=dummy -e V3K_AUTOSHOT=${V3K_AUTOSHOT:-2} -e V3K_TRACE_ARGS -e V3K_TRACE_IMPORTS -e V3K_DUMP_ELFS -e V3K_LOG_NIDS -e V3K_TRACE_REG -e V3K_REG_INT -e V3K_PEEK -e V3K_HOOKPC -e V3K_COVER -e V3K_POKE -e V3K_THREADS -e V3K_TRACE_LW -e V3K_FULL_FAULT -e V3K_WAITMEM -e V3K_HOOKMEM -e V3K_POLLMEM -e V3K_TEXDUMP -e V3K_TEXDUMP_DIR -e V3K_MEMDUMP -e V3K_APPRET -e V3K_PVF -e V3K_LOG_ARGS -e V3K_PAD -e V3K_TOUCH -e V3K_HOME_APP -e V3K_LOG_SHUTDOWN -e V3K_DRAWDUMP \
  -e XDG_DATA_HOME=/w/xdg -e XDG_CONFIG_HOME=/w/xdgc -e XDG_CACHE_HOME=/w/xdgcache -e XDG_RUNTIME_DIR=/tmp/xr \
  -e VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/lvp_icd.json localhost/v3k-build bash -c \
  "mkdir -p /tmp/xr && chmod 700 /tmp/xr; cd $V3K_BIN && timeout $secs xvfb-run -a -s '-screen 0 1280x720x24' ./Vita3K --frontend sdl -r ${V3K_TITLE:-SHELL0001}" > "$log" 2>&1
echo exit=$?
