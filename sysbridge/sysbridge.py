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
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backends import FakeWifi, NMWifi, WifiError  # noqa: E402


class Bridge:
    """Dispatches commands. wifi.scan answers from a cache refreshed in the background (a live nmcli rescan takes seconds
    and the 3DS HLE calls it from the emulation thread); {"fresh":true} forces a rescan."""

    def __init__(self, wifi, scan_every=None):
        self.wifi, self.cache, self.lock = wifi, None, threading.Lock()
        if scan_every:
            threading.Thread(target=self._scan_loop, args=(scan_every,), daemon=True).start()

    def _scan_loop(self, every):
        while True:
            try:
                self.rescan()
            except Exception:
                pass
            time.sleep(every)

    def rescan(self):
        nets = self.wifi.scan(rescan=True)
        with self.lock:
            self.cache = nets
        return nets

    def handle(self, req):
        cmd, w = req.get("cmd"), self.wifi
        try:
            if cmd == "ping":
                return {"pong": True}
            if cmd == "wifi.scan":
                if req.get("fresh"):
                    return {"networks": self.rescan()}
                with self.lock:
                    cached = self.cache
                return {"networks": cached if cached is not None else w.scan()}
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
    make_server(a.socket, Bridge(wifi, scan_every=6)).serve_forever()


if __name__ == "__main__":
    main()
