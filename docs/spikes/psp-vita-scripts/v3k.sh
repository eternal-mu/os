#!/bin/bash
# wrapper: Vita3K (AppImage extracted) with a private data dir, inside a nested headless gamescope
export XDG_DATA_HOME=$HOME/private/vita-spike/xdg XDG_CONFIG_HOME=$HOME/private/vita-spike/xdgc
exec $HOME/private/vita-spike/v3k/squashfs-root/AppRun "$@"
