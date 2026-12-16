"""The games index as sysbridge shows it to a home that is not Azahar: `games.list`, `games.icon` and the game half of `mode.switch` (docs/games.md, docs/sysbridge-api.md).

Reads `<storage>/state/games.json` (games/index.py) on every call, so a Connect copy shows up at once. Nothing here writes except `played`.
The DS Games cart (gamescart/) is the client: it asks for the games its system can run, a page at a time, and one icon per row on screen."""
import json
import os
import re
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from games import consoles as C, index as X  # noqa: E402
from games.library import Library  # noqa: E402

RUNS = {"ds": ("ds",), "dsi": ("ds", "dsi"), "3ds": ("3ds",), "retro": tuple(C.SYSTEMS)}  # which index systems a mode can run (modes/modes.json "games": .nds/.srl, .dsi; 3ds: only a .3dsx, below)
SYSTEMS = ("3ds", "ds", "dsi")
MAX_PAGE = 40
REPLY_BUDGET = 6500                                    # bytes of games[] per reply; the DS mailbox reply holds 8192 (melonds/eternalos/mailbox_guest.h)
TITLE_MAX = 48
ICON_PX = 32                                           # the DS banner icon size; 3DS icons are scaled down to it
_ID = re.compile(r"^[0-9a-f]{16}$")


def sort_key(e):
    """Games first, homebrew after; inside each, played most recently first, then by title. Never-played games sort by title."""
    return (1 if e.get("homebrew") else 0, 0 if e.get("played") else 1, -(e.get("played") or 0), (e.get("title") or "").casefold(), e["id"])


def parse_systems(v):
    """["ds","dsi"] or "ds,dsi" -> tuple of valid systems; ValueError on an unknown one or an empty list."""
    if isinstance(v, str):
        v = [s for s in v.replace(" ", "").split(",") if s]
    if not isinstance(v, list) or not v or any(s not in SYSTEMS for s in v):
        raise ValueError("bad_value")
    return tuple(dict.fromkeys(v))


