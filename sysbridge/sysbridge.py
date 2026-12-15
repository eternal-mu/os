#!/usr/bin/env python3
"""sysbridge: owns the Linux system for the 3DS HLE services. One JSON object per line over a Unix socket.
  -> {"id":1,"cmd":"wifi.scan"}      <- {"id":1,"ok":true,"result":{...}}   (or {"ok":false,"error":"code"})
Commands: ping, wifi.scan, wifi.status, wifi.slot_set{slot,ssid,security,passphrase}, wifi.slot_get{slot},
wifi.slot_delete{slot}, wifi.connect{slot}, wifi.disconnect, wifi.enable{enabled}."""
import argparse
import json
import os
import socketserver
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backends import FakeWifi, NMWifi, WifiError  # noqa: E402


class Bridge:
    def __init__(self, wifi):
        self.wifi = wifi

    def handle(self, req):
        cmd, w = req.get("cmd"), self.wifi
        try:
            if cmd == "ping":
                return {"pong": True}
            if cmd == "wifi.scan":
                return {"networks": w.scan()}
            if cmd == "wifi.status":
                return w.status()
            if cmd == "wifi.slot_set":
                w.slot_set(int(req["slot"]), req["ssid"], req.get("security", "open"), req.get("passphrase", ""))
                return {}
            if cmd == "wifi.slot_get":
                return w.slot_get(int(req["slot"]))
            if cmd == "wifi.slot_delete":
                w.slot_delete(int(req["slot"]))
                return {}
            if cmd == "wifi.connect":
                w.connect(int(req["slot"]))
                return w.status()
            if cmd == "wifi.disconnect":
                w.disconnect()
                return {}
            if cmd == "wifi.enable":
                w.set_enabled(bool(req["enabled"]))
                return w.status()
        except (KeyError, TypeError):
            raise ValueError("bad_request")
        raise ValueError("unknown_cmd")


def make_server(path, bridge):
    class H(socketserver.StreamRequestHandler):
        def handle(self):
            for line in self.rfile:
                rid = None
                try:
                    req = json.loads(line)
                    rid = req.get("id")
                    out = {"id": rid, "ok": True, "result": bridge.handle(req)}
                except WifiError as e:
                    out = {"id": rid, "ok": False, "error": e.code}
                except ValueError as e:
                    out = {"id": rid, "ok": False, "error": str(e) if str(e) in ("bad_request", "unknown_cmd") else "bad_request"}
                except Exception as e:  # never die on a backend fault
                    out = {"id": rid, "ok": False, "error": "internal", "detail": str(e)}
                self.wfile.write((json.dumps(out) + "\n").encode())

    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True
    if os.path.exists(path):
        os.unlink(path)
    srv = S(path, H)
    os.chmod(path, 0o666)
    return srv


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default="/run/sysbridge.sock")
    ap.add_argument("--fake", help="JSON file of fake networks {ssid:{security,signal,psk}} (no NetworkManager)")
    a = ap.parse_args()
    wifi = FakeWifi(json.load(open(a.fake))) if a.fake else NMWifi()
    make_server(a.socket, Bridge(wifi)).serve_forever()


if __name__ == "__main__":
    main()
