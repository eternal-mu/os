#!/bin/bash
# Release loop in the Linux VM: tools/release builds signed releases, a local range server serves them, and the guest (the real
# image's Python + ota/ engine, a file-backed slot simulation, device.json name qemu-vm) on the "previous image" checks, downloads,
# verifies, stages and switches; then a reboot, mark-good, status. A release signed by another key must be refused.
# Own VM dir (R) and a user-mode NIC so it never touches the shared test VM's sockets. The image is read-only here (snapshot).
cd "$(dirname "$0")/.." && export R=${R:-/tmp/eternalos-ota-vm} && mkdir -p "$R/out" && export IMG=${IMG:-/mnt/build/eternalos/out/eternalos.img}
export QEMU_EXTRA="${QEMU_EXTRA:--nic user}"
source tests/lib.sh; FAILED=0; PORT=${PORT:-18765}; W=$(mktemp -d /tmp/ota-rel.XXXXXX)
trap 'kill $SRV 2>/dev/null; vm_down; find "${W:?}" -mindepth 1 -delete; rmdir "$W"' EXIT
mkseed() { python3 -c "import os,sys; fd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); os.write(fd,sys.argv[2].encode()); os.close(fd)" "$1" "$2"; }
S1=$(python3 -c "import hashlib; print(hashlib.sha256(b'ota-release-vm-key-1').hexdigest())")
S2=$(python3 -c "import hashlib; print(hashlib.sha256(b'ota-release-vm-key-2').hexdigest())")
mkseed $W/k1 $S1; mkseed $W/k2 $S2
PUB1=$(python3 -c "import sys; sys.path.insert(0,'.'); from ota import ed25519; print(ed25519.public_key(bytes.fromhex('$S1')).hex())")
{ echo "# vm test key"; echo $PUB1; } > $W/trust1
mkdir -p $W/sys2/etc; echo "eternalos 2" > $W/sys2/etc/os-release; head -c 300000 /dev/urandom > $W/sys2/blob
mksquashfs $W/sys2 $W/system-2.img -noappend -quiet -no-progress >/dev/null; mkfs.vfat -C $W/boot.img 256 >/dev/null
rel() { tools/release build --channel stable --version 0.2.0 --build 20 --notes "VM loop release" --system $W/system-2.img --boot qemu-vm=$W/boot.img --out "$1" --key "$2" >/dev/null; }
rel $W/dist $W/k1; rel $W/dist-bad $W/k2
check "release tool: channel verifies against the trust store" 'tools/release verify --out $W/dist --channel stable --trust $W/trust1 >/dev/null'
check "release tool: other-key channel does not verify" '! tools/release verify --out $W/dist-bad --channel stable --trust $W/trust1 >/dev/null 2>&1'
python3 -c "
import sys, time; sys.path.insert(0, '$PWD'); from ota import release
a = release.serve('$W/dist/channels', $PORT); b = release.serve('$W/dist-bad/channels', $((PORT+1))); time.sleep(900)" & SRV=$!
sleep 1
vm_up; sleep 5
gx 'for i in /sys/class/net/*; do n=$(basename $i); [ $n = lo ] || { ip link set $n up; ip addr add 10.0.2.15/24 dev $n; ip route add default via 10.0.2.2; }; done; ip -4 addr | grep -c "10.0.2.15"' | tail -1
check "guest reaches the host release server" "gx 'python3 -c \"import urllib.request as u; print(u.urlopen(\\\"http://10.0.2.2:$PORT/stable/latest.json\\\").status)\"' | tail -1 | grep -q 200"
GT=$(python3 - <<P
import base64
t='''
import hashlib, json, os, sys
sys.path.insert(0, "/opt/eternalos")
from ota.bootctl import FakeBootControl
d = "/tmp/otat"; os.makedirs(d, exist_ok=True)
bc = FakeBootControl(d + "/disk", slot_size=4 << 20)
v1s, v1b = b"system-v1" * 1000, b"boot-v1" * 1000
open(bc.target("system", "a"), "r+b").write(v1s); open(bc.target("boot", "a"), "r+b").write(v1b)
h = lambda b: hashlib.sha256(b).hexdigest()
json.dump({"version": "0.1.0", "build": 10, "system_sha256": h(v1s), "boot_sha256": h(v1b), "boot_rev": 1}, open(d + "/release.json", "w"))
open(d + "/pubkeys", "w").write("%PUB%" + chr(10))
for tag, port in (("ok", %PORT%), ("bad", %PORT1%)):
    json.dump({"manifest_url": {c: "http://10.0.2.2:%d/%s/manifest.json" % (port, c) for c in ("stable", "beta")}, "allow_http": True, "pubkeys": d + "/pubkeys", "state_dir": d + "/state-" + tag, "release": d + "/release.json",
               "bootctl": {"type": "fake", "root": d + "/disk", "slot_size": 4 << 20}}, open(d + "/ota-" + tag + ".json", "w"))
'''
print(base64.b64encode(t.replace("%PUB%","$PUB1").replace("%PORT1%","$((PORT+1))").replace("%PORT%","$PORT").encode()).decode())
P
)
gx "echo $GT | base64 -d > /tmp/otat.py && python3 /tmp/otat.py && echo setup-ok" | tail -3
check "guest fixture (slot a = previous image, key, config)" 'gx "ls /tmp/otat/ota-ok.json" >/dev/null'
OTA() { gx -t "$2" "cd /opt/eternalos && python3 -m ota --config /tmp/otat/ota-$1.json $3" | tr -d '\r'; }
O=$(OTA bad 60 check); echo "$O" | grep -E 'error' | head -2
check "release signed by another key: guest refuses (bad_signature)" 'echo "$O" | grep -q bad_signature'
O=$(OTA ok 60 check); echo "$O" | grep -E '"(version|available)"|notes' | head -4
check "guest sees 0.2.0 with the changelog" 'echo "$O" | grep -q "\"available\": true" && echo "$O" | grep -q "VM loop release"'
O=$(OTA ok 120 apply); echo "$O" | grep -E '"(slot|reboot_required)"' | head -3
check "download, verify, stage into slot b and switch" 'echo "$O" | grep -q "\"reboot_required\": true" && echo "$O" | grep -q "\"slot\": \"b\""'
SZ=$(stat -c %s $W/system-2.img)
check "slot b holds the release system image byte for byte" '[ "$(gx "head -c $SZ /tmp/otat/disk/system_b.img | sha256sum" | tail -1 | cut -c1-64)" = "$(sha256sum $W/system-2.img | cut -c1-64)" ]'
gx 'cd /opt/eternalos && python3 -c "from ota.bootctl import FakeBootControl as F; print(F(\"/tmp/otat/disk\").reboot())"' | tail -1
OTA ok 60 good >/dev/null; O=$(OTA ok 60 status); echo "$O" | grep -E '"(version|slot|state)"' | head -3
check "after the reboot the device runs 0.2.0 from slot b and confirmed it" 'echo "$O" | grep -q "\"version\": \"0.2.0\"" && echo "$O" | grep -q "\"slot\": \"b\""'
[ $FAILED = 0 ] && echo "ota-release: ALL PASS" || { echo "ota-release: FAILURES"; exit 1; }
