#!/bin/bash
# tests/ppsspp/deepsleep/run.sh PPSSPP_OUT HB_EBOOT FIRMWARE_UPDATER WORK : the deep-sleep proof, headless on Linux (docker, software Vulkan, headless sway).
#   PPSSPP_OUT  ppsspp/build.sh output (PPSSPPSDL, PPSSPPHeadless, runtime-packages.txt)    HB_EBOOT  tests/ppsspp/hb/build.sh output (our own test title)
#   FIRMWARE_UPDATER  the user's own PSP updater EBOOT.PBP (private: copied into WORK, deleted at the end)    WORK  scratch dir, deleted at the end
# The REAL sysbridge/sleep.py runs behind a socket (sb.py). Steps: title running -> harness.deep (save, marker, "power off") -> home stopped ->
# harness.boot (marker on disk) -> home started -> the title is back where it was (its frame counter continues) and the marker is gone.
# Then the unsafe cases: a half-written state, and a state for another title, fall back to the XMB, keep the file and record the failure.
set -uo pipefail
OUT=$(realpath "${1:?ppsspp out}"); HB=$(realpath "${2:?hb EBOOT.PBP}"); FW=$(realpath "${3:?updater}"); W=${4:?work dir}
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd)
mkdir -p "$W/fw" "$W/data/storage/games/PSP" "$W/data/storage/state" "$W/data/run" "$W/sb"; W=$(realpath "$W")
fail=0; ok() { echo "PASS $*"; }; bad() { echo "FAIL $*"; fail=1; }
cleanup() { docker exec psp-ds find /d -mindepth 1 -delete >/dev/null 2>&1; docker rm -f psp-ds >/dev/null 2>&1; [ -d "${W:?}" ] && { find "$W" -mindepth 1 -delete 2>/dev/null; rmdir "$W" 2>/dev/null; }; return 0; }   # the container writes as root: it clears its own files
trap cleanup EXIT
cp "$FW" "$W/fw/EBOOT.PBP"; cp "$HB" "$W/data/storage/games/PSP/savehb.pbp"
docker build -q -t eternalos-psp-ds-run --build-arg PKGS="$(tr '\n' ' ' < "$OUT/runtime-packages.txt")" "$HERE" >/dev/null || exit 2
docker rm -f psp-ds >/dev/null 2>&1
docker run -d --init --name psp-ds --network none --user 0 --shm-size 2g -v "$REPO":/repo:ro -v "$OUT":/opt/ppsspp:ro -v "$W":/d eternalos-psp-ds-run sleep infinity >/dev/null || exit 2
X() { docker exec psp-ds "$@"; }
CTL() { X python3 -B /repo/tests/ppsspp/deepsleep/ctl.py "$@"; }
PS=/d/data/run/ppsspp.sock; SB=/d/sb.sock
frames() { python3 -c "import struct;print(struct.unpack('<i',open('$W/data/memstick/PSP/SAVEDATA/EOSHB0001/FRAMES.BIN','rb').read(4))[0])" 2>/dev/null || echo -1; }
sbstat() { CTL $SB '{"cmd":"harness.status"}'; }
stop_home() { X /repo/tests/ppsspp/deepsleep/home.sh stop || { X sh -c 'kill -9 $(pgrep -x PPSSPPSDL)'; sleep 2; }; }
wait_for() { local n=$1; shift; for _ in $(seq "$n"); do "$@" && return 0; sleep 1; done; return 1; }
poll_has_title() { sbstat | grep -q '"title_id":"[A-Za-z0-9]'; }
frames_over() { [ "$(frames)" -ge "$1" ]; }
in_xmb() { CTL $PS status | grep -q '"in_xmb":true'; }
marker_gone() { sbstat | grep -q '"marker":null'; }
launch_title() {   # XMB -> Game -> Memory Stick -> the tile
  wait_for 90 in_xmb
  sleep 20; for k in down cross cross; do CTL $PS "key $k" >/dev/null; sleep 3; done
  wait_for 90 poll_has_title
}
X /repo/tests/ppsspp/deepsleep/setup.sh | tail -1; X /repo/tests/ppsspp/deepsleep/home.sh || { echo "FAIL home did not start"; exit 1; }

