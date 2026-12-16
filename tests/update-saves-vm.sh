#!/bin/bash
# Saves backup before an update, in the VM (docs/saves.md, docs/system-update.md "Saves are backed up first"). No Nintendo UI: the update is
# started through sysbridge update.start, the same path the menus use, so the hook in update_bridge._run is what is under test.
#   1 an update with saves present: a backup dir with a manifest appears BEFORE the update proceeds (phase reaches reboot_required)
#   2 the backup is complete and verifies (saves.list), holds the seeded files, and the live saves are untouched
#   3 no room for the backup (a 64 KiB backups mount): the update is refused with 052-0942, nothing staged, the slots unchanged
#   4 restore: change a save, saves.restore, the old content is back and a before-restore copy of the changed one exists
# Own VM dir (R) and a private copy of the image, so it never touches the shared test VM or its image.
cd "$(dirname "$0")/.." && export R=${R:-${ETERNALOS_WORK:+$ETERNALOS_WORK/saves-vm}} && R=${R:-/tmp/eternalos-saves-vm} && mkdir -p "$R/out"
SRC=${SRC_IMG:-${ETERNALOS_WORK:-/mnt/build/eternalos}/out/eternalos.img}; [ "$(uname)" = Darwin ] && NOSYNC=${NOSYNC:-1}   # Mac: the monolithic image is built from the tree already (imgsync.sh is the Linux loop-mount path)
[ -s "$R/out/eternalos.img" ] || { cp --sparse=always "$SRC" "$R/out/eternalos.img" && { [ "$(uname)" = Darwin ] || cp /usr/share/OVMF/OVMF_VARS_4M.fd "$R/out/vars.fd"; }; }
[ -n "${NOSYNC:-}" ] || R=$R tools/imgsync.sh >/dev/null 2>&1 || { echo "FAIL: imgsync"; exit 1; }
export IMG=$R/out/eternalos.img
source tests/lib.sh; FAILED=0
F=/opt/eternalos/tests/ota-vm-fixture.py
fx() { gx "python3 $F $(printf '%q ' "$@")" | tail -1; }
upd() { bridge '{"id":1,"cmd":"update.status"}'; }
phase() { upd | jq_ 'd["result"]["phase"]'; }
wait_for() { local n=$1 i; shift; for i in $(seq $n); do eval "$*" >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }
AZ=/home/kiosk/.local/share/azahar-emu
SAVE="$AZ/sdmc/Nintendo 3DS/00000000000000000000000000000000/00000000000000000000000000000000/title/00040000/0004a001/data/00000001.sav"
vm_up; trap 'vm_down' EXIT; sleep 8
gx "python3 $F init && python3 $F publish 0.1.0 10 >/dev/null
mkdir -p /var/lib/fakebat; echo 100 > /var/lib/fakebat/capacity; echo Discharging > /var/lib/fakebat/status
grep -q fakebat /etc/eternalos/device.json || sed -i 's#/sys/class/power_supply/test_battery#/var/lib/fakebat#' /etc/eternalos/device.json
systemctl stop ota-vm-server 2>/dev/null; systemd-run --unit=ota-vm-server python3 $F serve >/dev/null 2>&1
mkdir -p '$(dirname "$SAVE")' /storage/eternalos/saves /storage/eternalos/backups
printf 'azahar-save-one' > '$SAVE'; chown -R kiosk:kiosk '$AZ/sdmc'
printf 'eternalos-save-one' > /storage/eternalos/saves/0004a002.sav
python3 $F publish 0.2.0 20 --sys-mib 8 >/dev/null
systemctl restart sysbridge; sleep 4; echo ready" | tail -1
check "sysbridge serves saves.list (the saves api is wired)" 'bridge "{\"id\":1,\"cmd\":\"saves.list\"}" | grep -q "\"backups\""'
S0=$(fx slots)

# 3 first: no room for the backup -> refused, nothing staged (the 64 KiB mount hides the real backups dir; saves are ~30 bytes, so grow them)
echo "== 3. no room"
gx "mount -t tmpfs -o size=64k tmpfs /storage/eternalos/backups; head -c 200000 /dev/zero > /storage/eternalos/saves/0004a003.sav" >/dev/null
bridge '{"id":2,"cmd":"update.start","source":"app"}' >/dev/null
wait_for 30 '[ "$(phase)" = error ]'
check "3. refused with 052-0942 (free up N MB so saves can be backed up first)" 'upd | grep -q "052-0942"'
check "3. nothing staged: the slots are unchanged" '[ "$(fx slots)" = "$S0" ]'
check "3. no backup dir was left behind" '[ -z "$(gx "ls /storage/eternalos/backups" | tr -d "\r\n")" ]'
gx "umount /storage/eternalos/backups; rm -f /storage/eternalos/saves/0004a003.sav" >/dev/null
bridge '{"id":3,"cmd":"update.dismiss"}' >/dev/null

# 1 + 2: with room, the backup is made and the update proceeds
echo "== 1. backup, then the update"
bridge '{"id":4,"cmd":"update.start","source":"app"}' >/dev/null
wait_for 80 '[ "$(phase)" = reboot_required ]'
check "1. the update proceeded (reboot_required)" '[ "$(phase)" = reboot_required ]'
check "1. it staged the other slot" 'fx slots | grep -q "booted=a active=b"'
BK=$(gx 'ls /storage/eternalos/backups | grep -v "^\." | head -1' | tr -d '\r\n')
check "1. a backup dir named <UTC time>-<from version> exists ($BK)" 'echo "$BK" | grep -Eq "^[0-9]{8}T[0-9]{6}Z-0\.1\.0$"'
C=/opt/eternalos/tests/saves-check.py
check "1. its manifest lists the two seeded saves (and what else the image holds); every size and sha256 matches the stored file" 'gx "python3 $C manifest /storage/eternalos/backups/$BK 00000001.sav 0004a002.sav" | tail -1 | grep -q "^ok [0-9]"'
echo "== 2. verify"
check "2. saves.list shows the backup as complete" 'bridge "{\"id\":5,\"cmd\":\"saves.list\"}" | grep -q "$BK"'
check "2. no .partial left over" '[ -z "$(gx "ls -A /storage/eternalos/backups | grep partial" | tr -d "\r\n")" ]'
check "2. the live saves are untouched" '[ "$(gx "cat \"$SAVE\"")" = azahar-save-one ]'

# 4. restore is reversible
echo "== 4. restore"
gx "printf 'changed-after-update' > '$SAVE'" >/dev/null
R4=$(bridge "{\"id\":6,\"cmd\":\"saves.restore\",\"number\":1}"); echo "restore reply: $R4"
check "4. restore put the backed-up content back" '[ "$(gx "cat \"$SAVE\"")" = azahar-save-one ]'
check "4. the changed copy was kept in a before-restore backup" '[ -n "$(gx "python3 $C find changed-after-update /storage/eternalos/backups" | tr -d "\r")" ]'

[ $FAILED = 0 ] && echo "update-saves-vm: ALL PASS" || { echo "update-saves-vm: FAILURES"; exit 1; }
