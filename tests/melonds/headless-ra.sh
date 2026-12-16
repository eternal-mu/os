#!/usr/bin/env bash
# The patched melonDS (built by melonds/build-linux.sh) runs headless (Qt offscreen, FreeBIOS) with our own homebrew .nds against tests/guest/fake-ra.py:
# the frame hook runs, the ROM is identified, an achievement unlocks from the guest's RAM, the toast path draws, hardcore blocks a state load,
# and the token never reaches the logs. No commercial game. usage: tests/melonds/headless-ra.sh [OUT_DIR=$HOME/.cache/eternalos/melonds-linux/out]
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$HOME/.cache/eternalos/melonds-linux/out}"
IMG=eternalos-melonds-builder-linux
[ -x "$OUT/melonDS" ] || { echo "no $OUT/melonDS: run melonds/build-linux.sh first"; exit 2; }
W="$(mktemp -d)"
cleanup() {
    kill "$SRV" 2>/dev/null
    docker rm -f eternalos-ra-headless >/dev/null 2>&1
    docker run --rm -v "$W:/w" "$IMG" find /w -mindepth 1 -delete 2>/dev/null   # files made in the container are root's
    rmdir "$W" 2>/dev/null
}
trap cleanup EXIT
PORT=$((20000 + RANDOM % 20000))
python3 "$HERE/guest/mkhomebrew.py" "$W/hb.nds" counter
python3 "$HERE/guest/fake-ra.py" "$PORT" "$W/ra.log" & SRV=$!
mkdir -p "$W/ra" "$W/cfg/melonDS" "$W/run"
printf '{"user":"Tester","token":"FAKETOKEN0123456789"}\n' > "$W/ra/token.json"; chmod 600 "$W/ra/token.json"
printf '[Emu]\nExternalBIOSEnable = false\nDirectBoot = true\nConsoleType = 0\n\n[3D]\nRenderer = 0\n\n[Screen]\nUseGL = false\nVSync = false\n' > "$W/cfg/melonDS/melonDS.toml"
chmod -R a+rwX "$W"
docker run -d --name eternalos-ra-headless --network host --user "$(id -u):$(id -g)" -v "$OUT:/out:ro" -v "$W:/w" \
  -e QT_QPA_PLATFORM=offscreen -e XDG_RUNTIME_DIR=/w/run -e LC_ALL=C.UTF-8 -e XDG_CONFIG_HOME=/w/cfg -e HOME=/w -e ETERNALOS_CTL=/w/run/ctl.sock -e ETERNALOS_RUN=/w/run -e ETERNALOS_TEST_HOOKS=1 \
  -e ETERNALOS_RA_DIR=/w/ra -e ETERNALOS_RA_HOST="http://127.0.0.1:$PORT" -e ETERNALOS_RA_HARDCORE="${HARDCORE:-0}" -e ETERNALOS_VERSION=0.0.1-test ${ETERNALOS_RA_VERBOSE:+-e ETERNALOS_RA_VERBOSE=1} -e ETERNALOS_SHOT_DIR=/w/shots \
  "$IMG" /out/melonDS /w/hb.nds >/dev/null
fail=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; fail=1; fi; }
ctl() { python3 - "$W/run/ctl.sock" "$1" <<'PY'
import socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(sys.argv[1]); s.sendall((sys.argv[2] + "\n").encode()); print(s.makefile().readline().strip())
PY
}
st() { ctl status | python3 -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps(d.get("ra",{})))' 2>/dev/null; }
field() { st | python3 -c "import json,sys; print(json.load(sys.stdin).get('$1',''))" 2>/dev/null; }
loaded_count() { ctl status | python3 -c 'import json,sys; print(json.load(sys.stdin)["states"]["loaded"])'; }
wait_for() { for _ in $(seq 1 "${2:-60}"); do eval "$1" && return 0; sleep 0.5; done; return 1; }
wait_for '[ -S "$W/run/ctl.sock" ]' 60; echo "ctl socket: $([ -S "$W/run/ctl.sock" ] && echo up || echo MISSING)"
wait_for '[ "$(field unlocked)" = "1" ]' ${UNLOCK_WAIT:-100}
if [ -n "${DEBUG_STATUS:-}" ]; then ctl status; fi
echo "ra status: $(st)"
[ -n "${DEBUG_STATUS:-}" ] && cat "$W/ra.log"
check "frame hook ran (frames > 60)" '[ "$(field frames)" -gt 60 ] 2>/dev/null'
check "signed in from the stored token" '[ "$(field user)" = "Tester" ]'
check "status text for the applet names the account and progress" '[ "$(field text | grep -c "Tester, 1/1 achievements")" = 1 ]'
check "game identified (known game, 1 achievement)" '[ "$(field game_known)" = "True" ] && [ "$(field achievements)" = "1" ]'
check "achievement unlocked from guest RAM" '[ "$(field unlocked)" = "1" ]'
check "unlock posted once, softcore (h=0)" '[ "$(grep -c awardachievement "$W/ra.log")" = "1" ] && grep awardachievement "$W/ra.log" | grep -q "\"h\": \"0\""'
check "token login: no password sent" '! grep -q "\"p\"" "$W/ra.log"'
check "request user agent is ours" 'grep -q "EternalOS-melonDS/0.0.1-test" "$W/ra.log"'
ctl "ra fake" >/dev/null; sleep 1
check "a toast was produced (fake unlock)" '[ "$(field toasts)" -ge 1 ] 2>/dev/null'
ctl "pause" >/dev/null; ctl "state save 1" >/dev/null
r="$(ctl 'state load 1')"; echo "state load (softcore): $r"
loaded_soft="$(loaded_count)"; echo "states loaded after the softcore load: $loaded_soft"
ctl "ra hardcore on" >/dev/null; sleep 2
check "hardcore on" '[ "$(field hardcore)" = "True" ]'
ctl "resume" >/dev/null
echo "ra after hardcore: $(st)"
r="$(ctl 'state load 1')"; echo "state load (hardcore): $r $(ctl status | python3 -c "import json,sys; print(json.load(sys.stdin)[\"states\"])")"
check "hardcore refuses a state load (reply says so, loaded count unchanged)" 'echo "$r" | grep -q hardcore_blocked && [ "$(loaded_count)" = "$loaded_soft" ]'
check "the log never holds the token" '! docker logs eternalos-ra-headless 2>&1 | grep -q FAKETOKEN0123456789'
docker logs eternalos-ra-headless 2>&1 | grep -v "^PU\|^FW\|remapping\|ALSA" | tail -${LOGLINES:-5}
[ "$fail" = 0 ] && echo "headless-ra: ALL PASS" || echo "headless-ra: FAILED"
exit "$fail"
