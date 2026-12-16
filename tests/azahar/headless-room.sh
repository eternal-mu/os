#!/usr/bin/env bash
# Local play (docs/local-play.md), loopback proof for 3DS: two patched Azahar processes on one host (Xvfb + llvmpipe, scratch user dirs, no 3DS system files)
# each run our own homebrew (tests/homebrew/lptest) against a stand-in sysbridge that speaks app.poll / app.ack through sysbridge's real EmuLink. sysbridge's
# own lpemu.AzaharLink asks A to host a room and B to join 127.0.0.1; both must report two members in the emulator's own room. No game, no Nintendo file.
# AZAHAR_GDB=1 runs the emulators under gdb (batch: every SIGSEGV, the JIT's fastmem faults too, logs a short backtrace; the last one is the crash).
# usage: tests/azahar/headless-room.sh [AZAHAR_BIN=$R/azahar-build/bin/Release/azahar]      (R defaults to /mnt/build/eternalos; the 3DS SDK image builds the homebrew)
set -uo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
BIN="${1:-${R:-/mnt/build/eternalos}/azahar-build/bin/Release/azahar}"
[ -x "$BIN" ] || { echo "no $BIN: run azahar/build.sh first"; exit 2; }
IMG=eternalos-azahar-room-run
docker image inspect "$IMG" >/dev/null 2>&1 || docker build -q -t "$IMG" -f "$HERE/azahar/Dockerfile.room-run" "$HERE/azahar" >/dev/null || exit 2
W="$(mktemp -d)"; N="eternalos-room-$$"
cleanup() {
    [ -n "${KEEP_LOGS:-}" ] && for i in a b; do cp "$W/$i/log" "$KEEP_LOGS/$i.log" 2>/dev/null; done   # the emulators' own logs, for a failing run
    docker kill "$N-a" "$N-b" >/dev/null 2>&1; docker rm -f "$N-a" "$N-b" >/dev/null 2>&1
    docker run --rm -v "$W:/w" "$IMG" find /w -mindepth 1 -delete 2>/dev/null   # files made in the container are root's
    rmdir "$W" 2>/dev/null
}
trap cleanup EXIT
"$HERE/homebrew/hbtest/build.sh" "$W/lp.3dsx" "$HERE/homebrew/lptest" || exit 2
cp "$BIN" "$W/azahar"
printf 'handle SIGUSR1 nostop noprint pass\ncatch signal SIGSEGV\ncommands\nsilent\nbt 10\ncontinue\nend\nrun\n' > "$W/gdbcmds"
for i in a b; do mkdir -p "$W/$i/cfg" "$W/$i/home" "$W/$i/data"; done
chmod -R a+rwX "$W"
python3 -u -I - "$HERE/../sysbridge" "$W" "$IMG" "$N" <<'PY'
import json, os, socketserver, subprocess, sys, threading, time
sys.path.insert(0, sys.argv[1])
W, IMG, N = sys.argv[2:5]
import lpemu, localplay
from sleep import EmuLink