def _png_rgba(data):
    """Our own PNG writer's output (8-bit RGBA or RGB, no interlace) -> (w, h, rgba bytes); None for anything else."""
    try:
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        p, idat, hdr = 8, b"", None
        while p + 8 <= len(data):
            n, t = struct.unpack(">I4s", data[p:p + 8])
            body = data[p + 8:p + 8 + n]
            if t == b"IHDR":
                hdr = struct.unpack(">IIBBBBB", body)
            elif t == b"IDAT":
                idat += body
            p += 12 + n
        if not hdr or hdr[2] != 8 or hdr[3] not in (2, 6) or hdr[6] != 0:
            return None
        w, h, ch = hdr[0], hdr[1], 4 if hdr[3] == 6 else 3
        if not (0 < w <= 256 and 0 < h <= 256):
            return None
        raw = zlib.decompress(idat)
        stride, out, prev = w * ch, bytearray(), bytearray(w * ch)
        for y in range(h):
            f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b = prev[i]
                c = prev[i - ch] if i >= ch else 0
                if f == 1:
                    line[i] = (line[i] + a) & 255
                elif f == 2:
                    line[i] = (line[i] + b) & 255
                elif f == 3:
                    line[i] = (line[i] + (a + b) // 2) & 255
                elif f == 4:
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            out += line
            prev = line
        if ch == 3:
            out = bytearray(b"".join(bytes(out[i:i + 3]) + b"\xff" for i in range(0, len(out), 3)))
        return w, h, bytes(out)
    except (struct.error, zlib.error, IndexError):
        return None


def icon_hex(png):
    """PNG bytes -> the DS cart's icon wire form, or None: 16 palette words (RGB555, 4 hex digits each; colour 0 is transparent) then 32*32
    pixels, one hex digit (the palette index) each, row by row: 64 + 1024 characters. Scaled to 32x32 (box average down, nearest up) and
    cut to 15 colours (the most used; the rest map to the nearest)."""
    img = _png_rgba(png) if png else None
    if not img:
        return None
    w, h, px = img
    cells = []
    for y in range(ICON_PX):
        y0, y1 = y * h // ICON_PX, max(y * h // ICON_PX + 1, (y + 1) * h // ICON_PX)
        for x in range(ICON_PX):
            x0, x1 = x * w // ICON_PX, max(x * w // ICON_PX + 1, (x + 1) * w // ICON_PX)
            n = r = g = b = a = 0
            for yy in range(y0, y1):
                for xx in range(x0, x1):
                    o = (yy * w + xx) * 4
                    n += 1
                    a += px[o + 3]
                    r, g, b = r + px[o] * px[o + 3], g + px[o + 1] * px[o + 3], b + px[o + 2] * px[o + 3]
            if a * 2 < 255 * n:
                cells.append(None)
            else:
                cells.append((r // a >> 3, g // a >> 3, b // a >> 3))
    count = {}
    for c in cells:
        if c is not None:
            count[c] = count.get(c, 0) + 1
    pal = sorted(count, key=lambda c: (-count[c], c))[:15]
    near = {c: (pal.index(c) if c in pal else min(range(len(pal)), key=lambda i: sum((c[k] - pal[i][k]) ** 2 for k in range(3)))) + 1 for c in count}
    words = ["0000"] + ["%04x" % (c[0] | c[1] << 5 | c[2] << 10) for c in pal] + ["0000"] * (15 - len(pal))
    return "".join(words) + "".join("0" if c is None else "%x" % near[c] for c in cells)


class GamesView:
    def __init__(self, storage, azahar="/home/kiosk/.local/share/azahar-emu", now=None):
        self.storage = storage
        self.lib = Library(storage, azahar, **({} if now is None else {"now": now}))

    def _all(self, systems):
        return sorted((e for e in self.lib.games().values() if e.get("system") in systems), key=sort_key)

    def list(self, systems, offset=0, limit=8, icons=False):
        """{total, offset, count, games: [{id, title, homebrew, played, system}]}; `count` is what this reply holds (it stops short when the
        reply would not fit the mailbox), the next page starts at offset + count. `icons: true` adds `icon` (icon_hex) to each."""
        systems = parse_systems(systems)
        if not isinstance(offset, int) or not isinstance(limit, int) or isinstance(offset, bool) or isinstance(limit, bool) or offset < 0 or limit < 1:
            raise ValueError("bad_value")
        rows, size = [], 0
        for e in self._all(systems)[offset:offset + min(limit, MAX_PAGE)]:
            r = {"id": e["id"], "title": (e.get("title") or "").replace("\n", " ")[:TITLE_MAX], "homebrew": bool(e.get("homebrew")),
                 "played": int(e.get("played") or 0), "system": e["system"]}
            if icons:
                r["icon"] = self.icon(e["id"], _entry=e)
            size += len(json.dumps(r)) + 2
            if rows and size > REPLY_BUDGET:
                break
            rows.append(r)
        return {"total": len(self._all(systems)), "offset": offset, "count": len(rows), "games": rows}

    def icon(self, gid, _entry=None):
        """The icon in the cart's wire form ("" when the game has none or it cannot be read); ValueError("bad_value") for an id that is not a game."""
        e = _entry or (self.lib.games().get(gid) if isinstance(gid, str) and _ID.match(gid) else None)
        if not e:
            raise ValueError("bad_value")
        rel = e.get("icon")
        if not rel or os.path.isabs(rel) or ".." in rel.split("/"):
            return ""
        try:
            with open(os.path.join(self.storage, "state", rel), "rb") as f:
                return icon_hex(f.read(1 << 20)) or ""
        except OSError:
            return ""

    def launch_path(self, gid, mode):
        """The file `mode` should boot for game `gid`: ValueError("bad_value") for an unknown id, a game this mode cannot run or a missing file."""
        e = self.lib.games().get(gid) if isinstance(gid, str) and _ID.match(gid) else None
        if not e or e.get("system") not in RUNS.get(mode, ()) or not e.get("path"):
            raise ValueError("bad_value")
        if mode == "3ds" and not e["path"].lower().endswith(".3dsx"):   # an installed 3DS game has its own HOME tile: only homebrew files boot this way (docs/forwarders.md)
            raise ValueError("bad_value")
        root = os.path.realpath(os.path.join(self.storage, "games"))
        p = os.path.realpath(os.path.join(root, e["path"]))
        if not p.startswith(root + os.sep) or not os.path.isfile(p):
            raise ValueError("bad_value")
        return p

    def bios_ok(self, gid):
        """True when the game's console needs no BIOS or its BIOS file is on the card (checked now, by size and hash)."""
        e = self.lib.games().get(gid)
        return bool(e) and C.bios_present(self.storage, e.get("system"))

    def classic_summary(self):
        """classic.status: {found, bios, consoles: [{system, name, games, needs_bios, bios_present}]} (docs/classic-consoles.md). No digest, name or path leaves here."""
        counts = {s: 0 for s in C.SYSTEMS}
        for e in self.lib.games().values():
            if e.get("system") in counts and e.get("path"):
                counts[e["system"]] += 1
        rows = [{"system": s, "name": C.SYSTEMS[s]["name"], "games": n, "needs_bios": C.needs_bios(s),
                 "bios_present": C.bios_present(self.storage, s)} for s, n in counts.items()]
        found = ", ".join("%s %d" % (r["name"], r["games"]) for r in rows if r["games"])
        miss = [r["name"] for r in rows if r["games"] and not r["bios_present"]]
        return {"found": found or "No games yet", "bios": ", ".join(miss) or "None", "consoles": rows}

    def classic_bios(self):
        """classic.bios: for each console that takes a BIOS file (`optional` when its core runs without: only the required ones can be `missing`): its game count, the file names it takes, which are present (size + hash checked on the
        card, never reported), `dir` (under the card's eternalos folder) and `present`; `missing` = consoles with games waiting and no BIOS."""
        counts = {s: 0 for s in C.SYSTEMS}
        for e in self.lib.games().values():
            if e.get("system") in counts and e.get("path"):
                counts[e["system"]] += 1
        out = []
        for s in C.SYSTEMS:
            if s not in C.BIOS:
                continue
            out.append({"system": s, "optional": bool(C.BIOS[s].get("optional")), "name": C.SYSTEMS[s]["name"], "games": counts[s], "dir": "system/bios/" + C.BIOS[s]["dir"],
                        "files": C.bios_names(s), "found": C.bios_found(self.storage, s), "all_needed": "all" in C.BIOS[s], "present": C.bios_present(self.storage, s)})
        return {"consoles": out, "missing": [r["system"] for r in out if r["games"] and not r["present"] and not r["optional"]]}

    def mark_played(self, gid):
        try:
            self.lib.mark_played(gid)
        except OSError:
            pass
