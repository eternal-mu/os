#!/bin/bash
# VM check for crash reports (docs/crash-reports.md): boot the test disk (DISK=...), kill Azahar with SIGABRT (a signalled SIGSEGV is swallowed by Azahar's own fault handler on arm64) and check the crash record, then
#   "Ask each time":  nothing is uploaded, the record waits on the Reports page (crashes.status waiting=1), crashes.send uploads it;
#   "Automatically":  the next crash is uploaded to a FAKE server on the host (tests/guest/fake_diag_server.py; the real gateway is never used)
#                     as an auto crash (begin note auto:crash, manifest `crash` with the signature), and no core file is left.
# ETERNALOS_WORK=<dir> DISK=<disk-qemu-arm64.qcow2> tests/crash-reports-vm.sh
# NOT RUN yet (written on a macOS host, which has no image harness; the unit tests cover the logic).
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${DISK:?DISK=disk-qemu-arm64.qcow2}"
export R=$ETERNALOS_WORK/crash-reports-vm; mkdir -p "$R"; FAILED=0; PORT=${PORT:-18099}
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
sb() { # a heredoc cannot go through gx (its "; }" lands on the terminator line and the shell waits forever): ship the code as base64
  local code="import json, socket
s = socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock')
s.sendall((json.dumps($1) + '\\n').encode()); print(s.makefile().readline().strip())"
  gx -t 30 "echo $(printf '%s' "$code" | base64 | tr -d '\n') | base64 -d | python3" | tail -1; }
: > "$R/uploads.jsonl"; python3 tests/guest/fake_diag_server.py $PORT "$R/uploads.jsonl" & FAKE=$!
export DISK QEMU_EXTRA="-netdev user,id=crashnet -device virtio-net-pci,netdev=crashnet"   # run-arm64.sh has -nic none: the upload needs a link to the host (10.0.2.2)
BOOTLINE=$(tools/run-arm64.sh --headless --keep --two-screens | tail -1); echo "$BOOTLINE"
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null; kill $FAKE 2>/dev/null' EXIT
# first boot is marked done and HOME restarted so Azahar is the foreground process there is to crash (as applets-vm.sh does)
gx -t 60 'python3 -c "import sys,json; sys.path.insert(0,\"/opt/eternalos/sysbridge\"); import firstboot as f; json.dump({\"schema\": f.STATE_SCHEMA, \"done\": True, \"language_pending\": None}, open(f.DEFAULT_STATE, \"w\"))" && systemctl restart kiosk && echo marked' | tail -1
for _ in $(seq 60); do [ "$(gx 'pgrep -u kiosk -x azahar | head -1' | tr -d '\r\n')" != "" ] && break; sleep 3; done; sleep 30
# the guest reaches the host as 10.0.2.2 (QEMU user networking)
gx -t 30 'i=$(ls /sys/class/net | grep -v "^lo$" | head -1); ip link set $i up && ip addr add 10.0.2.15/24 dev $i && ip route add default via 10.0.2.2 && echo "link $i"' | tail -1
gx -t 30 "printf '{\"url\": \"http://10.0.2.2:$PORT\", \"key\": \"\", \"allow_http\": true}' > /etc/eternalos/report.json && systemctl restart sysbridge && sleep 8"   # sysbridge reads report.json once, at start
crash_azahar() { gx -t 60 'kill -ABRT $(pidof azahar); sleep 15; ls /var/lib/eternalos/crash-spool | wc -l'; }
run_case() { # $1 = automatic|ask
  sb "{'id':1,'cmd':'settings.set','key':'reports.auto','value':'$1'}" >/dev/null
  sleep 5; crash_azahar >/dev/null; sleep 20
  sb "{'id':2,'cmd':'crashes.status'}"
}
# --- Ask each time
: > "$R/uploads.jsonl"; ST=$(run_case ask); echo "status: $ST"
check "ask: the crash is waiting on the Reports page"  'echo "$ST" | grep -q "\"waiting\": 1"'
check "ask: nothing was uploaded"                       '[ ! -s "$R/uploads.jsonl" ]'
check "ask: the summary names SIGABRT"                  'sb "{\"id\":3,\"cmd\":\"crashes.show\"}" | grep -q "SIGABRT"'
sb "{'id':4,'cmd':'crashes.send'}" | tee "$R/send.json"; sleep 5
check "ask: Send uploads it as an auto crash with a signature" 'grep -q "\"note\": \"auto:crash\"" "$R/uploads.jsonl" && grep -q "\"kind\": \"crash\"" "$R/uploads.jsonl" && grep -q "azahar:SIGABRT" "$R/uploads.jsonl"'
sb "{'id':5,'cmd':'crashes.delete_all'}" >/dev/null
# --- Automatically (the per-signature 24 h limit would hold a second upload back: clear the state file first)
gx -t 30 'rm -f /var/lib/eternalos/reports/crash-state.json /storage/eternalos/reports/crash-state.json; true'
: > "$R/uploads.jsonl"; ST=$(run_case automatic); echo "status: $ST"
check "automatic: uploaded without asking"              'grep -q "\"note\": \"auto:crash\"" "$R/uploads.jsonl"'
check "automatic: nothing left waiting"                 'echo "$ST" | grep -q "\"waiting\": 0"'
check "no core files left behind"                       '[ "$(gx "ls /data/crash 2>/dev/null | grep -c core" | tail -1 | tr -d "\r ")" = 0 ]'
check "the upload carries no Wi-Fi names"               '! grep -qi "ssid=" "$R/uploads.jsonl"'
echo "uploads seen by the fake server:"; cut -c1-300 "$R/uploads.jsonl"
exit $FAILED
