"""The 3DS HOME theme file formats (docs/themes.md section 1): LZ11 bodies, BCSTM / SMDH sanity checks, ThemeManage.bin and the theme part
of HOME's SaveData.dat. Pure bytes in, bytes out; every refusal is a ThemesError."""
import struct

from .errors import ThemesError

BODY_MAX = 0x150000        # BodyCache.bin: one body_LZ.bin slot
BGM_MAX = 0x337000         # BgmCache.bin / BgmCache_NN.bin: one bgm.bcstm slot
MANAGE_SIZE = 0x800
SMDH_SIZE = 0x36C0
SAVEDATA_MIN = 0x1426      # the theme fields of SaveData.dat end here
SHUFFLE_MAX = 10
DECOMP_MAX = 0x800000      # a decompressed body bigger than this is not a theme
TYPE_CACHE = 3             # theme entry type: the SD cache


def _bad(detail, code="bad_package"):
    raise ThemesError(code, detail)


def lz11_decompress(data):
    if len(data) < 4 or data[0] != 0x11:
        _bad("bad_body")
    size, pos = int.from_bytes(data[1:4], "little"), 4
    if size == 0:
        if len(data) < 8:
            _bad("bad_body")
        size, pos = struct.unpack_from("<I", data, 4)[0], 8
    if size > DECOMP_MAX:
        _bad("bad_body")
    out = bytearray()
    n = len(data)
    while len(out) < size:
        if pos >= n:
            _bad("bad_body")
        flags, pos = data[pos], pos + 1
        for bit in range(8):
            if len(out) >= size:
                break
            if not flags & (0x80 >> bit):
                if pos >= n:
                    _bad("bad_body")
                out.append(data[pos])
                pos += 1
                continue
            if pos >= n:
                _bad("bad_body")
            hi = data[pos] >> 4
            need = 4 if hi == 1 else 3 if hi == 0 else 2
            if pos + need > n:
                _bad("bad_body")
            b = data[pos:pos + need]
            pos += need
            if hi == 0:
                length, disp = (((b[0] & 0xF) << 4) | (b[1] >> 4)) + 0x11, (((b[1] & 0xF) << 8) | b[2]) + 1
            elif hi == 1:
                length, disp = (((b[0] & 0xF) << 12) | (b[1] << 4) | (b[2] >> 4)) + 0x111, (((b[2] & 0xF) << 8) | b[3]) + 1
            else:
                length, disp = (b[0] >> 4) + 1, (((b[0] & 0xF) << 8) | b[1]) + 1
            if disp > len(out):
                _bad("bad_body")
            for _ in range(min(length, size - len(out))):
                out.append(out[-disp])
    return bytes(out)


def lz11_store(raw):
    """`raw` as an LZ11 stream without compressing: a zero flag byte before every 8 literals (what the theme installers write)."""
    if len(raw) >= 1 << 24:
        _bad("body_too_big")
    out = bytearray(b"\x11" + struct.pack("<I", len(raw))[:3])
    for i in range(0, len(raw), 8):
        out.append(0)
        out += raw[i:i + 8]
    return bytes(out)


def validate_body(data):
    """body_LZ.bin -> {size: decompressed size, bgm_flag}; the header fields 3dbrew documents must be in range."""
    if not data:
        _bad("missing_body")
    if len(data) > BODY_MAX:
        _bad("body_too_big")
    raw = lz11_decompress(data)
    if len(raw) < 0x50:
        _bad("bad_body")
    u = lambda o: struct.unpack_from("<I", raw, o)[0]  # noqa: E731
    if u(0) != 1 or u(0xC) >= 4 or u(0x20) >= 4 or u(0x20) == 2 or any(u(o) >= 2 for o in (0x2C, 0x34, 0x3C, 0x48)):
        _bad("bad_body")
    return {"size": len(raw), "bgm_flag": raw[5]}


def with_bgm_flag(body):
    """A body that ships with a bgm.bcstm needs byte 5 = 1 or HOME never plays it: set it (stored LZ11) when it is 0."""
    raw = lz11_decompress(body)
    if len(raw) < 6 or raw[5] != 0:
        return body
    out = lz11_store(raw[:5] + b"\x01" + raw[6:])
    if len(out) > BODY_MAX:
        _bad("body_too_big")
    return out


def validate_bgm(data):
    if not data or len(data) < 0x40 or data[:4] != b"CSTM" or data[4:6] not in (b"\xff\xfe", b"\xfe\xff"):
        if len(data or b"") > BGM_MAX:
            _bad("bgm_too_big")
        _bad("bad_bgm")
    if len(data) > BGM_MAX:
        _bad("bgm_too_big")


