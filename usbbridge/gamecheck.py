"""Game checks for a put into the `games` root. The device is the authority; the site only shows the result.
The emulator (Azahar) runs decrypted content only, so an encrypted image is refused at copy time, with a reason.

A check is `Check.name(path_comps, size)` (before any data: extension, DS files) and `Check.header(ext, read, size)`
(from the leading bytes; re-run on the finished staging file). `read(off, n)` returns up to n bytes at off. `header` returns
None (fine), an int (needs that many leading bytes, call again) or raises Refusal.

Sources (public format docs):
  NCSD  https://www.3dbrew.org/wiki/NCSD    magic "NCSD" at 0x100; partition table at 0x120 = 8 x (offset, size) u32 LE
        in media units of 0x200; partition 0 is the executable NCCH.
  NCCH  https://www.3dbrew.org/wiki/NCCH    magic "NCCH" at 0x100; flags[0..7] at 0x188. flags[7] bit 0x01 FixedCryptoKey,
        0x04 NoCrypto. Encrypted unless NoCrypto is set (fixed-key crypto is encryption too).
  CIA   https://www.3dbrew.org/wiki/CIA     header: u32 header size (0x2020), u16 type, u16 version, u32 cert chain size,
        u32 ticket size, u32 TMD size, u32 meta size, u64 content size; then cert chain, ticket, TMD, content, meta, each
        section aligned to 0x40. Content 0 is the NCCH.
  TMD   https://www.3dbrew.org/wiki/Title_metadata  (big endian) u32 signature type (0x10003 RSA-4096: 0x200 sig + 0x3C pad,
        0x10004 RSA-2048: 0x100 + 0x3C, 0x10005 ECDSA: 0x3C + 0x40), then a 0xC4 header (u16 content count at +0x9E), 64
        content info records of 0x24 (0x900), then 0x30-byte content chunk records {u32 id, u16 index, u16 type, u64 size,
        hash}. Type bit 0x0001 = Encrypted.
  3DSX  https://www.3dbrew.org/wiki/3DSX_Format  magic "3DSX" at 0.
  Formats Azahar loads (src/core/loader/loader.cpp, GuessFromExtension / IdentifyFile: 3ds/cci -> NCSD, cxi/app -> NCCH,
        3dsx, elf/axf) plus .cia, which it installs.
  NDS   https://problemkaputt.de/gbatek.htm#dscartridgeheader   DS/DSi (.nds .dsi .srl) are accepted: they run in DS/DSi mode and get a tile on 3DS HOME
        (games/forwarder.py). Header at 0: unit code u8 at 0x12 (0 DS, 2 DSi enhanced, 3 DSi), ARM9 rom offset/size u32 at 0x20/0x2C and ARM7 at
        0x30/0x3C. Sanity only (no CRCs: patched dumps often have a stale one): the file holds the whole 0x200 header, the unit code is one of those,
        and both binaries start past the header and end inside the file.
No tool that dumps or decrypts is named here or in the messages; the user is told to use their own console."""
import json
import struct

from .wire import ERR, ProtocolError

MEDIA = 0x200
MSG = {
    "encrypted": "This game is encrypted. Decrypt it on your own console first.",
    "unknown_format": "This file type can't be played. Use a .3ds, .cci, .cxi, .cia or .3dsx file.",
    "mismatch": "This file doesn't match its name, or it is damaged. Copy it again.",
    "no_space": "Not enough free space on the device for this game.",
    "wrong_system": "DS mode isn't available yet.",   # no longer issued: DS/DSi files are accepted; kept so an older site still has the text
}
NCSD_EXT, NCCH_EXT = {"3ds", "cci"}, {"cxi", "app"}
DS_EXT = {"nds", "dsi", "srl"}
# Older consoles (games/consoles.py, docs/classic-consoles.md): accepted by name; the device's index decides what is playable (header fields, one game per zip).
CLASSIC_EXT = {"nes", "sfc", "smc", "gb", "gbc", "gba", "md", "gen", "bin", "pce", "sms", "gg", "sg", "a26", "a78", "lnx", "ngp", "ngc", "ngpc", "ws", "wsc", "col", "min", "int", "mx1", "z64", "v64", "n64", "cue", "iso", "img", "cso", "pbp", "gdi", "cdi", "zip"}
ALL_EXT = NCSD_EXT | NCCH_EXT | DS_EXT | CLASSIC_EXT | {"cia", "3dsx", "elf", "axf"}


class Refusal(ProtocolError):
    """ProtocolError GAME_REFUSED whose message is the JSON {"reason", "message"} the site shows."""
    def __init__(self, reason, message=None):
        self.reason = reason
        super().__init__(ERR["GAME_REFUSED"], json.dumps({"reason": reason, "message": message or MSG[reason]}, separators=(",", ":")))


def ext_of(name):
    return name.rsplit(".", 1)[1].lower() if "." in name else ""


