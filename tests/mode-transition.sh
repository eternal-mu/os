#!/bin/bash
# The switch transition in the two-screen VM (macOS HVF or Linux KVM): eternalos-mode 3ds -> ds -> dsi -> 3ds, each switch fades out, shows the Fold logo on BOTH panels
# while the next system starts, then fades into it. Then the failure path: a system that does not come up within the timeout falls back to 3DS under the
# logo and the logo still goes. Screenshots stay in $ETERNALOS_WORK/ds-vm/shots (private: they show Nintendo menus); only PASS/FAIL and timings are printed.
#   tests/mode-transition.sh      needs what tests/modes.sh needs (melonds/build.sh, the 3DS image, the user's DS/DSi files), and docker for the overlay build
# Output: one PASS/FAIL line per check, the per-switch timings from /storage/eternalos/log/transition.log, then "mode-transition: ALL PASS".
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
V=$ETERNALOS_WORK/ds-vm; mkdir -p $V/out $V/shots; export R=$V; S=$R/shots; MENU_WAIT=${MENU_WAIT:-90}; FAILED=0
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
now() { python3 -c 'import time; print(f"{time.time():.1f}")'; }
panel() { gx "/opt/eternalos/tests/panelstat.py $1 ${2:-}" | tail -1; }
frac() { echo "$1" | awk '{print $2}'; }
nonblack() { awk -v f="$(frac "$1")" 'BEGIN{exit !(f>0.02)}'; }
logo() { gx "/opt/eternalos/tests/logostat.py $1" | tail -1 | tr -d '\r'; }                  # "Virtual-1 logo 0.97 312"
shotpair() { python3 tools/guestshot.py $R/ser.sock $S/$1-top.png Virtual-1 && python3 tools/guestshot.py $R/ser.sock $S/$1-bot.png Virtual-2; }   # private, never committed
jfield() { python3 -c "import json,sys; d=json.loads(sys.stdin.read().strip().splitlines()[-1]); print(d[sys.argv[1]])" "$1"; }

echo "== build the overlay (the image build does the same through stage/splash/build.sh)"
mkdir -p $ETERNALOS_WORK/trans-out
builder=eternalos-tools
if [ "$(uname)" = Linux ]; then
  builder=eternalos-splash-build
  docker build -q -t "$builder" -f stage/splash/Dockerfile stage/splash >/dev/null || exit 1
fi
docker run --rm -v $HERE:/repo:ro -v $ETERNALOS_WORK/trans-out:/o "$builder" bash -c 'command -v wayland-scanner >/dev/null || { apt-get update -qq && apt-get install -y -qq libwayland-bin wayland-protocols libwayland-dev; } >/dev/null 2>&1; /repo/stage/splash/build.sh /repo/devices/qemu.screens.toml /o' >/dev/null 2>&1 || exit 1
check "eternalos-transition builds" 'test -x $ETERNALOS_WORK/trans-out/usr/local/bin/eternalos-transition'
echo "== unit tests"; check "unit tests (transition state machine and the rest of modes/)" 'python3 -m unittest discover -s modes/tests >/dev/null 2>&1'
tests/modes-disk.sh >/dev/null 2>&1 || { echo "FAIL  data disk build"; exit 1; }
export QEMU_EXTRA="-drive file=$V/data.img,if=none,id=hd1,format=raw,readonly=on -device virtio-blk-pci,drive=hd1"
# run.sh opens a snapshot. Keep the VM sockets separate from the source image.
if [ "$(uname)" = Darwin ]; then
  /bin/cp -c "$ETERNALOS_WORK/out/eternalos.img" "$V/out/eternalos.img" || exit 1
else
  export IMG="$ETERNALOS_WORK/out/eternalos.img"
fi
./run.sh --headless --keep --two-screens | tail -1
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
gx 'mkdir -p /mnt/dsdata && mount -o ro /dev/disk/by-label/dsdata /mnt/dsdata && /mnt/dsdata/modes-files.sh && mkdir -p /opt/eternalos/tests && cp /mnt/dsdata/tests-guest/* /opt/eternalos/tests/ && chmod +x /opt/eternalos/tests/*' | tail -1
# the working tree over the image's copies: modes/ and the overlay binary
gx 'cp -R /mnt/dsdata/payload/modes/. /opt/eternalos/modes/ && install -m755 /mnt/dsdata/payload/eternalos-transition /usr/local/bin/eternalos-transition && chmod 755 /opt/eternalos/modes/eternalos-mode && echo installed' | tail -1
DM='runuser -u kiosk -- eternalos-mode'; LOG=/storage/eternalos/log/transition.log
gx "rm -f $LOG; test -s /etc/eternalos/splash.conf && echo conf" | tail -1 | grep -q conf || { echo "FAIL  image has no /etc/eternalos/splash.conf"; exit 1; }
A=$(panel Virtual-1); check "3DS HOME is up before the first switch" 'nonblack "$A"'

