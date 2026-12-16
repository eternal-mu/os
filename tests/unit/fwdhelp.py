"""A synthetic forwarder template for the unit tests: a decrypted NCCH (header, ExHeader, ExeFS with `.code` holding the game-id marker, `icon`, `banner`)
built byte by byte from the public NCCH/ExeFS docs, with real hashes so a test can check the patcher keeps them consistent. Our own bytes only."""
import hashlib
import struct

MU = 0x200
MARK = b"DSFWD001"
SLOT = MARK + b"?" * 16 + b"?" * 8            # magic, game id, mode (what forwarder/main.c carries; games/forwarder.py MARKER)
DEFAULT_TID = 0x0004000000D5C000


def sha(b):
    return hashlib.sha256(b).digest()


def smdh(color=0x07E0):
    d = bytearray(0x36C0)
    d[0:4] = b"SMDH"
    for lang in range(16):
        b = 8 + lang * 0x200
        d[b:b + 0x80] = "Template".encode("utf-16-le").ljust(0x80, b"\0")
        d[b + 0x180:b + 0x200] = "Template".encode("utf-16-le").ljust(0x80, b"\0")
    struct.pack_into("<2304H", d, 0x24C0, *([color] * 2304))
    struct.pack_into("<576H", d, 0x2040, *([color] * 576))
    return bytes(d)


def template(tid=DEFAULT_TID, code_extra=b"", marks=1, nocrypto=True, with_icon=True):
    pad = lambda b: b + b"\0" * (-len(b) % MU)
    code = b"\x01\x02\x03\x04" * 16 + SLOT * marks + b"\xAA" * 40 + code_extra
    files = [(b".code", code), (b"banner", b"\xBB" * 0x100)] + ([(b"icon", smdh())] if with_icon else [])
    exefs, off, hdr = bytearray(MU), 0, []
    body = b""
    for i, (n, d) in enumerate(files):
        struct.pack_into("<8sII", exefs, i * 16, n, len(body), len(d))
        exefs[0xC0 + 0x20 * (9 - i):0xC0 + 0x20 * (10 - i)] = sha(d)
        body += pad(d)
    exefs = bytes(exefs) + body
    ex = bytearray(0x800)
    ex[0:8] = b"TEMPLATE"
    struct.pack_into("<Q", ex, 0x1C8, tid)       # jump id
    struct.pack_into("<Q", ex, 0x200, tid)       # ARM11 local system capabilities: program id
    h = bytearray(MU)
    h[0x100:0x104] = b"NCCH"
    struct.pack_into("<I", h, 0x104, (MU + 0x800 + len(exefs)) // MU)
    struct.pack_into("<Q", h, 0x108, tid)
    struct.pack_into("<Q", h, 0x118, tid)
    h[0x150:0x160] = b"CTR-P-ETOS".ljust(16, b"\0")
    h[0x160:0x180] = sha(bytes(ex[:0x400]))
    struct.pack_into("<I", h, 0x180, 0x400)
    h[0x188 + 7] = 0x04 if nocrypto else 0
    struct.pack_into("<III", h, 0x1A0, 1 + 4, len(exefs) // MU, 1)
    h[0x1C0:0x1E0] = sha(exefs[:MU])
    return bytes(h) + bytes(ex) + exefs


def files(cxi):
    """-> (header, exheader, {name: bytes}, exefs header) of an NCCH built like template()."""
    eo, es, hs = struct.unpack_from("<III", cxi, 0x1A0)
    exefs = cxi[eo * MU:(eo + es) * MU]
    out = {}
    for i in range(10):
        n, o, s = struct.unpack_from("<8sII", exefs, i * 16)
        if s:
            out[n.rstrip(b"\0").decode()] = exefs[MU + o:MU + o + s]
    return cxi[:MU], cxi[MU:MU + 0x800], out, exefs[:MU]
