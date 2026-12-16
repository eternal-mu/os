"""Fixtures for the saves tests: a fake device with a 3DS (Azahar) tree and a melonDS saves dir, in a temp dir."""
import hashlib
import os
import tempfile
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))

Z = "0" * 32
TID = "0004000000055d00"            # title ids only: no game names anywhere in tests, logs or file names
TID2 = "00040000001b5100"
SAVE = f"sdmc/Nintendo 3DS/{Z}/{Z}/title/00040000/{TID}/data/00000001.sav"
SAVE2 = f"sdmc/Nintendo 3DS/{Z}/{Z}/title/00040000/{TID2}/data/00000001/save.bin"
EXTDATA = f"sdmc/Nintendo 3DS/{Z}/{Z}/extdata/00000000/0000a1b2/user/0000"
NANDSAVE = f"nand/data/{Z}/sysdata/00010011/00000000"
GAME = f"sdmc/Nintendo 3DS/{Z}/{Z}/title/00040000/{TID}/content/00000000.app"   # not a save: never backed up
DS_SAV = "ds/0001.sav"
DSI_SAV = "dsi/0002.sav"

INCLUDE_3DS = ["sdmc/Nintendo 3DS/*/*/title/00040000/*/data/**", "sdmc/Nintendo 3DS/*/*/extdata/**", "nand/data/*/sysdata/**"]


def sha(b):
    return hashlib.sha256(b).hexdigest()


def rd(p):
    with open(p, "rb") as f:
        return f.read()


def tree(base):
    """{relative path: bytes} of every regular file under base (a snapshot to compare against)."""
    out = {}
    for d, _, fs in os.walk(base):
        for f in fs:
            p = os.path.join(d, f)
            out[os.path.relpath(p, base)] = rd(p)
    return out


class DeviceCase(unittest.TestCase):
    def setUp(self):
        from unittest import mock
        from saves import store
        p = mock.patch.object(store, "SYNC", False)     # fsync is slow on a busy disk; test_saves.Durability proves it is called
        p.start()
        self.addCleanup(p.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.azahar, self.ms, self.backups, self.transfer = (os.path.join(t, n) for n in ("azahar", "saves", "backups", "transfer"))
        for d in (self.azahar, self.ms, self.backups, self.transfer):
            os.makedirs(d)
        self.roots = {"azahar": {"path": self.azahar, "include": INCLUDE_3DS}, "eternalos-saves": {"path": self.ms, "include": ["**"]}}
        self.clock = [1_800_000_000]    # 2027-01-15 08:00:00 UTC; tests advance it
        self.free = [10 << 30]

    def now(self):
        return self.clock[0]

    def free_fn(self, path):
        return self.free[0]

    def put(self, root, rel, data=b"x"):
        p = os.path.join(self.roots[root]["path"], rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def get(self, root, rel):
        return rd(os.path.join(self.roots[root]["path"], rel))

    def exists(self, root, rel):
        return os.path.exists(os.path.join(self.roots[root]["path"], rel))

    def populate(self):
        self.put("azahar", SAVE, b"save-one" * 100)
        self.put("azahar", SAVE2, b"save-two")
        self.put("azahar", EXTDATA, b"ext")
        self.put("azahar", NANDSAVE, b"nand")
        self.put("azahar", GAME, b"G" * 5000)
        self.put("eternalos-saves", DS_SAV, b"ds-save")
        self.put("eternalos-saves", DSI_SAV, b"dsi-save")

    def saves_state(self):
        return {r: tree(self.roots[r]["path"]) for r in self.roots}

    def snap(self, version="0.3.1", **kw):
        from saves import store
        kw.setdefault("now", self.now)
        kw.setdefault("free_fn", self.free_fn)
        return store.snapshot(self.roots, self.backups, version, **kw)

    def backup_dirs(self):
        return sorted(n for n in os.listdir(self.backups) if n != ".lock")
