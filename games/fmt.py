"""Title and icon from a game file's own header. Never raises: a file we can't read a banner from gets its file name and no icon.
Formats (public docs):
  3DS  SMDH (https://www.3dbrew.org/wiki/SMDH) in the NCCH's ExeFS file `icon` (https://www.3dbrew.org/wiki/ExeFS, NCCH at partition 0 of an NCSD,
       at 0 of a .cxi/.app, at the first content of a .cia): 16 languages x {short 0x80, long 0x100, publisher 0x80} UTF-16LE from 0x08 (English = 1);
       48x48 RGB565 icon at 0x24C0 in 8x8 tiles, Morton order inside a tile.
  DS   banner (https://problemkaputt.de/gbatek.htm#dscartridgeicontitle) at the header's offset 0x68: 32x32 4-bit icon in 8x8 tiles at +0x20,
       16 RGB555 colours at +0x220 (0 = transparent), titles UTF-16LE 0x100 each from +0x240 (English = 1; first line is the title).
Icons come back as PNG bytes.

Homebrew flag (a heuristic from the file's own header; nothing is checked online and a wrong guess only changes how a home groups the game):
  3DS  .3dsx: always. .3ds/.cci/.cxi/.app/.cia: homebrew when ANY of: the NCCH maker code (0x110) is empty or "00" (retail carries a publisher's code);
       the NCCH product code (0x150) does not start with "CTR-"; the title's unique id (bits 8..31 of the title id) is in 0x0F8000-0x0FFFFF, the range
       reserved for development and test titles (3dbrew Title list). A CIA whose content isn't a readable NCCH is judged by the TMD title id alone.
  DS   .nds/.dsi/.srl: homebrew when the header's maker code (0x10) is empty or "00", or its game code (0x0C) is "####" or not four letters/digits
       (libnds and blocksds write "####"/"00" by default; retail has a publisher code and an AAAA-style game code)."""
import os
import struct
import zlib

from . import install as I


def png(w, h, rgba):
    """Minimal RGBA PNG writer (rgba: bytes w*h*4)."""
    raw = b"".join(b"\0" + rgba[y * w * 4:(y + 1) * w * 4] for y in range(h))
    def chunk(t, d):
        c = struct.pack(">I", len(d)) + t + d
        return c + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def _text(b):
    s = b.decode("utf-16-le", "ignore").split("\0")[0]
    return "".join(ch for ch in s if ch >= " " or ch == "\n").strip()


def _morton(i):
    x = y = 0
    for b in range(3):
        x |= ((i >> (2 * b)) & 1) << b
        y |= ((i >> (2 * b + 1)) & 1) << b
    return x, y