# one switch: eternalos-mode runs in the guest next to a sampler (tests/guest/switchwatch.sh) that looks at both panels every ~0.3 s
switch() {   # switch <name> <mode>
  local name=$1 mode=$2 both
  gx -t 300 "/opt/eternalos/tests/switchwatch.sh $mode" >/dev/null
  both=$(gx "grep -c 'logo .* | .*logo' /tmp/watch.log; wc -l < /tmp/watch.log" | tr -d '\r' | tail -2 | tr '\n' ' ')
  echo "switch $name: samples with the logo on both panels / all samples: $both"
  check "$name: the violet Fold showed on both panels at the same time mid-transition" '[ "${both%% *}" -ge 1 ] 2>/dev/null'
}
after() {   # after <name> <runs: melonDS|azahar> <config text pattern or empty>
  local name=$1 proc=$2 i P1 P2 L
  for i in $(seq $MENU_WAIT); do P1=$(panel Virtual-1); P2=$(panel Virtual-2); nonblack "$P1" && nonblack "$P2" && break; sleep 1; done
  L=$(logo Virtual-1); shotpair after-$name
  check "$name: the new system is up on both panels and the logo is gone" 'nonblack "$P1" && nonblack "$P2" && ! echo "$L" | grep -q " logo "'
  local ps; ps=$(gx "echo run=\$(pgrep -u kiosk -x $proc | head -1) overlay=\$(pgrep -x eternalos-transition | wc -l)" | tr -d '\r' | tail -1); echo "$name: $ps"
  check "$name: $proc runs, the overlay client has exited" 'echo "$ps" | grep -Eq "^run=[0-9]+ overlay=0$"'
  check "$name: eternalos-mode exited 0" '[ "$(gx "cat /tmp/dm.rc" | tail -1 | tr -d "\r")" = 0 ]'
  local rec; rec=$(gx "tail -1 $LOG" | tail -1 | tr -d '\r')
  echo "timings $name: $(echo "$rec" | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); print('fade-out %.2fs  logo %.2fs  fade-in %.2fs  ok=%s' % (d['fade_out'], d['logo'], d['fade_in'], d['ok']))")"
  check "$name: fade-out ~250 ms, logo >= 0.6 s, fade-in ~300 ms, target came up" 'echo "$rec" | python3 -c "
