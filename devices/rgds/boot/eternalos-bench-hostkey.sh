#!/bin/sh
# Bench tries only (flag /flash/eternalos/bench-mute): our dropbear answers with ROCKNIX's own ssh host key, so the bench lease (which pins the key of
# rgds-rocknix, StrictHostKeyChecking yes) accepts it. The key is READ from ROCKNIX's /storage/.cache/ssh (never written there), converted with
# dropbearconvert and put where the usbnet fallback dropbear and sysbridge's eternalos-ssh read their host key. Nothing here without the flag; no flag ships in a card.
# Overridable for tests: ETERNALOS_HK_SRC, ETERNALOS_HK_DST (space separated), ETERNALOS_HK_CONVERT.
SRC=${ETERNALOS_HK_SRC:-/run/eternalos/storage/.cache/ssh/ssh_host_ed25519_key}
DST=${ETERNALOS_HK_DST:-/data/ssh/host_ed25519 /var/lib/eternalos/dev/host_ed25519}
CONV=${ETERNALOS_HK_CONVERT:-dropbearconvert}
[ -r "$SRC" ] || { echo "eternalos-bench-hostkey: no ROCKNIX host key at $SRC; ours stays"; exit 0; }
tmp=$(mktemp) || exit 0
if ! "$CONV" openssh dropbear "$SRC" "$tmp" >/dev/null 2>&1 || [ ! -s "$tmp" ]; then
  echo "eternalos-bench-hostkey: conversion failed; ours stays"; rm -f "$tmp"; exit 0
fi
for d in $DST; do
  mkdir -p "$(dirname "$d")" && cp "$tmp" "$d.new" && chmod 600 "$d.new" && mv "$d.new" "$d" && echo "eternalos-bench-hostkey: $d now carries the ROCKNIX host key"
done
rm -f "$tmp"
exit 0
