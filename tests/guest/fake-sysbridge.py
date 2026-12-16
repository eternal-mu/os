#!/usr/bin/env python3
"""A stand-in sysbridge for the melonDS patch tests (same wire format as docs/sysbridge-api.md: one JSON line in, one out). It answers what the
patch asks (ping, app.beat, power.status, settings.*, overlay.rows/state, wifi.status, power.sleep, app.poll/ack) and records every request
in a log. A second socket lets the test set values.   usage: fake-sysbridge.py SOCK CTLSOCK LOG ROWS.json
 control lines:  set power.percent 5 | set power.level 1 | set power.charging true|false | set brightness 100 | toggle | want save|load SLOT | log"""
import json, os, socketserver, sys, threading, time

sock, ctl, logf, rows = sys.argv[1:5]
S = {"percent": 80, "level": 4, "charging": False, "brightness": 50, "toggles": 0, "wants": [], "seq": 0, "lid": None}
L = threading.Lock()
rows_json = json.load(open(rows))


def log(d):
    with L, open(logf, "a") as f: f.write(json.dumps(dict(d, t=round(time.time(), 2))) + "\n")


def handle(req):
    c = req.get("cmd"); res = {}
    with L:
        if c == "ping": res = {"pong": True}
        elif c == "power.status":
            res = {"present": True, "percent": S["percent"], "charging": S["charging"], "level": S["level"]}
            if S["lid"] is not None: res["lid"] = S["lid"]
        elif c == "settings.get": res = {"value": S["brightness"]} if req.get("key") == "display.brightness" else {"value": None}
        elif c == "settings.set":
            if req.get("key") == "display.brightness": S["brightness"] = req["value"]
        elif c == "settings.all": res = {"values": {"overlay.enabled": True, "ui.appearance": "dark", "display.brightness": S["brightness"], "audio.volume": 50}}
        elif c == "overlay.rows": res = rows_json["result"]
        elif c == "overlay.state": res = {"toggles": S["toggles"]}
        elif c == "wifi.status": res = {"enabled": True, "linked": True}
        elif c == "app.poll":
            if S["wants"]: res = {"want": S["wants"].pop(0)}
    return {"v": 1, "id": req.get("id"), "ok": True, "result": res} if c in (
        "ping", "app.beat", "power.status", "settings.get", "settings.set", "settings.all", "overlay.rows", "overlay.state", "wifi.status",
        "power.sleep", "app.poll", "app.ack") else {"v": 1, "id": req.get("id"), "ok": False, "error": "unknown_cmd"}


class H(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline()
        try: req = json.loads(line)
        except ValueError: return
        if req.get("cmd") not in ("app.poll", "overlay.state", "power.status", "settings.get", "settings.all"): log(req)  # polls are noise
        self.wfile.write((json.dumps(handle(req), separators=(",", ":")) + "\n").encode())


class C(socketserver.StreamRequestHandler):
    def handle(self):
        w = self.rfile.readline().decode().split()
        out = "ok"
        with L:
            if w[:1] == ["set"]:
                k, v = w[1], w[2]
                if k == "power.percent": S["percent"] = int(v)
                elif k == "power.level": S["level"] = int(v)
                elif k == "power.charging": S["charging"] = v == "true"
                elif k == "brightness": S["brightness"] = int(v)
                elif k == "lid": S["lid"] = v == "closed"
            elif w[:1] == ["toggle"]: S["toggles"] += 1
            elif w[:1] == ["want"]: S["seq"] += 1; S["wants"].append({"op": w[1], "seq": S["seq"], "slot": int(w[2])})
            elif w[:1] == ["state"]: out = json.dumps({k: v for k, v in S.items() if k != "wants"})
        self.wfile.write((out + "\n").encode())


class U(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): daemon_threads = True


for p in (sock, ctl):
    if os.path.exists(p): os.unlink(p)
a, b = U(sock, H), U(ctl, C)
os.chmod(sock, 0o666); os.chmod(ctl, 0o666)
threading.Thread(target=b.serve_forever, daemon=True).start()
a.serve_forever()
