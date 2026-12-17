#!/bin/bash
# Updates against the REAL host (GitHub releases on eternal-mu/docs), in the VM: the guest's own OTA engine (python3 -m ota, a file-backed slot
# simulation, device name qemu-vm) fetches a TEST release over HTTPS, redirects and all.
#   1  this script builds a small release (random 8 MiB system + 1 MiB boot, signed with the public TEST key) and publishes it with
#      `tools/ota-make-release github --tag eternalos-ota-test-<n> --prerelease`: one release of its own, never ch-beta / ch-stable / an rc release
#   2  guest, beta channel: sees the newer release (version, notes), downloads it over HTTPS, verifies, stages into slot b
#   3  guest, stable channel pointed at the same manifest: refused (the manifest says beta), nothing staged
#   4  guest, stable channel at the real ch-stable URL of the repo: nothing newer is offered (there is no stable release)
#   5  a release whose system image fails its signed hash (broken blob) is refused and slot b is left as it was
#   6  the test release is deleted again (only the tags this run created)
# The guest trusts the TEST public key because this script writes it into the guest's trust file (the image's own ota-pubkeys is untouched).
#   ETERNALOS_WORK=<dir> tests/ota-github-vm.sh        needs: gh logged in with write access to eternal-mu/docs, the Mac's shared image (ETERNALOS_WORK/out/eternalos.img)
cd "$(dirname "$0")/.." && export R=${R:-${ETERNALOS_WORK:+$ETERNALOS_WORK/ota-gh-vm}} && R=${R:?ETERNALOS_WORK} && mkdir -p "$R/out"
SRC=${SRC_IMG:-$ETERNALOS_WORK/out/eternalos.img}
[ -s "$R/out/eternalos.img" ] || { cp -c "$SRC" "$R/out/eternalos.img" 2>/dev/null || cp "$SRC" "$R/out/eternalos.img"; }
export IMG=$R/out/eternalos.img QEMU_EXTRA="${QEMU_EXTRA:--nic user}"
source tests/lib.sh; FAILED=0; REPO=eternal-mu/docs
W=$(mktemp -d /tmp/ota-gh.XXXXXX); N=$(date +%s); TAGS=()
cleanup() { for t in "${TAGS[@]}"; do gh release delete "$t" -R $REPO --cleanup-tag --yes >/dev/null 2>&1; done; vm_down; find "${W:?}" -mindepth 1 -delete; rmdir "$W"; }
trap cleanup EXIT
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
BUILD=$((N % 900000 + 2000))
mk() { # mk NAME VERSION BUILD [broken]: a signed release dir under $W/NAME (channel beta)
  head -c 8388608 /dev/urandom > $W/$1.sys; head -c 1048576 /dev/urandom > $W/$1.boot
  tools/ota-make-release build --out $W/$1 --channel beta --version "$2" --build "$3" --notes "GitHub loop test" --system $W/$1.sys --boot qemu-vm=$W/$1.boot --test-key >/dev/null
}
mk good 0.1.1 $BUILD
TAG1=eternalos-ota-test-$N; TAGS+=($TAG1)
tools/ota-make-release github --dir $W/good --channel beta --repo $REPO --test-key --tag $TAG1 --prerelease | tail -1
check "published: a pre-release of its own with the manifest, its signature and two blobs" '[ "$(gh release view $TAG1 -R $REPO --json isPrerelease,assets --jq "[.isPrerelease, (.assets|length)]" | tr -d "[] ")" = "true,4" ]'
URL1=https://github.com/$REPO/releases/download/$TAG1/manifest.json
# a second release whose system blob is damaged after signing: the hash in the signed manifest no longer matches the asset
mk bad 0.1.2 $((BUILD+1))
python3 - $W/bad <<'E'
import glob, os, sys
for f in glob.glob(sys.argv[1] + "/beta/blobs/*.img"):
    with open(f, "r+b") as fh: fh.seek(4096); fh.write(b"DAMAGED-AFTER-SIGNING")
E
TAG2=eternalos-ota-test-$N-bad; TAGS+=($TAG2)
# publish() refuses a blob that does not match its manifest, so upload the damaged one by hand into a release of the same shape
python3 - $W/bad $TAG2 $REPO <<'E'
import json, os, subprocess, sys, base64
sys.path.insert(0, ".")
from ota import github, ed25519
from ota.testkey import TEST_SEED
d, tag, repo = sys.argv[1:4]
m = json.load(open(d + "/beta/manifest.json"))
files = []
for p in [m["system"], *m["boot"].values()]:
    name = os.path.basename(p["url"]); files.append(d + "/beta/blobs/" + name); p["url"] = github.asset_url(repo, tag, name)
raw = json.dumps(m, indent=1, sort_keys=True).encode()
open(d + "/manifest.json", "wb").write(raw); open(d + "/manifest.json.sig", "w").write(base64.b64encode(ed25519.sign(TEST_SEED, raw)).decode() + "\n")
subprocess.run(["gh", "release", "create", tag, "--repo", repo, "--title", tag, "--notes", "Test build.", "--prerelease", *files, d + "/manifest.json", d + "/manifest.json.sig"], check=True, capture_output=True)
E
URL2=https://github.com/$REPO/releases/download/$TAG2/manifest.json
PUB=$(python3 -c "import sys; sys.path.insert(0,'.'); from ota.testkey import TEST_PUBLIC; print(TEST_PUBLIC.hex())")

