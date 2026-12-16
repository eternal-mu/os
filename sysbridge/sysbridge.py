#!/usr/bin/env python3
"""sysbridge: owns the Linux system for the 3DS HLE services. One JSON object per line over a Unix socket.
  -> {"id":1,"cmd":"wifi.scan"}      <- {"id":1,"ok":true,"result":{...}}   (or {"ok":false,"error":"code"})
Commands: ping, wifi.scan, wifi.status, wifi.slot_set{slot,ssid,security,passphrase}, wifi.slot_get{slot},
wifi.slot_delete{slot}, wifi.connect{slot}, wifi.disconnect, wifi.enable{enabled}; hello, settings.all/get/set,
power.status, power.off/reboot/sleep, time.get/set, ota.* (ota/). Full reference: docs/sysbridge-api.md."""
import argparse
import json
import os
import socketserver
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backends import FakeWifi, NMWifi, WifiError  # noqa: E402
from hw import PowerCtl, Clock, FakeBattery, Mixer, SysfsBacklight, SysfsBattery, load_profile  # noqa: E402
from store import KEYS, SCHEMA, Store  # noqa: E402
import ota_hook  # noqa: E402

API = 1  # socket protocol version; bump only on breaking changes. Additive commands/fields do not bump it.


class Bridge:
    """Dispatches commands. wifi.scan answers from a cache refreshed in the background (a live nmcli rescan takes seconds
    and the 3DS HLE calls it from the emulation thread); {"fresh":true} forces a rescan."""

    def __init__(self, wifi, scan_every=None, battery=None, backlight=None, mixer=None, clock=None, store=None, profile=None, ota=None, power=None):
        self.wifi, self.cache, self.lock = wifi, None, threading.Lock()
        self.battery, self.backlight, self.mixer = battery or FakeBattery(), backlight or SysfsBacklight(None), mixer or Mixer()
        self.power = power or PowerCtl()
        self.clock, self.store, self.profile = clock or Clock(), store or Store(), profile or {"profile": 1, "name": "none"}
        self.ota = ota  # ota.OtaApi or None (docs/ota.md)
        self._apply_all()
        if scan_every:
            threading.Thread(target=self._scan_loop, args=(scan_every,), daemon=True).start()

    def _apply_all(self):
        """Push stored settings to the hardware at start-up (the store is the source of truth)."""
        self.backlight.set(self.store.get("display.brightness"))
        self.mixer.set(0 if self.store.get("audio.mute") else self.store.get("audio.volume"))

    def _apply(self, key, v):
        if key == "display.brightness":
            self.backlight.set(v)
        elif key in ("audio.volume", "audio.mute"):
            self.mixer.set(0 if self.store.get("audio.mute") else self.store.get("audio.volume"))
        elif key == "time.zone":
            self.clock.set_zone(v)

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
            if cmd == "hello":  # capability probe: clients check "api" before using anything else
                return {"api": API, "name": "sysbridge", "schema": 1, "device": self.profile.get("name"),
                        "settings": sorted(KEYS), "ota": self.ota is not None}
            if cmd.startswith("ota."):
                return ota_hook.dispatch(self.ota, cmd, req)
            if cmd == "settings.all":
                return {"values": dict(self.store.values)}
            if cmd == "settings.get":
                return {"value": self.store.get(req["key"])}
            if cmd == "settings.set":
                self.store.set(req["key"], req["value"])
                self._apply(req["key"], req["value"])
                return {}
            if cmd == "power.status":
                return self.battery.status()
            if cmd in ("power.off", "power.reboot", "power.sleep"):
                self.power.act({"power.off": "poweroff", "power.reboot": "reboot", "power.sleep": "suspend"}[cmd])
                return {}
            if cmd == "time.get":
                return {"epoch": self.clock.get(), "zone": self.store.get("time.zone")}
            if cmd == "time.set":
                self.clock.set(int(req["epoch"]))
                return {}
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
                if req["enabled"] and hasattr(w, "restore"):
                    threading.Thread(target=w.restore, daemon=True).start()  # rejoin without blocking the reply
                return w.status()
        except (KeyError, TypeError):  # missing/invalid field or unknown settings key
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
                    out = {"v": API, "id": rid, "ok": True, "result": bridge.handle(req)}
                except WifiError as e:
                    out = {"v": API, "id": rid, "ok": False, "error": e.code}
                except ValueError as e:
                    out = {"v": API, "id": rid, "ok": False, "error": str(e) if str(e) in ("bad_request", "unknown_cmd", "bad_value") else "bad_request"}
                except Exception as e:  # never die on a backend fault
                    out = {"v": API, "id": rid, "ok": False, "error": "internal", "detail": str(e)}
                try:
                    self.wfile.write((json.dumps(out) + "\n").encode())
                except (BrokenPipeError, ConnectionResetError):
                    return  # client hung up before the reply: not an error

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
    ap.add_argument("--profile", help="device profile JSON (default /etc/eternalos/device.json)")
    ap.add_argument("--state", default="/var/lib/eternalos/settings.json", help="settings store file")
    ap.add_argument("--ota", default="/etc/eternalos/ota.json", help="OTA config (absent file = no OTA)")
    ap.add_argument("--fake", help="JSON file of fake networks {ssid:{security,signal,psk}} (no NetworkManager)")
    a = ap.parse_args()
    wifi = FakeWifi(json.load(open(a.fake))) if a.fake else NMWifi()
    prof = load_profile(a.profile)
    bat, bl = prof.get("battery") or {}, prof.get("backlight") or {}
    make_server(a.socket, Bridge(wifi, scan_every=6, battery=SysfsBattery(bat.get("path")), backlight=SysfsBacklight(bl.get("path")),
                                 mixer=Mixer((prof.get("audio") or {}).get("backend", "none")), store=Store(a.state),
                                 profile=prof,
                                 ota=ota_hook.load(a.ota, prof.get("name"), a.state, SCHEMA))).serve_forever()


if __name__ == "__main__":
    main()
