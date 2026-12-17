"""The ota.* command set for sysbridge (docs/sysbridge-api.md). Long work runs on one background thread; callers poll
ota.status. All errors are OtaError codes."""
import json
import os
import threading

from . import manifest as mf
from .bootctl import AndroidAB, FakeBootControl, NoSlots, UBootEnv
from .engine import Config, Engine
from .errors import OtaError


class OtaApi:
    def __init__(self, engine):
        self.e, self.lock, self.worker = engine, threading.Lock(), None
        self.on_failure = None  # callable(step, code): a background step failed (crash reports, docs/crash-reports.md); set by sysbridge

    def _busy(self):
        return self.worker is not None and self.worker.is_alive()

    def _failed(self, step, code):
        if self.on_failure:
            try:
                self.on_failure(step, code)
            except Exception:  # noqa: BLE001  (reporting never breaks an update)
                pass

    def _spawn(self, fn):
        with self.lock:
            if self._busy():
                raise OtaError("busy", "another update step is running")
            def run():
                try:
                    fn()
                except OtaError as e:
                    self.e.st["last_error"] = e.code
                    self._failed("apply", e.code)
                except Exception as e:  # never kill the thread silently
                    self.e.st["last_error"] = "internal"
                    self.e.st["last_error_detail"] = str(e)
                    self._failed("apply", "internal")
            self.worker = threading.Thread(target=run, daemon=True)
            self.worker.start()

    def handle(self, cmd, req):
        e = self.e
        if cmd == "ota.status":
            s = e.status()
            s["busy"] = self._busy()
            return s
        if cmd == "ota.check":
            if self._busy():
                raise OtaError("busy")
            return e.check()
        if cmd == "ota.apply":  # background: poll ota.status; state goes downloading -> reboot_required
            self._spawn(e.apply if req.get("switch", True) else e.prepare)
            return {"started": True}
        if cmd == "ota.cancel":
            e.cancelled = True
            return {}
        if cmd == "ota.rollback":
            if self._busy():
                raise OtaError("busy")
            return e.rollback()
        if cmd == "ota.mark_good":
            return e.mark_good()
        if cmd == "ota.channel":
            if "channel" in req:
                e.set_channel(req["channel"])
            return {"channel": e.st["channel"]}
        if cmd == "ota.auto":
            if "enabled" in req:
                e.set_auto(req["enabled"])
            return {"enabled": e.st["auto"]}
        raise ValueError("unknown_cmd")


def build_bootctl(c):
    t = c.get("type")
    if t == "fake":
        return FakeBootControl(c["root"], c.get("slot_size", 1 << 20))
    if t == "none":
        return NoSlots()
    if t == "android_ab":
        return AndroidAB(c["targets"])
    if t == "uboot":
        kw = {k: c[k] for k in ("env_path", "mountpoint", "slot_file", "lock_path") if k in c}
        if c.get("esp"):
            kw["esp_dev"] = c["esp"]
            kw.setdefault("env_path", c.get("mountpoint", "/run/eternalos/esp") + "/eternalos/env.txt")
        return UBootEnv(c.get("targets"), **kw)
    raise OtaError("bad_config", f"bootctl type {t!r}")


def from_file(path, device, store_path=None, store_schema=1):
    """/etc/eternalos/ota.json -> OtaApi.
    {"manifest_url": {"stable": URL, "beta": URL}, "pubkeys", "state_dir", "release", "channel_default", "bootctl": {...},
     "hosts": [extra host:port blobs may be named on], "allow_http": false (tests only)}"""
    c = json.load(open(path))
    keys = mf.load_pubkeys(open(c["pubkeys"]).read())
    release = json.load(open(c["release"]))
    cfg = Config(c.get("state_dir", "/var/lib/eternalos/ota"), keys, device, release, c["manifest_url"], store_path, store_schema,
                 c.get("channel_default", "stable"), bool(c.get("allow_http", False)), c.get("hosts", ()))
    return OtaApi(Engine(cfg, build_bootctl(c["bootctl"])))