def check_name(comps, size):
    e = ext_of(comps[-1])
    if e not in ALL_EXT:
        raise Refusal("unknown_format")


def _need(read, off, n):
    """Bytes off..off+n or None if the file has fewer so far."""
    b = read(off, n)
    return b if len(b) == n else None


def _ncch_at(read, size, off, final):
    """-> None if a decrypted NCCH at off, int (bytes needed) when it isn't readable yet; raises otherwise."""
    end = off + 0x190
    if end > size:
        raise Refusal("mismatch")
    b = _need(read, off, 0x190)
    if b is None:
        return end
    if b[0x100:0x104] != b"NCCH":
        raise Refusal("mismatch")
    if not b[0x188 + 7] & 0x04:  # NoCrypto clear: encrypted (a fixed key sets 0x01 and leaves 0x04 clear)
        raise Refusal("encrypted")
    return None


def _ncsd(read, size, final):
    end = 0x128
    if size < end:
        raise Refusal("mismatch")
    b = _need(read, 0, end)
    if b is None:
        return end
    if b[0x100:0x104] != b"NCSD":
        raise Refusal("mismatch")
    off, length = struct.unpack_from("<II", b, 0x120)
    if off == 0 or length == 0:
        raise Refusal("mismatch")
    return _ncch_at(read, size, off * MEDIA, final)


def _align(n, a=0x40):
    return (n + a - 1) // a * a


def _cia(read, size, final):
    if size < 0x2020:
        raise Refusal("mismatch")
    b = _need(read, 0, 0x20)
    if b is None:
        return 0x20
    hsize, ctype, ver, cert, tik, tmd, _meta, csize = struct.unpack_from("<IHHIIIIQ", b)
    if hsize != 0x2020 or ctype != 0 or ver != 0 or tmd < 0x140 or tmd > 0x100000 or cert > 0x100000 or tik > 0x100000:
        raise Refusal("mismatch")
    tmd_off = _align(hsize) + _align(cert) + _align(tik)
    content_off = tmd_off + _align(tmd)
    if content_off + 0x190 > size:
        raise Refusal("mismatch")
    sig = _need(read, tmd_off, 4)
    if sig is None:
        return tmd_off + 4
    sig_total = {0x00010003: 4 + 0x200 + 0x3C, 0x00010004: 4 + 0x100 + 0x3C, 0x00010005: 4 + 0x3C + 0x40}.get(struct.unpack(">I", sig)[0])
    if sig_total is None:
        raise Refusal("mismatch")
    hdr = tmd_off + sig_total
    cnt = _need(read, hdr + 0x9E, 2)
    if cnt is None:
        return hdr + 0xA0
    n = struct.unpack(">H", cnt)[0]
    chunks = hdr + 0xC4 + 0x900
    if n == 0 or chunks + 0x30 * n > tmd_off + tmd:
        raise Refusal("mismatch")
    recs = _need(read, chunks, 0x30 * n)
    if recs is None:
        return chunks + 0x30 * n
    for i in range(n):
        if struct.unpack_from(">H", recs, 0x30 * i + 6)[0] & 1:  # content type bit 0: Encrypted
            raise Refusal("encrypted")
    return _ncch_at(read, size, content_off, final)


def _magic(magic):
    def f(read, size, final):
        if size < len(magic):
            raise Refusal("mismatch")
        b = _need(read, 0, len(magic))
        if b is None:
            return len(magic)
        if b != magic:
            raise Refusal("mismatch")
        return None
    return f


def _nds(read, size, final):
    if size < 0x200:
        raise Refusal("mismatch")
    b = _need(read, 0, 0x200)
    if b is None:
        return 0x200
    if b[0x12] not in (0, 2, 3):
        raise Refusal("mismatch")
    for off_at, len_at in ((0x20, 0x2C), (0x30, 0x3C)):
        off, n = struct.unpack_from("<I", b, off_at)[0], struct.unpack_from("<I", b, len_at)[0]
        if off < 0x200 or off + n > size:
            raise Refusal("mismatch")
    return None


def _ncch(read, size, final):
    return _ncch_at(read, size, 0, final)


def check_header(ext, read, size):
    ext = ext.lower()
    if ext in NCSD_EXT:
        return _ncsd(read, size, False)
    if ext in NCCH_EXT:
        return _ncch(read, size, False)
    if ext == "cia":
        return _cia(read, size, False)
    if ext in DS_EXT:
        return _nds(read, size, False)
    if ext == "3dsx":
        return _magic(b"3DSX")(read, size, False)
    if ext == "nes":
        return _magic(b"NES\x1a")(read, size, False)
    if ext in CLASSIC_EXT:
        return None
    if ext in ("elf", "axf"):
        return _magic(b"\x7fELF")(read, size, False)
    raise Refusal("unknown_format")


class GameCheck:
    name = staticmethod(check_name)
    header = staticmethod(check_header)
    no_space = staticmethod(lambda: Refusal("no_space"))


GAME_CHECKS = {"games": GameCheck}
