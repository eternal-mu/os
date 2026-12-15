"""The one settings store: versioned JSON, validated keys. Every frontend (Azahar HLE, melonDS, a settings app) reads and
writes through the sysbridge socket; nothing else owns these values."""
import json
import os
import threading

SCHEMA = 1
# key -> (type, lo, hi, default)   ranges inclusive; types: int | bool | str
KEYS = {
    "display.brightness": (int, 1, 100, 100),
    "audio.volume": (int, 0, 100, 50),
    "audio.mute": (bool, None, None, False),
    "time.zone": (str, None, None, "UTC"),
}


def migrate(doc):
    """Bring an older on-disk document to SCHEMA. Unknown/newer documents are kept as-is by the caller refusing to write."""
    v = doc.get("schema", 0)
    if v == 0:  # pre-schema files were a bare {key: value} object
        doc = {"schema": 1, "values": {k: val for k, val in doc.items() if k != "schema"}}
    return doc


class Store:
    def __init__(self, path=None):
        self.path, self.lock, self.values = path, threading.Lock(), {k: d for k, (_, _, _, d) in KEYS.items()}
        self.readonly = False
        if path and os.path.exists(path):
            try:
                doc = json.load(open(path))
                if doc.get("schema", 0) > SCHEMA:
                    self.readonly = True  # written by a newer sysbridge: never clobber it
                else:
                    for k, v in migrate(doc)["values"].items():
                        if k in KEYS and self._ok(k, v):
                            self.values[k] = v
            except (ValueError, OSError):
                pass

    @staticmethod
    def _ok(key, v):
        t, lo, hi, _ = KEYS[key]
        if t is bool:
            return isinstance(v, bool)
        if t is int:
            return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi
        return isinstance(v, str) and 0 < len(v) < 64

    def get(self, key):
        if key not in KEYS:
            raise KeyError(key)
        return self.values[key]

    def set(self, key, v):
        if key not in KEYS or not self._ok(key, v):
            raise ValueError("bad_value")
        with self.lock:
            self.values[key] = v
            self._save()

    def _save(self):
        if not self.path or self.readonly:
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        json.dump({"schema": SCHEMA, "values": self.values}, open(tmp, "w"))
        os.replace(tmp, self.path)
