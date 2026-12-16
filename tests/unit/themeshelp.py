"""Fixtures for the themes tests: valid synthetic theme files (ours, no third-party data) and a temp Azahar user tree."""
import hashlib
import os
import struct
import tempfile
import unittest
import zipfile

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", ".."))
from themes import store as _store  # noqa: E402
_store.FSYNC = False   # speed only: the writes are the same

SAVEDATA_SIZE = 0x2CB0
EXT = "sdmc/Nintendo 3DS/ID0ID0ID0ID0ID0ID0ID0ID0ID0ID0/ID1ID1ID1ID1ID1ID1ID1ID1ID1ID1/extdata/00000000"
BYSTANDER = EXT + "/0000a1b2/user/0000"
SENTINEL = 0xEE


def sha(b):
    return hashlib.sha256(b).hexdigest()


def lz11_literals(raw):
    """Independent minimal LZ11 writer (all literals) so the tests do not lean on the code under test."""
    out = bytearray(b"\x11" + struct.pack("<I", len(raw))[:3])
    for i in range(0, len(raw), 8):
        out.append(0)
        out += raw[i:i + 8]
    return bytes(out)


def body_raw(bgm_flag=1, top=3, bottom=3, fill=0x41, size=0x400):
    h = bytearray(size)
    struct.pack_into("<I", h, 0, 1)
    h[5] = bgm_flag
    struct.pack_into("<I", h, 0xC, top)
    struct.pack_into("<I", h, 0x20, bottom)
    h[0x50:] = bytes([fill]) * (size - 0x50)
    return bytes(h)


def make_body(**kw):
    return lz11_literals(body_raw(**kw))


def make_bgm(n=0x300, fill=7):
    return b"CSTM" + b"\xff\xfe" + bytes([fill]) * (n - 6)


def make_smdh(name="Cool Theme", desc="A test theme", author="Tester"):
    d = bytearray(0x36C0)
    d[:4] = b"SMDH"
    for lang in (0, 1):
        o = 8 + lang * 0x200
        for off, s in ((0, name), (0x80, desc), (0x180, author)):
            e = s.encode("utf-16-le")
            d[o + off:o + off + len(e)] = e
    return bytes(d)


def put(path, data):
    with open(path, "wb") as f:
        f.write(data)


def get(path):
    with open(path, "rb") as f:
        return f.read()


def write_folder(path, body=None, bgm=None, smdh=None, preview=None):
    os.makedirs(path, exist_ok=True)
    for n, b in (("body_LZ.bin", body), ("bgm.bcstm", bgm), ("info.smdh", smdh), ("preview.png", preview)):
        if b is not None:
            put(os.path.join(path, n), b)
    return path


def write_zip(path, files, prefix=""):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in files.items():
            z.writestr(prefix + n, b)
    return path


def u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


class UserTree(unittest.TestCase):
    """setUp builds a USA Azahar user dir with HOME's extdata (SaveData.dat) and the theme extdata, plus a bystander extdata."""
    HOME, THEME = "0000008f", "000002cd"

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.user = os.path.join(self.t, "azahar")
        self.lib = os.path.join(self.t, "themes")
        self.transfer = os.path.join(self.t, "transfer")
        os.makedirs(self.transfer)
        self.home_user = os.path.join(self.user, EXT, self.HOME, "user")
        self.theme_user = os.path.join(self.user, EXT, self.THEME, "user")
        os.makedirs(self.home_user)
        os.makedirs(self.theme_user)
        self.write(self.home_user, "SaveData.dat", bytes([0xA5]) * SAVEDATA_SIZE)
        self.write(self.theme_user, "ThemeManage.bin", bytes([SENTINEL]) * 0x800)
        self.write(self.theme_user, "BodyCache.bin", bytes(0x150000))
        self.write(self.theme_user, "BgmCache.bin", bytes(0x337000))
        by = os.path.join(self.user, BYSTANDER)
        os.makedirs(os.path.dirname(by))
        put(by, b"user save, never touched")
        self.by = by

    def write(self, d, name, data):
        put(os.path.join(d, name), data)

    def rd(self, d, name):
        return get(os.path.join(d, name))

    def tree(self):
        out = {}
        for r, _d, fs in os.walk(self.user):
            for f in fs:
                p = os.path.join(r, f)
                out[os.path.relpath(p, self.user)] = sha(get(p))
        return out