def smdh_info(d):
    """SMDH bytes -> (title, icon png | None)."""
    if len(d) < 0x24C0 or d[:4] != b"SMDH":
        return "", None
    title = _text(d[8 + 0x200 + 0x80:8 + 0x200 + 0x180]) or _text(d[8 + 0x200:8 + 0x200 + 0x80]) or _text(d[8 + 0x80:8 + 0x180])
    icon = None
    if len(d) >= 0x24C0 + 0x1200:
        px = bytearray(48 * 48 * 4)
        for t in range(36):
            tx, ty = t % 6, t // 6
            for i in range(64):
                mx, my = _morton(i)
                v = struct.unpack_from("<H", d, 0x24C0 + (t * 64 + i) * 2)[0]
                o = ((ty * 8 + my) * 48 + tx * 8 + mx) * 4
                px[o:o + 4] = bytes(((v >> 11) * 255 // 31, ((v >> 5) & 63) * 255 // 63, (v & 31) * 255 // 31, 255))
        icon = png(48, 48, bytes(px))
    return title, icon


def nds_banner_info(b):
    """Banner bytes (>= 0x840) -> (title, icon png | None)."""
    if len(b) < 0x840:
        return "", None
    title = (_text(b[0x240 + 0x100:0x240 + 0x200]) or _text(b[0x240:0x340])).split("\n")[0].strip()
    pal = struct.unpack_from("<16H", b, 0x220)
    px = bytearray(32 * 32 * 4)
    for t in range(16):
        tx, ty = t % 4, t // 4
        for i in range(32):
            byte = b[0x20 + t * 32 + i]
            for k, c in enumerate((byte & 15, byte >> 4)):
                x, y = (i * 2 + k) % 8, (i * 2 + k) // 8
                v = pal[c]
                o = ((ty * 8 + y) * 32 + tx * 8 + x) * 4
                px[o:o + 4] = bytes(((v & 31) * 255 // 31, ((v >> 5) & 31) * 255 // 31, ((v >> 10) & 31) * 255 // 31, 0 if c == 0 else 255))
    return title, png(32, 32, bytes(px))


def _ncch_homebrew(h, tid=None):
    """h: the NCCH header (0x200 bytes) or b"" ; tid: title id (8 bytes BE) when known from a TMD."""
    if len(h) >= 0x160 and h[0x100:0x104] == b"NCCH":
        tid = h[0x118:0x120][::-1]
        maker = h[0x110:0x112].rstrip(b"\0")
        if maker in (b"", b"00") or not h[0x150:0x154] == b"CTR-":
            return True
    return tid is not None and 0xF8000 <= (struct.unpack(">Q", tid)[0] >> 8) & 0xFFFFFF <= 0xFFFFF


def _nds_homebrew(h):
    code, maker = h[0x0C:0x10], h[0x10:0x12].rstrip(b"\0")
    return maker in (b"", b"00") or code == b"####" or not (len(code) == 4 and code.isalnum())


def _ncch_smdh(f, off, fsize):
    h = _read(f, off, 0x200)
    if len(h) < 0x1A8 or h[0x100:0x104] != b"NCCH" or not h[0x188 + 7] & 4:
        return b""
    eo, es = struct.unpack_from("<II", h, 0x1A0)
    if not eo or not es:
        return b""
    base = off + eo * 0x200
    ex = _read(f, base, 0x200)
    for i in range(8):
        name, fo, fl = struct.unpack_from("<8sII", ex, i * 16)
        if name.rstrip(b"\0") == b"icon" and 0 < fl <= 0x10000:
            return _read(f, base + 0x200 + fo, fl)
    return b""


def _3dsx_smdh(f, fsize):
    """The SMDH a .3dsx carries (3dbrew 3DSX: header size u16 at 4 is 0x2C when the extended header follows the 0x20-byte one: SMDH offset and size u32 at 0x20/0x24), or b""."""
    h = _read(f, 0, 0x2C)
    if len(h) < 0x2C or h[:4] != b"3DSX" or struct.unpack_from("<H", h, 4)[0] < 0x2C:
        return b""
    off, n = struct.unpack_from("<II", h, 0x20)
    if off < 0x2C or n < 0x24C0 or n > 0x10000 or off + n > fsize:
        return b""
    return _read(f, off, n)


def _read(f, off, n):
    f.seek(off)
    return f.read(n)


def inspect(path, system):
    """-> {"title": str, "icon": png bytes | None, "homebrew": bool}. title falls back to the file name without its extension."""
    stem = os.path.splitext(os.path.basename(path))[0]
    title, icon, hb = "", None, False
    if system == "other":                                   # Other homebrew: an .rpx has its file name (the tile's icon is generated at install, games/other.py);
        t, ic = (None, None)                               # an .wuhb brings its own name and icon
        if path.lower().endswith(".wuhb"):
            from . import other
            t, ic = other.bundle_info(path)
        return {"title": t or stem, "icon": ic, "homebrew": True}
    if system not in ("3ds", "ds", "dsi"):                 # older consoles: the file name and our own per-console icon (games/consoles.py)
        from . import consoles
        return {"title": consoles.title_of(path), "icon": consoles.icon(system), "homebrew": False}
    try:
        with open(path, "rb") as f:
            fsize = os.fstat(f.fileno()).st_size
            if system == "3ds":
                ext = I.ext_of(path)
                off, tid = None, None
                hb = ext == "3dsx"
                if ext in I.CART_EXT:
                    h = _read(f, 0, 0x128)
                    if h[0x100:0x104] == b"NCSD":
                        off = struct.unpack_from("<I", h, 0x120)[0] * 0x200
                elif ext in I.NCCH_EXT:
                    off = 0
                elif ext == "cia":
                    try:
                        tid, cs = I._plan_cia(f, fsize)[:2]
                        off = cs[0]["off"]
                    except I.InstallError:
                        off = None
                if ext == "3dsx":
                    title, icon = smdh_info(_3dsx_smdh(f, fsize))
                if off is not None:
                    title, icon = smdh_info(_ncch_smdh(f, off, fsize))
                    hb = hb or _ncch_homebrew(_read(f, off, 0x200), tid)
                elif tid is not None:
                    hb = _ncch_homebrew(b"", tid)
            else:
                h = _read(f, 0, 0x200)
                bo = struct.unpack_from("<I", h, 0x68)[0] if len(h) >= 0x6C else 0
                if bo >= 0x200 and bo + 0x840 <= fsize:
                    title, icon = nds_banner_info(_read(f, bo, 0xA00))
                hb = len(h) >= 0x12 and _nds_homebrew(h)
                if not title and len(h) >= 12:
                    title = h[:12].split(b"\0")[0].decode("ascii", "ignore").strip()
    except (OSError, struct.error, ValueError):
        pass
    return {"title": title or stem, "icon": icon, "homebrew": hb}
