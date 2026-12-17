"""Stand-in sysbridge for the deep-sleep proof (tests/ppsspp/deepsleep/run.sh): the REAL sysbridge/sleep.py (EmuLink, Marker, Sleeper) behind a unix socket, with a fake
power controller that only records. Besides the emulator commands (app.beat, app.poll, app.ack, overlay.state, homes.status) it answers:
  harness.deep   Sleeper.deep_off("manual"): save through the emulator, write the marker, "power off" (recorded, nothing is powered off)
  harness.boot   a sysbridge start with the marker on disk: Sleeper.on_boot() queues the load
  harness.status marker, last failure, acts, restarts, beats, last poll
usage: sb.py SOCKET MARKER_DIR   (PYTHONPATH must hold sysbridge/ and tests/unit/)"""
import json, os, socketserver, sys, threading, time
import sleep as S
from hw import FakeBattery
from store import Store

sock, mdir = sys.argv[1], sys.argv[2]
os.makedirs(mdir, exist_ok=True)
acts, runs, beats = [], [], [0]


class Power:
    def act(self, what): acts.append(what)


def make():
    link = S.EmuLink(); marker = S.Marker(os.path.join(mdir, "resume-pending"))
    return link, marker, S.Sleeper(Store(os.path.join(mdir, "st.json")), FakeBattery(80, False), Power(), link, marker, sync=lambda: None, runner=lambda argv, **kw: runs.append(argv), spawn=lambda f: threading.Thread(target=f, daemon=True).start())


link, marker, sleeper = make()


def handle(req):
    global link, marker, sleeper
    c = req.get("cmd")
    if c == "app.beat": beats[0] += 1; return {}
    if c == "overlay.state": return {"toggles": 0}
    if c == "homes.status": return {"homes": []}
    if c == "wifi.status": return {"linked": True}
    if c == "app.poll": return link.poll(req)
    if c == "app.ack": return {"matched": link.ack(int(req["seq"]), bool(req["ok"]), **{k: req[k] for k in ("title_id", "boot_file", "state", "error", "dirty") if k in req})}
    if c == "harness.deep": return {"powering_off": sleeper.deep_off("manual"), "marker": marker.read(), "acts": acts}
    if c == "harness.boot":
        del acts[:]; link, marker, sleeper = make(); return {"resuming": sleeper.on_boot()}
    if c == "harness.status": return {"marker": marker.read(), "failure": marker.last_failure(), "acts": acts, "runs": runs, "beats": beats[0], "alive": link.alive(), "info": link.info}
    raise ValueError("unknown_cmd")


class H(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            req = json.loads(self.rfile.readline())
            out = {"v": 1, "id": req.get("id"), "ok": True, "result": handle(req)}
        except Exception as e:
            out = {"v": 1, "ok": False, "error": str(e)}
        self.wfile.write((json.dumps(out, separators=(",", ":")) + "\n").encode())


class Srv(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


if os.path.exists(sock): os.unlink(sock)
Srv(sock, H).serve_forever()