import json,sys; d=json.loads(sys.stdin.read()); sys.exit(0 if 0.2<=d[\"fade_out\"]<=0.7 and d[\"logo\"]>=0.6 and 0.25<=d[\"fade_in\"]<=0.8 and d[\"ok\"] and not d[\"fell_back\"] else 1)"'
}

echo "== 3ds -> ds";  switch 3ds-ds ds;   after 3ds-ds melonDS
echo "== ds -> dsi";  switch ds-dsi dsi;  after ds-dsi melonDS
echo "== dsi -> 3ds"; switch dsi-3ds 3ds; after dsi-3ds azahar
check "sysbridge's mode file says 3ds" '[ "$(gx "cat /run/eternalos/mode" | tail -1 | tr -d "\r")" = 3ds ]'

echo "== origin (homes D5): a homebrew .nds launched from 3DS HOME (origin 3ds) goes back to 3DS HOME on HOME, from DS and from DSi"
GAME=/storage/games/loop.nds
for m in ds dsi; do
  gx "rm -f $LOG"; OUT=$(gx -t 120 "$DM $m --game $GAME --origin 3ds" | tail -3); echo "$OUT" | tail -1 | grep -q "^mode: $m" || { echo "FAIL  eternalos-mode $m --game --origin refused: $OUT"; FAILED=1; }   # mode.switch takes a game ID from the index; a homebrew at a known path is a direct call
  for i in $(seq $MENU_WAIT); do gx "pgrep -u kiosk -x melonDS" | tail -1 | grep -q '^[0-9]' && break; sleep 1; done; sleep 8
  check "$m: the game runs with origin 3ds recorded (storage copy, /run copy, overlay plan)" 'gx "cat /storage/eternalos/origin /run/eternalos/origin; cat /run/eternalos/home.json" | tr -d "\r" | tr "\n" " " | grep -q "^3ds 3ds .*Return to HOME Menu"'
  [ $m = dsi ] && check "dsi: the power-button hotkey is not bound to B while HOME leaves for 3DS (melonDS itself writes the key back unbound after it starts)" '! gx "grep -cE \"HK_PowerButton *= *66\" /storage/eternalos/run/dsi/xdg/melonDS/melonDS.toml" | tail -1 | grep -qv "^0"'
  python3 tools/qmp.py $R/qmp.sock key b 150; seen=0
  for i in $(seq 120); do logo Virtual-1 | grep -q " logo " && seen=1; gx "pgrep -u kiosk -x azahar; echo --; pgrep -u kiosk -x melonDS" | tr -d '\r' | tr '\n' ' ' | grep -Eq '^[0-9]+ -- $' && break; sleep 0.5; done
  sleep 10; A=$(panel Virtual-1); shotpair origin-$m
  check "$m: HOME went to 3DS HOME (Azahar up, melonDS gone, top panel lit, mode file 3ds)" 'nonblack "$A" && [ "$(gx "cat /run/eternalos/mode" | tail -1 | tr -d "\r")" = 3ds ]'
  check "$m: the transition ran (logo seen, logged ok, no fallback)" '[ $seen = 1 ] && gx "tail -1 $LOG" | tail -1 | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); sys.exit(0 if d[\"mode\"]==\"3ds\" and d[\"ok\"] and not d[\"fell_back\"] else 1)"'
  check "$m: the origin is spent (no stale record for the next session)" '! gx "ls /storage/eternalos/origin /run/eternalos/origin /run/eternalos/home.json 2>&1" | grep -vq "No such file"'
done

echo "== failure: a system that does not come up in time falls back to 3DS under the logo"
# a DSi emulator that exits at once: nothing ever draws, so the 4 s first-frame timeout runs out under the logo (arrange waits its 20 s for windows first)
gx "sed -i -e 's/\"timeout_s\": 60/\"timeout_s\": 4/' -e 's#\"binary\": \"/opt/melonds/melonDS\"#\"binary\": \"/bin/true\"#' /opt/eternalos/modes/modes.json && grep -c '/bin/true' /opt/eternalos/modes/modes.json" | tail -1 | grep -q 1 || { echo "FAIL  could not break the emulator"; FAILED=1; }
gx "rm -f $LOG"; T0=$(now); gx -t 300 "/opt/eternalos/tests/switchwatch.sh dsi" >/dev/null; T1=$(now)
rec=$(gx "tail -1 $LOG" | tail -1 | tr -d '\r'); echo "fallback run: $(python3 -c "print(round($T1-$T0))")s"; echo "fallback record: $(echo "$rec" | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); print('fell_back=%s ok=%s logo=%.1fs fade-in=%.2fs' % (d['fell_back'], d['ok'], d['logo'], d['fade_in']))")"
check "dsi that never draws (4 s timeout): logged as fell back, target not ok" '[ "$(echo "$rec" | jfield fell_back)" = True ] && [ "$(echo "$rec" | jfield ok)" = False ]'
check "the exit code says the fallback ran (3) and the last line names 3ds" '[ "$(gx "cat /tmp/dm.rc" | tail -1 | tr -d "\r")" = 3 ] && gx "tail -1 /tmp/dm.out" | tail -1 | grep -q "mode: 3ds"'
for i in $(seq 40); do P1=$(panel Virtual-1); nonblack "$P1" && break; sleep 2; done
check "the logo did not stay up: the overlay client is gone and the top panel shows 3DS, not the logo" '[ "$(gx "pgrep -x eternalos-transition | wc -l" | tail -1 | tr -d "\r")" = 0 ] && nonblack "$P1" && ! logo Virtual-1 | grep -q " logo " && gx "pgrep -u kiosk -x azahar" | tail -1 | grep -q "^[0-9]" && [ "$(gx "cat /run/eternalos/mode" | tail -1 | tr -d "\r")" = 3ds ]'
check "the fallback fade-in finished (under 5 s: Azahar is loading under it, so the frames can be slow)" '[ "$(echo "$rec" | python3 -c "import json,sys; d=json.loads(sys.stdin.read()); print(int(0.25<=d[\"fade_in\"]<=5))")" = 1 ]'

echo; [ $FAILED = 0 ] && echo "mode-transition: ALL PASS" || { echo "mode-transition: FAILURES"; exit 1; }
