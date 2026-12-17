#!/bin/bash
# rc -> rc update in the arm64 VM against the REAL published release (read-only: nothing is published, nothing on GitHub changes).
# Boots a test disk built from the OLD rc's system image (image/assemble-disk.sh), and the guest's own OTA engine (python3 -m ota, file-backed A/B
# slot simulation, device profile of the release) takes the NEW rc's manifest over HTTPS on the beta channel: sees it, downloads system + boot,
# verifies, stages into slot b, switches; then a simulated reboot, mark-good, status. Marker files on the data and games volumes must be untouched.
# The release is signed with the TEST key (docs/ota.md), so the guest's trust file is written with that public key (the image's own ota-pubkeys is untouched).
#   ETERNALOS_WORK=<dir> DISK=<old rc's disk-qemu-arm64.qcow2> OLD_VERSION=0.1.0-rc3 OLD_BUILD=103 \
#     NEW_URL=https://github.com/eternal-mu/docs/releases/download/eternalos-rgds-0.1.0-rc4/manifest.json NEW_VERSION=0.1.0-rc4 DEVICE=rgds tests/ota-rc-vm.sh
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=<old rc disk-qemu-arm64.qcow2>}" "${NEW_URL:?NEW_URL=<manifest.json of the new rc>}" "${NEW_VERSION:?}" "${OLD_VERSION:?}" "${OLD_BUILD:?}"
DEVICE=${DEVICE:-rgds}; export R=$ETERNALOS_WORK/ota-rc-vm; mkdir -p "$R"; FAILED=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
export DISK QEMU_EXTRA="${QEMU_EXTRA:--nic user}"
BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
gx 'for i in /sys/class/net/*; do n=$(basename $i); [ $n = lo ] || { ip link set $n up; ip addr add 10.0.2.15/24 dev $n; ip route add default via 10.0.2.2; }; done; echo "nameserver 10.0.2.3" > /etc/resolv.conf; ip -4 addr | grep -c "10.0.2.15"' | tail -1
check "guest reaches github.com over HTTPS" "gx 'python3 -c \"import urllib.request as u; print(u.urlopen(\\\"https://github.com\\\").status)\"' | tail -1 | grep -q 200"
PUB=$(python3 -c "import sys; sys.path.insert(0,'.'); from ota.testkey import TEST_PUBLIC; print(TEST_PUBLIC.hex())")
# user data that must survive: a "setting" on the data volume and a "save" on the games volume (the volumes an update never writes)
gx 'mkdir -p /storage/eternalos/saves /home/kiosk/.config && echo save-1 > /storage/eternalos/saves/rc-marker.sav && echo setting-1 > /home/kiosk/.config/rc-marker.conf && sync' >/dev/null
MARK='cat /storage/eternalos/saves/rc-marker.sav /home/kiosk/.config/rc-marker.conf | sha256sum'
M0=$(gx "$MARK" | tail -1 | cut -c1-64)
GT=$(python3 - <<P
import base64
t='''
import hashlib, json, os, sys
sys.path.insert(0, "/opt/eternalos")
from ota.bootctl import FakeBootControl
d = "/dev/shm/otarc"; os.makedirs(d, exist_ok=True)
bc = FakeBootControl(d + "/disk", slot_size=320 << 20)
# slot a holds what the old rc shipped: its release.json is the image own copy
json.dump({"version": "$OLD_VERSION", "build": $OLD_BUILD, "system_sha256": "0" * 64, "boot_sha256": "0" * 64, "boot_rev": 1}, open(d + "/release.json", "w"))
open(d + "/pubkeys", "w").write("$PUB" + chr(10))
json.dump({"manifest_url": {"beta": "$NEW_URL", "stable": "https://github.com/eternal-mu/docs/releases/download/ch-stable/manifest.json"}, "allow_http": False,
           "pubkeys": d + "/pubkeys", "state_dir": d + "/state", "release": d + "/release.json", "bootctl": {"type": "fake", "root": d + "/disk", "slot_size": 320 << 20}}, open(d + "/ota.json", "w"))
'''
print(base64.b64encode(t.encode()).decode())
P
)
gx "echo $GT | base64 -d > /tmp/otarc.py && python3 /tmp/otarc.py && echo setup-ok" | tail -1
OTA() { local t=$1; shift; gx -t "$t" "cd /opt/eternalos && python3 -m ota --device $DEVICE --config /dev/shm/otarc/ota.json $*" | tr -d '\r'; }
gx 'cat /etc/eternalos/release.json 2>/dev/null | head -c 300' | tail -1
OTA 60 channel beta >/dev/null
O=$(OTA 180 check); echo "$O" | grep -E '"(available|version|build|ok|error|detail)"' | head -5
check "beta: the device sees $NEW_VERSION as newer than $OLD_VERSION" 'echo "$O" | grep -q "\"available\": true" && echo "$O" | grep -q "$NEW_VERSION"'
T0=$(date +%s); O=$(OTA 900 apply); echo "$O" | grep -E '"(slot|reboot_required|ok|error|detail)"' | head -4; echo "apply took $(( $(date +%s)-T0 )) s"
check "download over HTTPS, verify, stage into slot b and switch" 'echo "$O" | grep -q "\"reboot_required\": true" && echo "$O" | grep -q "\"slot\": \"b\""'
SYSH=$(curl -sL "$NEW_URL" | python3 -c "import json,sys; print(json.load(sys.stdin)['system']['sha256'])"); SYSZ=$(curl -sL "$NEW_URL" | python3 -c "import json,sys; print(json.load(sys.stdin)['system']['size'])")
check "slot b holds the release system image byte for byte (signed sha256)" '[ "$(gx "head -c $SYSZ /dev/shm/otarc/disk/system_b.img | sha256sum" | tail -1 | cut -c1-64)" = "$SYSH" ]'
gx 'cd /opt/eternalos && python3 -c "from ota.bootctl import FakeBootControl as F; print(F(\"/dev/shm/otarc/disk\", slot_size=320<<20).reboot())"' | tail -1
OTA 60 good >/dev/null; O=$(OTA 60 status); echo "$O" | grep -E '"(version|build|slot|state)"' | head -4
check "after the reboot the device runs $NEW_VERSION from slot b and confirmed it (mark-good)" 'echo "$O" | grep -q "\"version\": \"$NEW_VERSION\"" && echo "$O" | grep -q "\"slot\": \"b\""'
check "settings and saves (data / games volumes) are untouched" '[ "$(gx "$MARK" | tail -1 | cut -c1-64)" = "$M0" ]'
O=$(OTA 120 check); check "up to date afterwards" 'echo "$O" | grep -q "\"available\": false"'
[ $FAILED = 0 ] && echo "ota-rc-vm: ALL PASS" || { echo "ota-rc-vm: FAILURES"; exit 1; }