def parse_smdh(data):
    """info.smdh -> {name, description, author} (English, else the first language that has a name)."""
    if len(data) != SMDH_SIZE or data[:4] != b"SMDH":
        _bad("bad_smdh")

    def s(o, n):
        return data[o:o + n].decode("utf-16-le", "replace").split("\0")[0].strip()

    for lang in [1] + [i for i in range(16) if i != 1]:
        o = 8 + lang * 0x200
        if s(o, 0x80):
            return {"name": s(o, 0x80), "description": s(o + 0x80, 0x100), "author": s(o + 0x180, 0x80)}
    return {"name": "", "description": "", "author": ""}


def _old(old, size):
    return bytearray(old) if old is not None and len(old) == size else bytearray(size)


def build_manage(old, mode, body_sizes, bgm_sizes):
    """ThemeManage.bin for a single (one size each) or shuffle (2..10) install. Only the fields of docs/themes.md are written."""
    n = len(body_sizes) if isinstance(body_sizes, list) else -1
    if mode not in ("single", "shuffle") or n != len(bgm_sizes) or (n != 1 if mode == "single" else not 2 <= n <= SHUFFLE_MAX):
        raise ThemesError("bad_request", "sizes")
    m = _old(old, MANAGE_SIZE)
    struct.pack_into("<8I", m, 0, 1, 0, 0, 0, 0xFF, 1, 0xFF, 0x200)
    if mode == "single":
        struct.pack_into("<II", m, 8, body_sizes[0], bgm_sizes[0])
    else:
        struct.pack_into("<10I", m, 0x338, *(list(body_sizes) + [0] * (10 - n)))
        struct.pack_into("<10I", m, 0x360, *(list(bgm_sizes) + [0] * (10 - n)))
    return bytes(m)


def reset_manage(old):
    m = _old(old, MANAGE_SIZE)
    struct.pack_into("<II", m, 8, 0, 0)
    m[0x338:0x388] = bytes(0x50)
    return bytes(m)


def _savedata(old):
    if old is None or len(old) < SAVEDATA_MIN:
        raise ThemesError("no_home", "SaveData.dat")
    return bytearray(old)


def patch_savedata(old, mode, count=1):
    """HOME's SaveData.dat with the theme selection set; every byte outside 0x13B8..0x1426 is kept."""
    if mode == "shuffle" and not 2 <= count <= SHUFFLE_MAX:
        raise ThemesError("bad_request", "shuffle count")
    s = _savedata(old)
    s[0x13B8:0x1410] = bytes(0x58)
    s[0x141B] = 0
    if mode == "single":
        s[0x13B8:0x13C0] = struct.pack("<IBBBB", 0xFF, 0, TYPE_CACHE, 0, 0)
    else:
        for i in range(count):
            s[0x13C0 + 8 * i:0x13C8 + 8 * i] = struct.pack("<IBBBB", i, 0, TYPE_CACHE, 0, 0)
        s[0x1410:0x141B] = bytes([0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 0])
        s[0x141B] = 1
        s[0x141C:0x1426] = bytes(range(10))
    return bytes(s)


def reset_savedata(old):
    s = _savedata(old)
    s[0x13B8:0x1410] = bytes(0x58)
    s[0x141B] = 0
    return bytes(s)


def theme_state(manage, savedata):
    """What HOME is set to use: {mode: default | single | shuffle | other, body_sizes, bgm_sizes} (sizes of the cache slots in use)."""
    out = {"mode": "default", "body_sizes": [], "bgm_sizes": []}
    if savedata is None or len(savedata) < SAVEDATA_MIN:
        return out
    m = manage if manage is not None and len(manage) == MANAGE_SIZE else bytes(MANAGE_SIZE)
    typ = savedata[0x13BD]
    if savedata[0x141B] == 1:
        n = 0
        while n < SHUFFLE_MAX and savedata[0x13C0 + 8 * n + 5] == TYPE_CACHE:
            n += 1
        if n:
            return {"mode": "shuffle", "body_sizes": list(struct.unpack_from("<%dI" % n, m, 0x338)), "bgm_sizes": list(struct.unpack_from("<%dI" % n, m, 0x360))}
    if typ == TYPE_CACHE:
        return {"mode": "single", "body_sizes": [struct.unpack_from("<I", m, 8)[0]], "bgm_sizes": [struct.unpack_from("<I", m, 0xC)[0]]}
    if typ in (1, 2, 5):
        out["mode"] = "other"
    return out
