"""The art root: <art dir>/<game id>/{icon.png,banner.png}, filled by Connect (a scraped icon or banner for a game that has none of its own).

Rules (one place; the forwarder build, the index, the ART verb and the write check in usbbridge/artcheck.py all read them): the file names are the two
slots below, the game id is the 16 hex digits of games/index.py, a file is a regular non-symlink PNG up to 1 MiB, 8-bit RGB or RGBA, not interlaced, icon
1..48 px each way (the 24x24 small icon is made from it), banner exactly 256x128. A game's own icon (3DS and DS games carry theirs) always wins; art
only fills what is missing (docs/classic-consoles.md, Art slot). Older-console games have no art of their own (the icon is our drawn one), so art replaces it."""
import os
import re
import struct

GID_RE = re.compile(r"^[0-9a-f]{16}$")
SLOTS = {"icon": {"file": "icon.png", "max_w": 48, "max_h": 48}, "banner": {"file": "banner.png", "w": 256, "h": 128}}
FILES = {s["file"]: n for n, s in SLOTS.items()}
MAX_BYTES = 1 << 20
IHDR_END = 33           # signature 8 + IHDR chunk (length, type, 13 data bytes, crc) 25


def header_ok(slot, b):
    """True when `b` (the leading IHDR_END bytes at least) is a PNG header that fits the slot."""
    s = SLOTS.get(slot)
    if not s or len(b) < IHDR_END or b[:8] != b"\x89PNG\r\n\x1a\n" or b[12:16] != b"IHDR":
        return False
    w, h, depth, ct, comp, filt, inter = struct.unpack(">IIBBBBB", b[16:29])
    if depth != 8 or ct not in (2, 6) or comp or filt or inter:
        return False
    return (w == s["w"] and h == s["h"]) if "w" in s else (0 < w <= s["max_w"] and 0 < h <= s["max_h"])


def valid(slot, data):
    return isinstance(data, (bytes, bytearray)) and len(data) <= MAX_BYTES and header_ok(slot, bytes(data[:IHDR_END]))


def read(art_dir, gid, slot):
    """Bytes of the slot's file for game `gid`, or None: missing, not a plain file, too big, or not a PNG that fits the slot."""
    if not art_dir or slot not in SLOTS or not isinstance(gid, str) or not GID_RE.match(gid):
        return None
    p = os.path.join(art_dir, gid, SLOTS[slot]["file"])
    try:
        if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > MAX_BYTES:
            return None
        with open(p, "rb") as f:
            data = f.read()
    except OSError:
        return None
    return data if valid(slot, data) else None


def present(art_dir, gid):
    """The slots (in SLOTS order) that have a usable file for `gid`."""
    return [s for s in SLOTS if read(art_dir, gid, s) is not None]
