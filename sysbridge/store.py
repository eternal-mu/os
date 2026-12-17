"""The one settings store: versioned JSON, validated keys. Every frontend (Azahar HLE, melonDS, a settings app) reads and
writes through the sysbridge socket; nothing else owns these values."""
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from schema import KEYS, META, screen_coupling  # noqa: E402  (the key table lives in schema.py)

SCHEMA = 2


def migrate(doc):
    """Bring an older on-disk document to SCHEMA. Unknown/newer documents are kept as-is by the caller refusing to write."""
    v = doc.get("schema", 0)
    if v == 0:  # pre-schema files were a bare {key: value} object
        doc, v = {"schema": 1, "values": {k: val for k, val in doc.items() if k != "schema"}}, 1
    if v == 1:  # screen modes became Fit / Fill / Matched plus the Integer scale switch: original -> fit, integer -> fit + Integer scale on
        vals = dict(doc.get("values") or {})
        for k in ("screen.top.mode", "screen.bottom.mode"):
            if vals.get(k) == "original":
                vals[k] = "fit"
            elif vals.get(k) == "integer":
                vals[k], vals["screen.integer"] = "fit", True
        doc = {"schema": 2, "values": vals}
    return doc


class Store:
    def __init__(self, path=None):
        self.path, self.lock, self.values = path, threading.Lock(), {k: d for k, (_, _, _, d) in KEYS.items()}
        self.readonly = False
        self.stamps = {}  # key -> epoch seconds of the last accepted set (docs/home-settings.md: "last write wins" between EternalOS Settings and the homes)
        self.rev = 1  # bumped by every accepted set(): lets a poller (Azahar's NetBridge) skip settings.all while nothing changed
        if path and os.path.exists(path):
            try:
                doc = json.load(open(path))
                if doc.get("schema", 0) > SCHEMA:
                    self.readonly = True  # written by a newer sysbridge: never clobber it
                else:
                    for k, v in migrate(doc)["values"].items():
                        if k in KEYS and self._ok(k, v):
                            self.values[k] = v
                    for k, t in (doc.get("stamps") or {}).items():  # additive: an older file has none, an older sysbridge ignores it
                        if k in KEYS and isinstance(t, (int, float)) and not isinstance(t, bool):
                            self.stamps[k] = float(t)
            except (ValueError, OSError):
                pass

    @staticmethod
    def _ok(key, v):
        t, lo, hi, _ = KEYS[key]
        if t is bool:
            return isinstance(v, bool)
        if t is int:
            return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi
        ch = META.get(key, {}).get("choices")
        return isinstance(v, str) and 0 < len(v) < 64 and (ch is None or v in ch)

    def get(self, key):
        if key not in KEYS:
            raise KeyError(key)
        return self.values[key]

    def set(self, key, v):
        self.set_many({key: v})

    def user_set(self):
        """The user.* keys the user set (in EternalOS Settings, or in a home that was read back): a stamp, or a value other than the default.
        Everything else is EternalOS's own default, which is never written into a home (docs/home-settings.md)."""
        return sorted(k for k in KEYS if k.startswith("user.") and (self.stamps.get(k, 0) > 0 or self.get(k) != KEYS[k][3]))

    def stamp(self, key):
        """When `key` was last set (epoch seconds), 0 when never since stamps exist."""
        return self.stamps.get(key, 0)

    def set_many(self, changes, ts=None):
        """`ts`: when the change really happened (a home's own write, found later); default now."""
        ts = time.time() if ts is None else float(ts)
        for key, v in changes.items():
            if key not in KEYS or not self._ok(key, v):
                raise ValueError("bad_value")
        with self.lock:
            for key, v in changes.items():
                extra = screen_coupling(self.values, key, v)
                self.values[key] = v
                self.values.update(extra)
                self.stamps[key] = ts
            self.rev += 1
            self._save()

    def _save(self):
        if not self.path or self.readonly:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"schema": SCHEMA, "values": self.values, "stamps": self.stamps}, f)
            f.flush()
            os.fsync(f.fileno())  # a power cut after a home's setting was read back must not lose it
        os.replace(tmp, self.path)
