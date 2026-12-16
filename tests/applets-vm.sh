#!/bin/bash
# VM check for our own applets on the shared image (docs/image.md "Applets"): boot the 7-partition test disk (DISK=...), let first boot install the
# settings app from the system image into the data partition, mark the setup wizard done, show HOME, open the app. Screenshots go to $SHOTS, which must be
# a private dir outside the repo (HOME shows the user's own titles). Needs the user's 3DS files in the disk's data partition (image/build-data.sh).
#   ETERNALOS_WORK=<dir under the colima mounts> DISK=<disk-qemu-arm64.qcow2> SHOTS=<private dir> tests/applets-vm.sh
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}" "${SHOTS:?SHOTS=<private dir outside the repo>}"
export R=$ETERNALOS_WORK/applets-vm; mkdir -p "$R" "$SHOTS"; FAILED=0
case $(cd "$SHOTS" && pwd) in "$HERE"*) echo "SHOTS must be outside the repo"; exit 2;; esac
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
SD=/home/kiosk/.local/share/azahar-emu/sdmc
export DISK; BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
check "boot marker printed (splash ran, firstframe saw the first frame)" 'echo "$BOOTLINE" | grep -q "power-on to first HOME frame"'
check "splash handed over to sway on both panels (adopted, no modeset)" '[ "$(gx "journalctl -b -o cat | grep -c \"splash handoff .* adopted\"" | tail -1 | tr -d "\r")" = 2 ]'
check "eternalos-applets.service installed the settings app on first boot" 'gx "systemctl is-failed eternalos-applets.service; ls $SD/Nintendo*/*/*/title/00040000/00d5b100/content/*.tmd" | tail -2 | grep -q tmd'
check "install stamp records the build the image ships" '[ "$(gx "python3 -c \"import json; print(list(json.load(open(\\\"/home/kiosk/.local/share/azahar-emu/eternalos-applets.json\\\")).values())[0] == json.load(open(\\\"/usr/share/eternalos/applets/3ds/manifest.json\\\"))[\\\"titles\\\"][0][\\\"sha256\\\"])\"" | tail -1 | tr -d "\r")" = True ]'
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && systemctl restart kiosk && echo marked' | tail -1
for _ in $(seq 60); do [ "$(gx 'python3 /opt/eternalos/sysbridge/firstboot.py phase; pgrep -u kiosk -x azahar | head -1' | tr '\n' ' ' | grep -o '^home [0-9]*')" != "" ] && break; sleep 3; done; sleep 40
shot() { python3 tools/guestshot.py $R/ser.sock $SHOTS/$1-top.png Virtual-1 && python3 tools/guestshot.py $R/ser.sock $SHOTS/$1-bot.png Virtual-2; }
shot home
# the app from its HOME title (kiosk drop-in: azahar -f <app .app>; HOME's icon pages are too timing-fragile under llvmpipe to drive by keys)
gx "mkdir -p /etc/systemd/system/kiosk.service.d; printf '[Service]\nExecStart=\nExecStart=/usr/bin/cage -s -- /opt/azahar/usr/bin/azahar -f \"%s\"\n' \"\$(ls $SD/Nintendo*/*/*/title/00040000/00d5b100/content/*.app | tail -1)\" > /etc/systemd/system/kiosk.service.d/zz-app.conf; systemctl daemon-reload; systemctl restart kiosk" >/dev/null; sleep 60
shot app
check "the settings app runs (its title's .app is Azahar's argument)" 'gx "pgrep -u kiosk -a azahar" | grep -q 00d5b100'
python3 - "$SHOTS" <<'PY'
import sys
from PIL import Image
d = sys.argv[1]; ims = [Image.open(f"{d}/{n}.png").convert("RGB") for n in ("home-top", "app-top", "app-bot")]
dark = lambda im: sum(1 for x in range(0, im.width, 8) for y in range(0, im.height, 8) if sum(im.getpixel((x, y))) > 90) / ((im.width // 8) * (im.height // 8))
print("lit fraction home-top %.2f app-top %.2f app-bot %.2f" % tuple(dark(i) for i in ims))
PY
[ $FAILED = 0 ] && echo "applets-vm: ALL PASS" || echo "applets-vm: FAILURES"