vm_up | tail -1; sleep 5
gx 'for i in /sys/class/net/*; do n=$(basename $i); [ $n = lo ] || { ip link set $n up; ip addr add 10.0.2.15/24 dev $n; ip route add default via 10.0.2.2; }; done; echo "nameserver 10.0.2.3" > /etc/resolv.conf; ip -4 addr | grep -c "10.0.2.15"' | tail -1
check "guest reaches github.com over HTTPS" "gx 'python3 -c \"import urllib.request as u; print(u.urlopen(\\\"https://github.com\\\").status)\"' | tail -1 | grep -q 200"
GT=$(python3 - <<P
import base64
t='''
import hashlib, json, os, sys
sys.path.insert(0, "/opt/eternalos")
from ota.bootctl import FakeBootControl
d = "/tmp/otag"; os.makedirs(d, exist_ok=True)
bc = FakeBootControl(d + "/disk", slot_size=16 << 20)
v1s, v1b = b"system-v1" * 1000, b"boot-v1" * 1000
open(bc.target("system", "a"), "r+b").write(v1s); open(bc.target("boot", "a"), "r+b").write(v1b)
h = lambda b: hashlib.sha256(b).hexdigest()
json.dump({"version": "0.1.0", "build": 10, "system_sha256": h(v1s), "boot_sha256": h(v1b), "boot_rev": 1}, open(d + "/release.json", "w"))
open(d + "/pubkeys", "w").write("%PUB%" + chr(10))
def cfg(name, beta, stable):
    json.dump({"manifest_url": {"beta": beta, "stable": stable}, "allow_http": False, "pubkeys": d + "/pubkeys", "state_dir": d + "/state-" + name, "release": d + "/release.json",
               "bootctl": {"type": "fake", "root": d + "/disk", "slot_size": 16 << 20}}, open(d + "/ota-" + name + ".json", "w"))
real_stable = "https://github.com/%REPO%/releases/download/ch-stable/manifest.json"
cfg("good", "%URL1%", real_stable)
cfg("mismatch", "%URL1%", "%URL1%")
cfg("bad", "%URL2%", real_stable)
'''
print(base64.b64encode(t.replace("%PUB%","$PUB").replace("%URL1%","$URL1").replace("%URL2%","$URL2").replace("%REPO%","$REPO").encode()).decode())
P
)
gx "echo $GT | base64 -d > /tmp/otag.py && python3 /tmp/otag.py && echo setup-ok" | tail -1
OTA() { gx -t "$2" "cd /opt/eternalos && python3 -m ota --config /tmp/otag/ota-$1.json $3" | tr -d '\r'; }
slotb() { gx "head -c 8388608 /tmp/otag/disk/system_b.img | sha256sum" | tail -1 | cut -c1-64; }
B0=$(slotb)
OTA good 60 channel beta >/dev/null; OTA bad 60 channel beta >/dev/null   # a config starts on its default channel (stable)
O=$(OTA good 120 check); echo "$O" | grep -E '"(available|version|notes)"' | head -3
check "beta: the device sees the newer test release (0.1.1) with its notes" 'echo "$O" | grep -q "\"available\": true" && echo "$O" | grep -q "0.1.1" && echo "$O" | grep -q "GitHub loop test"'
O=$(OTA bad 120 apply); echo "$O" | grep -E 'error|detail' | head -2
check "a blob damaged after signing is refused (hash mismatch)" 'echo "$O" | grep -q "\"ok\": false"'
check "the refused update left slot b untouched" '[ "$(slotb)" = "$B0" ]'
OTA mismatch 60 channel stable >/dev/null; O=$(OTA mismatch 120 check); echo "$O" | grep -E 'error|detail' | head -2
check "stable pointed at a beta manifest: refused (channel mismatch), nothing offered" 'echo "$O" | grep -q "\"ok\": false"'
OTA good 60 channel stable >/dev/null; O=$(OTA good 120 check); echo "$O" | head -8
check "stable at the real ch-stable URL: no update is offered (there is no stable release, or none newer)" 'echo "$O" | grep -q "\"available\": false" || echo "$O" | grep -q "\"ok\": false"'
OTA good 60 channel beta >/dev/null
O=$(OTA good 300 apply); echo "$O" | grep -E '"(slot|reboot_required)"|error' | head -3
check "beta: download over HTTPS (redirects), verify, stage into slot b and switch" 'echo "$O" | grep -q "\"reboot_required\": true" && echo "$O" | grep -q "\"slot\": \"b\""'
check "slot b holds the release system image byte for byte" '[ "$(slotb)" = "$(sha256sum $W/good.sys | cut -c1-64)" ]'
gx 'cd /opt/eternalos && python3 -c "from ota.bootctl import FakeBootControl as F; print(F(\"/tmp/otag/disk\").reboot())"' | tail -1
OTA good 60 good >/dev/null; O=$(OTA good 60 status); echo "$O" | grep -E '"(version|slot|state)"' | head -3
check "after the reboot the device runs 0.1.1 from slot b and confirmed it" 'echo "$O" | grep -q "\"version\": \"0.1.1\"" && echo "$O" | grep -q "\"slot\": \"b\""'
[ $FAILED = 0 ] && echo "ota-github-vm: ALL PASS" || { echo "ota-github-vm: FAILURES"; exit 1; }
