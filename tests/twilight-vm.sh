#!/bin/bash
# VM check of the TWiLight Menu++ home (docs/homebrew.md 2.2): DSi -> TWiLight Menu++ -> a redistributable homebrew .nds from the games folder -> back.
# Needs the arm64 VM on macOS (host/mac/run.sh), an image built from THIS branch with TWILIGHT_DIR (image/fetch-twilight.sh) and a melonDS build that has
# patch 0005, and the user's own DSi files in the data partition (docs/ds-dsi-integration.md). SHOTS: private dir outside the repo (the screens may show the
# user's own titles). The game is Blimp Chicken DS (CC0; the redistributable list, docs/homebrew.md), dropped into games/ds on the card volume.
#   ETERNALOS_WORK=<dir under the colima mounts> GAME=<BlimpChicken.nds> SHOTS=<private dir> tests/twilight-vm.sh
# Not run on the Mac host this was written on (no VM image from this branch there); the same path was run in a container (tests/homebrew/run-twilight-img.sh).
cd "$(dirname "$0")/.." && HERE=$PWD; source host/mac/env.sh
: "${GAME:?GAME=<a redistributable .nds>}" "${SHOTS:?SHOTS=<private dir outside the repo>}"
export R=$ETERNALOS_WORK/twilight-vm; mkdir -p "$R" "$SHOTS"; FAILED=0
case $(cd "$SHOTS" && pwd) in "$HERE"*) echo "SHOTS must be outside the repo"; exit 2;; esac
check() { if eval "$2"; then echo "PASS  $1"; else echo "FAIL  $1"; FAILED=1; fi; }
gx() { python3 $HERE/tools/gx.py "$@"; }
shot() { python3 tools/guestshot.py $R/ser.sock $SHOTS/$1-top.png Virtual-1 && python3 tools/guestshot.py $R/ser.sock $SHOTS/$1-bot.png Virtual-2; }
key() { python3 tools/qmp.py $R/qmp.sock key "$1" 250 >/dev/null; sleep "${2:-2}"; }
sbcall() { gx "python3 -c 'import socket,json,sys; s=socket.socket(socket.AF_UNIX); s.connect(\"/run/sysbridge.sock\"); s.sendall((json.dumps(dict(id=1, cmd=sys.argv[1], **json.loads(sys.argv[2])))+chr(10)).encode()); print(s.makefile().readline())' $1 '$2'" | tail -1; }
procs() { gx 'pgrep -u kiosk -a melonDS | head -1' | tr -d '\r'; }
trap 'p=$(cat $R/qemu.pid 2>/dev/null); [ -n "$p" ] && kill $p 2>/dev/null' EXIT
export DISK=${DISK:?DISK=<disk-qemu-arm64.qcow2>}; tools/run-arm64.sh --headless --keep --two-screens | tail -1
gx "cat > /tmp/g.nds" < "$GAME"; gx 'install -D -m 644 /tmp/g.nds /storage/eternalos/games/ds/BlimpChicken.nds && rm /tmp/g.nds'
check "homes.status lists TWiLight Menu++ as enabled (pack + DSi files installed)" 'sbcall homes.status "{}" | grep -q "\"id\": \"twilight\".*\"enabled\": true"'
sbcall mode.switch '{"mode":"dsi"}' >/dev/null; sleep 60; shot dsi
check "DSi Menu is running (melonDS, console type 1)" 'procs | grep -q melonDS'
sbcall mode.switch '{"mode":"twilight","origin":"dsi"}' >/dev/null; sleep 150; shot twilight-menu
check "melonDS runs on the composed TWiLight SD folder, games folder symlinked (no copy on the data partition)" 'gx "ls -l /home/kiosk/.local/share/eternalos/twilight/sd/roms/nds/BlimpChicken.nds" | grep -q -- "-> /storage/eternalos/games/ds/BlimpChicken.nds"'
check "work folder holds no second copy of the game" '[ "$(gx "find /home/kiosk/.local/share/eternalos -name BlimpChicken.nds -type f | wc -l" | tail -1 | tr -d "\r ")" = 0 ]'
# TWiLight lists the games folder (settings.ini ROM_FOLDER): A starts the first entry; wait for nds-bootstrap + the game's first frames
key a 4; key a 60; shot game
check "the game runs (melonDS still up after nds-bootstrap hands over)" 'procs | grep -q melonDS'
# HOME while in a game started from TWiLight: back to TWiLight (home: relaunch), then Return to the origin
sbcall mode.return '{}' >/dev/null; sleep 120; shot back-twilight
check "after Return the running mode is twilight again (origin remembered: dsi)" 'sbcall about.get "{}" | grep -qi "TWiLight"'
sbcall mode.return '{}' >/dev/null; sleep 90; shot back-dsi
check "second Return goes back to the DSi Menu" 'sbcall settings.get "{\"key\":\"session.mode\"}" | grep -q dsi'
check "the game file on the card is unchanged (cmp)" 'gx "cmp /storage/eternalos/games/ds/BlimpChicken.nds /dev/stdin" < "$GAME"'
[ $FAILED = 0 ] && echo "twilight-vm: ALL PASS" || { echo "twilight-vm: FAILURES"; exit 1; }
