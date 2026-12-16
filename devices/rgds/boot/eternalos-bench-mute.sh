#!/bin/sh
# Bench tries only: with the flag file /flash/eternalos/bench-mute on the card (tryboot.sh creates it; never part of the build output, so never in a public default)
# every playback control of every sound card is set to 0% and muted before the session starts, and again every 4 s for 2 minutes (sysbridge and the
# audio stack restore their remembered volume when they start). The flag is read from the FAT that the initramfs mounted (/run/eternalos/boot).
export PATH=$PATH:/usr/sbin:/sbin; FLAG=${ETERNALOS_BENCH_MUTE_FLAG:-/run/eternalos/boot/eternalos/bench-mute}; ROUNDS=${ETERNALOS_BENCH_MUTE_ROUNDS:-30}; PAUSE=${ETERNALOS_BENCH_MUTE_PAUSE:-4}
[ -e "$FLAG" ] || exit 0
mute_all() {
  for c in $(sed -n 's/^ *\([0-9][0-9]*\) \[.*/\1/p' "${ETERNALOS_ASOUND_CARDS:-/proc/asound/cards}" 2>/dev/null); do
    amixer -c "$c" scontrols 2>/dev/null | sed -n "s/^Simple mixer control '\(.*\)',\([0-9]*\)\$/\1,\2/p" | while IFS= read -r ctl; do
      amixer -c "$c" sget "$ctl" 2>/dev/null | grep -q 'Capabilities:.*\(pvolume\|pswitch\)' || continue
      amixer -c "$c" -q sset "$ctl" 0% >/dev/null 2>&1; amixer -c "$c" -q sset "$ctl" mute >/dev/null 2>&1
    done
  done
  [ -S /run/user/1000/pipewire-0 ] && XDG_RUNTIME_DIR=/run/user/1000 runuser -u kiosk -- wpctl set-volume @DEFAULT_AUDIO_SINK@ 0 >/dev/null 2>&1
  return 0
}
echo "eternalos-bench-mute: flag present, muting every playback control" 2>/dev/null > /dev/kmsg
i=0; while [ $i -lt "$ROUNDS" ]; do mute_all; i=$((i+1)); sleep "$PAUSE"; done
