#!/bin/bash
# Way back in over the USB cable when a boot of ours has no ssh (sysbridge/rescue.py, unit eternalos-rescue.service: port 2222, same key as ssh, USB link only).
#   tools/rescue.sh status | logs [N] [unit ...] | reboot | reboot-rocknix | disarm | extend N        (Linux workstation; the RG DS is `rgds-rocknix` in ~/.ssh/config)
# Same path as `ssh rgds-rocknix` (the gadget-proxy ProxyCommand finds the link-local address; the zone changes per boot). When RESCUE_LOCK names a
# lock file the call waits on it (RESCUE_NOLOCK=1 skips it when rescuing a stuck device). Retries a few times: the gadget re-enumerates on reboot.
# Not through a port-forwarded session that only reaches the device's sshd (port 22): run this from the machine the device is plugged into.
# The rescue host key is not pinned (key-only login on a point-to-point cable; the key changes when /data is wiped).
set -u
DEV=${RESCUE_HOST:-rgds-rocknix}; PORT=${RESCUE_PORT:-2222}; TRIES=${RESCUE_TRIES:-4}; LOCK=${RESCUE_LOCK:-}
usage() { echo "usage: $0 status | logs [N] [unit ...] | reboot | reboot-rocknix | disarm | extend N" >&2; exit 2; }
[ $# -ge 1 ] || usage
case $1 in
  status|reboot|reboot-rocknix|disarm) [ $# -eq 1 ] || usage;;
  extend) [ $# -eq 2 ] || usage; case $2 in *[!0-9]*|"") usage;; esac;;
  logs) shift; for a in "$@"; do case $a in *[!A-Za-z0-9_.@-]*|-*) usage;; esac; done; set -- logs "$@";;
  *) usage;;
esac
SSH=(ssh -p "$PORT" -o BatchMode=yes -o ConnectTimeout=8 -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o HostKeyAlias=rgds-rescue -o LogLevel=ERROR "$DEV" "$*")
[ -z "${BENCH_SSH_HOST:-}" ] || { echo "rescue.sh: inside a forwarded session only port 22 reaches the device; run this from the machine it is plugged into" >&2; exit 69; }
rc=1
for i in $(seq "$TRIES"); do
  if [ -n "${RESCUE_NOLOCK:-}" ] || [ -z "$LOCK" ]; then "${SSH[@]}"; rc=$?; else flock -w 1800 "$LOCK" "${SSH[@]}"; rc=$?; fi
  [ $rc -ne 255 ] && exit $rc
  echo "rescue.sh: no answer on $DEV:$PORT (try $i/$TRIES)" >&2; [ "$i" -lt "$TRIES" ] && sleep 5
done
echo "rescue.sh: unreachable. Cycle the USB port (), check the cable, then Kyle's power-button hold." >&2; exit $rc