echo "== 1 title running, deep sleep, restart, resume"
launch_title && ok "title running (app.poll carries its id and games path)" || { bad "title did not start"; echo "result: FAIL"; exit 1; }
wait_for 120 frames_over 300; F0=$(frames); echo "frames before save: $F0"
R=$(CTL $SB '{"cmd":"harness.deep"}' 60); echo "$R" | cut -c1-330
echo "$R" | grep -q '"powering_off":true.*"marker":{' && ok "deep sleep: state saved, marker written, power off" || bad "deep sleep did not power off"
ST=$(ls "$W"/data/memstick/PSP/PPSSPP_STATE/*_99.ppst 2>/dev/null | head -1); [ -n "$ST" ] || { echo "result: FAIL (no state)"; exit 1; }
[ -n "$ST" ] && [ "$(stat -c %s "$ST")" -gt 1000 ] && ok "state file whole ($(stat -c %s "$ST") bytes)" || bad "no state file"
ls "$W"/data/memstick/PSP/PPSSPP_STATE/ | grep -q 'eos-tmp' && bad "temp file left" || ok "no temp file left"
[ -f "$W/sb/resume-pending" ] && ok "resume-pending marker on disk" || bad "no marker"
stop_home; sleep 2
F1=$(frames); echo "frames at power off: $F1"
CTL $SB '{"cmd":"harness.boot"}' | grep -q '"resuming":true' && ok "sysbridge start with the marker queues the load" || bad "no load queued"
X /repo/tests/ppsspp/deepsleep/home.sh || bad "home did not restart"
wait_for 150 marker_gone && ok "load acked ok: marker cleared" || bad "marker still there: $(sbstat | cut -c1-300)"
sbstat | grep -q '"failure":null' && ok "no resume-failed record" || bad "failure recorded: $(sbstat | grep -o '"failure".\{0,200\}')"
CTL $PS status | grep -q '"in_xmb":false' && poll_has_title && ok "the title is running, not the XMB" || bad "still at the XMB"
CTL $PS status | grep -q '"resumed_from_state":true' && ok "status: resumed_from_state" || bad "resumed_from_state not set"
sleep 20; F2=$(frames); echo "frames 20 s after resume: $F2"
[ "$F1" -gt 0 ] && [ "$F2" -ge "$F1" ] && ok "frame counter continues from the saved place ($F1 -> $F2), not from 0" || bad "title started over ($F2 < $F1)"
[ -f "$ST" ] && ok "state file kept after the load" || bad "state file gone"

echo "== 2 a half-written state never loads and is never deleted"
R=$(CTL $SB '{"cmd":"harness.deep"}' 60); echo "$R" | grep -q '"powering_off":true.*"marker":{' && ok "second deep sleep (slot 99 replaced in one rename)" || bad "second deep sleep failed"
stop_home; sleep 2
XST=/d/${ST#$W/}; X sh -c "head -c 3000 '$XST' > '$XST.cut' && mv '$XST.cut' '$XST'"
CTL $SB '{"cmd":"harness.boot"}' >/dev/null; X /repo/tests/ppsspp/deepsleep/home.sh
wait_for 120 marker_gone
sbstat | grep -q '"error":"state_invalid"\|"error":"load_failed"' && ok "refused: $(sbstat | grep -o '"error":"[a-z_]*"')" || bad "no refusal recorded: $(sbstat | cut -c1-300)"
[ "$(X stat -c %s "$XST")" = 3000 ] && ok "the half-written state was left alone" || bad "state file changed or deleted"
sbstat | grep -q '"runs":\[\["systemctl","restart"' && ok "sysbridge sent the home back to the XMB (kiosk restart)" || bad "no restart asked"

echo "== 3 a state for another title is refused"
OTH=/d/data/memstick/PSP/PPSSPP_STATE/OTHER0001_1.00_99.ppst; X cp "$XST" "$OTH"
stop_home; X /repo/tests/ppsspp/deepsleep/home.sh
printf '{"v":1,"title_id":"OTHER0001_1.00","slot":99,"boot_file":"/d/data/storage/games/PSP/savehb.pbp","state":"/d/data/memstick/PSP/PPSSPP_STATE/OTHER0001_1.00_99.ppst","ts":1,"reason":"manual"}' > "$W/sb/resume-pending"
CTL $SB '{"cmd":"harness.boot"}' >/dev/null
wait_for 60 marker_gone
sbstat | grep -q '"error":"wrong_title"' && ok "refused: wrong_title (nothing loaded)" || bad "not refused as wrong_title: $(sbstat | grep -o '"error":"[a-z_]*"')"
X test -f "$OTH" && ok "the foreign file was left alone" || bad "the foreign file was deleted"
echo "result: $([ $fail = 0 ] && echo PASS || echo FAIL)"
exit $fail
