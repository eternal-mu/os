#!/bin/bash
# SR-06 in the VM, no bench bypass: a sensitive command waits for the chord, the real F5 + F6 keys (QMP input-send-event on the virtio keyboard ->
# /dev/input -> buttons.service -> /run/sysbridge-input.sock -> sysbridge) confirm it, B (Esc here) refuses, no chord refuses after 30 s, and a
# uinput keyboard a local process forges cannot confirm. The "Not confirmed. Nothing was changed." sentence is the applets' (tests/settings-app).
#   tests/confirm-vm.sh      Linux VM (KVM); image synced with tools/imgsync.sh
cd "$(dirname "$0")/.." && source tests/lib.sh; FAILED=0
key() { python3 tools/qmp.py $R/qmp.sock key "$1" "${2:-120}"; }
st() { bridge "{\"id\":1,\"cmd\":\"confirm.status\"$1}" | tail -1; }
val() { bridge '{"id":2,"cmd":"settings.get","key":"dev.ssh.wifi"}' | jq_ 'd["result"]["value"]' | tail -1; }
vm_up; sleep 8
gx -t 30 'rm -f /run/eternalos-confirm-bypass; systemctl is-active buttons sysbridge' | tr -d '\r' | grep -qx active || echo "note: buttons or sysbridge not active"
gx -t 30 'ls /run/sysbridge-input.sock' >/dev/null || echo "note: no input socket"
bridge '{"id":3,"cmd":"settings.set","key":"dev.ssh.wifi","value":false}' >/dev/null

echo "== waits for the chord"
R1=$(bridge '{"id":4,"cmd":"settings.set","key":"dev.ssh.wifi","value":true}' | tail -1)
TOK=$(echo "$R1" | jq_ 'd["token"]' | tail -1)
check "turning SSH over Wi-Fi on is held: confirm_pending with a token and the prompt" 'echo "$R1" | grep -q confirm_pending && [ -n "$TOK" ] && echo "$R1" | grep -q "Hold F5 + F6 for 2 seconds"'
check "nothing changed yet" '[ "$(val)" = False ]'
check "confirm.status says pending" 'st "" | grep -q "\"state\": \"pending\""'
check "a second sensitive request is busy" 'bridge "{\"id\":5,\"cmd\":\"dev.password\"}" | grep -q confirm_busy'

echo "== a forged uinput chord does not count"
gx -t 40 'python3 /opt/eternalos/tests/forge-chord.py KEY_F5 KEY_F6 3' >/dev/null
check "buttons.py did read the forged keyboard (so the test is not vacuous)" 'gx "journalctl -u buttons --no-pager" | grep -q "reading .*virtio-forged"'
check "F5 + F6 held 3 s on a uinput keyboard: still pending, not applied" 'st "" | grep -q "\"state\": \"pending\"" && [ "$(val)" = False ]'
key esc 300
check "Esc cancels it" 'st ",\"token\":\"$TOK\"" | grep -q cancelled'

echo "== one key alone does not count; the real chord does"
R1=$(bridge '{"id":10,"cmd":"settings.set","key":"dev.ssh.wifi","value":true}' | tail -1); TOK=$(echo "$R1" | jq_ 'd["token"]' | tail -1)
key f5 3000
check "F5 alone for 3 s: still pending" 'st "" | grep -q "\"state\": \"pending\""'
key f5,f6 2600
A=$(st ",\"token\":\"$TOK\"")
check "F5 + F6 held 2.6 s: applied" 'echo "$A" | grep -q "\"state\": \"applied\"" && [ "$(val)" = True ]'
[ $FAILED = 0 ] || echo "  status: $A"
check "the answer is handed out once" 'st ",\"token\":\"$TOK\"" | grep -q "\"state\": \"idle\""'
bridge '{"id":6,"cmd":"settings.set","key":"dev.ssh.wifi","value":false}' | grep -q '"ok": true'
check "turning it off needs nothing" '[ "$(val)" = False ]'

echo "== B refuses"
R2=$(bridge '{"id":7,"cmd":"dev.password"}' | tail -1); T2=$(echo "$R2" | jq_ 'd["token"]' | tail -1)
check "the password request is held and says nothing of the password" 'echo "$R2" | grep -q confirm_pending && ! echo "$R2" | grep -qi "\"password\""'
key esc 300
A=$(st ",\"token\":\"$T2\"")
check "Esc: refused, cancelled" 'echo "$A" | grep -q "\"state\": \"refused\"" && echo "$A" | grep -q cancelled && ! echo "$A" | grep -q "\"password\""'

echo "== no chord for 30 s refuses"
R3=$(bridge '{"id":8,"cmd":"settings.set","key":"dev.ssh.wifi","value":true}' | tail -1); T3=$(echo "$R3" | jq_ 'd["token"]' | tail -1)
sleep 33
A=$(st ",\"token\":\"$T3\"")
check "timed out: refused, timeout, SSH over Wi-Fi still off" 'echo "$A" | grep -q "\"state\": \"refused\"" && echo "$A" | grep -q timeout && [ "$(val)" = False ]'
key f5,f6 2600
check "a chord after the timeout applies nothing" '[ "$(val)" = False ]'

echo "== the chord held before the request does not count"
key f5,f6 100
bridge '{"id":9,"cmd":"settings.set","key":"dev.ssh.wifi","value":true}' >/dev/null
check "pending after an earlier chord" 'st "" | grep -q "\"state\": \"pending\""'
key esc 300
vm_down
[ $FAILED = 0 ] && echo "confirm-vm: ALL PASS" || { echo "confirm-vm: FAILURES"; exit 1; }
