#!/bin/bash
# USB debugging (adb) end to end on a Linux machine with dummy_hcd + configfs + FunctionFS and stock platform-tools `adb` (needs root):
# gadget up (usbd: NCM + the bridge function), dev.adb.usb on -> `adb devices` lists it, `shell 'echo hi; exit 3'` exits 3, push/pull of 1 MB
# round-trips, `exec-out screencap -p` is a PNG (skipped without a DRM/fb device), turning it off removes the adb device while NCM stays.
# The dummy UDC loops the gadget back into this machine's own host controller, so adb runs where the gadget runs.
#   sudo tests/adb.sh [path/to/ewdbd]      (default: builds third_party/ewdb/build.sh into a temp dir, amd64)
# NOT run on macOS (no dummy_hcd in colima's kernel): the maintainer runs it on Linux. Stops with exit 77 when a prerequisite is missing.
set -u
H=$(cd "$(dirname "$0")/.." && pwd); T=$(mktemp -d); FAILED=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
need() { command -v "$1" >/dev/null || { echo "SKIP: $1 missing"; exit 77; }; }
[ "$(id -u)" = 0 ] || { echo "SKIP: needs root"; exit 77; }
need adb; need python3; need modprobe
cleanup() { [ -n "${USBD:-}" ] && kill "$USBD" 2>/dev/null; [ -f "$T/ewdbd.pid" ] && kill "$(cat "$T/ewdbd.pid")" 2>/dev/null; adb kill-server 2>/dev/null
  sleep 1; umount /dev/usb-ffs/adb /dev/ffs-eternalos 2>/dev/null; find "${T:?}" -mindepth 1 -delete; rmdir "$T"; }
trap cleanup EXIT
modprobe libcomposite; modprobe usb_f_fs; modprobe usb_f_ncm; modprobe dummy_hcd || { echo "SKIP: no dummy_hcd"; exit 77; }
mountpoint -q /sys/kernel/config || mount -t configfs none /sys/kernel/config
EW=${1:-}
if [ -z "$EW" ]; then "$H/third_party/ewdb/build.sh" "$T/ewdb" amd64 >/dev/null || { echo "SKIP: cannot build ewdbd"; exit 77; }; EW=$T/ewdb/ewdbd-amd64; fi

echo "== gadget"
cat > "$T/profile.json" <<J
{"name": "Test Device", "device": "testdev", "usb_bridge": {"model": "t", "roots": {}, "gadget": {"ncm": true, "serial": "adbtest"}}}
J
python3 "$H/usbbridge/usbd.py" --profile "$T/profile.json" > "$T/usbd.log" 2>&1 & USBD=$!
for _ in $(seq 30); do grep -q '^ready' "$T/usbd.log" && break; sleep 0.5; done
check "usbd brought the gadget up (NCM + bridge function)" 'grep -q ^ready "$T/usbd.log" && ls /sys/kernel/config/usb_gadget/eternalos/configs/c.1 | grep -q ncm'
check "adb sees nothing before the toggle" '[ -z "$(adb devices | sed 1d | tr -d "[:space:]")" ]'

echo "== turn on"
cat > "$T/drive.py" <<'P'
import json, os, subprocess, sys, time
sys.path.insert(0, os.path.join(sys.argv[1], "sysbridge")); sys.path.insert(0, sys.argv[1])
from adb import Adb
from store import Store
T, EW, on = sys.argv[2], sys.argv[3], sys.argv[4] == "on"
prof = json.load(open(os.path.join(T, "profile.json")))
store = Store(os.path.join(T, "store.json"))
def run(argv):   # no systemd here: eternalos-adb.service is ewdbd started by hand, like the unit does
    if argv[:3] == ["systemctl", "start", "eternalos-adb.service"]:
        env = dict(os.environ, EWDB_MSOS="1")
        p = subprocess.Popen([EW, "-c", os.path.join(T, "run", "ewdbd.conf")], env=env, stdout=open(os.path.join(T, "ewdbd.log"), "a"), stderr=subprocess.STDOUT)
        open(os.path.join(T, "ewdbd.pid"), "w").write(str(p.pid)); return 0
    if argv[:3] == ["systemctl", "stop", "eternalos-adb.service"]:
        try: os.kill(int(open(os.path.join(T, "ewdbd.pid")).read()), 15)
        except (OSError, ValueError): pass
        return 0
    if argv[:2] == ["systemctl", "is-active"]:
        try: os.kill(int(open(os.path.join(T, "ewdbd.pid")).read()), 0); return 0
        except (OSError, ValueError): return 1
    return subprocess.run(argv).returncode
a = Adb(store, prof, state_dir=os.path.join(T, "state"), run_dir=os.path.join(T, "run"), runner=run)
store.set("dev.adb.usb", on)
a.reconcile()
print(json.dumps(a.status()))
P
check "sysbridge's Adb reports running" 'grep -q "\"running\": true" "$T/on.json"'
for _ in $(seq 20); do adb devices | grep -q 'device$' && break; sleep 1; done
check "adb devices lists the device" 'adb devices | grep -q "device$"'
check "serial is the gadget's" 'adb devices | grep -q adbtest'

echo "== shell, exit code"
OUT=$(adb shell 'echo hi; exit 3' 2>&1); RC=$?
check "shell prints hi" '[ "$OUT" = hi ]'
check "shell exit code is 3" '[ $RC = 3 ]'

echo "== push / pull 1 MB"
head -c 1048576 /dev/urandom > "$T/blob"
adb push "$T/blob" /tmp/adb-blob >/dev/null 2>&1; adb pull /tmp/adb-blob "$T/blob.back" >/dev/null 2>&1
check "pushed then pulled file is identical" 'cmp -s "$T/blob" "$T/blob.back"'

echo "== screencap"
if ls /dev/dri/card* /dev/fb0 >/dev/null 2>&1; then
  adb exec-out screencap -p > "$T/s.png" 2>/dev/null
  check "exec-out screencap -p is a PNG" '[ "$(head -c 4 "$T/s.png" | tail -c 3)" = PNG ]'
else echo "SKIP  screencap (no DRM or framebuffer device on this machine)"; fi

echo "== turn off"
python3 "$T/drive.py" "$H" "$T" "$EW" off > "$T/off.json"
sleep 2
check "the adb device is gone" '! adb devices | grep -q "device$"'
check "NCM is still in the gadget configuration" 'ls /sys/kernel/config/usb_gadget/eternalos/configs/c.1 | grep -q ncm.usb0'
check "the bridge function is still there" 'ls /sys/kernel/config/usb_gadget/eternalos/configs/c.1 | grep -q ffs.eternalos'
check "the adb function was removed" '! ls /sys/kernel/config/usb_gadget/eternalos/configs/c.1 | grep -q ffs.adb'
check "the gadget is still bound" '[ -n "$(cat /sys/kernel/config/usb_gadget/eternalos/UDC)" ]'
exit $FAILED