class Stand(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    """sysbridge's side of one emulator: the real EmuLink behind app.poll / app.ack, an empty ok for everything else."""
    daemon_threads = True
    def __init__(self, path, emu):
        self.emu, self.log = emu, []
        super().__init__(path, H)

class H(socketserver.StreamRequestHandler):
    def handle(self):
        try: req = json.loads(self.rfile.readline())
        except ValueError: return
        c, emu = req.get("cmd"), self.server.emu
        res, ok = {}, True
        if c == "app.poll": res = emu.poll(req)
        elif c == "app.ack":
            res = {"matched": emu.ack(int(req["seq"]), bool(req["ok"]), **{k: req[k] for k in ("error", "dirty") if k in req})}
            self.server.log.append(req)
        self.wfile.write((json.dumps({"v": 1, "id": req.get("id"), "ok": ok, "result": res}) + "\n").encode())

fail = 0
def check(name, ok, extra=""):
    global fail
    print(("PASS  " if ok else "FAIL  ") + name + (("  " + str(extra)) if extra and not ok else ""))
    fail += 0 if ok else 1
def until(f, secs=60):
    end = time.time() + secs
    while time.time() < end:
        v = f()
        if v: return v
        time.sleep(0.5)
    return f()

emus, servers = {}, {}
for i in "ab":
    sock = f"{W}/{i}/sb.sock"
    emus[i] = EmuLink()
    servers[i] = Stand(sock, emus[i]); os.chmod(sock, 0o777)
    threading.Thread(target=servers[i].serve_forever, daemon=True).start()
    subprocess.run(["docker", "run", "-d", "--name", f"{N}-{i}", "--network", "host", "--user", f"{os.getuid()}:{os.getgid()}", "-v", f"{W}:/w", "-e", f"I={i}", "-e", "PRE=" + ("gdb -batch -x /w/gdbcmds --args" if os.environ.get("AZAHAR_GDB") else ""), "-e", f"D={9 if i == 'a' else 10}",   # --network host shares the abstract X socket, so each Xvfb needs its own display
                    
                    "-e", f"ETERNALOS_SYSBRIDGE=/w/{i}/sb.sock", "--entrypoint", "bash", IMG, "-c",
                    'Xvfb :$D -screen 0 800x900x24 >/dev/null 2>&1 & sleep 2; export DISPLAY=:$D XDG_CONFIG_HOME=/w/$I/cfg XDG_DATA_HOME=/w/$I/data HOME=/w/$I/home '
                    'QT_QPA_PLATFORM=xcb LIBGL_ALWAYS_SOFTWARE=1 LC_ALL=C.UTF-8 MESA_GL_VERSION_OVERRIDE=4.6 MESA_GLSL_VERSION_OVERRIDE=460; '
                    'cp /w/lp.3dsx /tmp/game.3dsx; exec $PRE /w/azahar /tmp/game.3dsx >/w/$I/log 2>&1'], check=True, capture_output=True)

check("both emulators boot the homebrew and start polling sysbridge", until(lambda: emus["a"].alive() and emus["b"].alive(), 120),
      [open(f"{W}/{i}/log").read()[-300:] if os.path.exists(f"{W}/{i}/log") else "no log" for i in "ab"])
time.sleep(2)
mk = lambda i, nick: lpemu.AzaharLink(emus[i], nickname=lambda: nick, slots=4, timeout=15)
A, B = mk("a", "Host A"), mk("b", "Host A")      # the same nickname on purpose: the joiner's gets the console-hash salt
check("idle: neither reports a room", (A.probe() is None or A.probe()["alive"] is False) and (B.probe() is None or B.probe()["alive"] is False))
check("A hosts a room (room_host op acked ok)", A.start("host", None, 24872), servers["a"].log[-1:])
check("A reports host mode with one member", until(lambda: A.probe() == {"alive": True, "players": 1}, 15), A.probe())
check("B joins A on 127.0.0.1 (room_join op acked ok)", B.start("join", "127.0.0.1", 24872), servers["b"].log[-1:])
check("A sees two members in its own room", until(lambda: A.probe() == {"alive": True, "players": 2}, 15), A.probe())
check("B sees two members in its own room", until(lambda: B.probe() == {"alive": True, "players": 2}, 15), B.probe())
print("last polls: A", emus["a"].info.get("room"), " B", emus["b"].info.get("room"))
B.stop()
check("B left: B reports no room", until(lambda: B.probe() == {"alive": False, "players": 0}, 15), B.probe())
check("B left: A is back to one member", until(lambda: A.probe() == {"alive": True, "players": 1}, 15), A.probe())
check("B joins again, both see two", B.start("join", "127.0.0.1", 24872) and until(lambda: A.probe() == {"alive": True, "players": 2} and B.probe() == {"alive": True, "players": 2}, 15), (A.probe(), B.probe()))
A.stop()
check("A closed the room: A reports none", until(lambda: A.probe() == {"alive": False, "players": 0}, 15), A.probe())
check("A closed the room: B is out too", until(lambda: B.probe() == {"alive": False, "players": 0}, 20), B.probe())
check("a join to nobody fails and leaves B without a room", not B.start("join", "127.0.0.2", 24872) and B.probe() in (None, {"alive": False, "players": 0}))
print("headless-room:", "FAILED" if fail else "ALL PASS")
sys.exit(1 if fail else 0)
PY
rc=$?
[ $rc -ne 0 ] && for i in a b; do echo "--- azahar $i log (tail)"; tail -${LOGLINES:-12} "$W/$i/log" 2>/dev/null | cut -c1-200; done
exit $rc
