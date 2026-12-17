"""3DS HOME tiles for the games 3DS HOME cannot install itself: one tiny forwarder title per DS/DSi game (and per `.3dsx`). Opening the tile
starts forwarder/ (a few lines of C) which asks sysbridge `mode.switch {mode, game, origin: "3ds"}` and exits. Design: docs/forwarders.md.

Build approach (no compiler on the device): forwarder/build.sh makes ONE template NCCH (`forwarder.tpl`, decrypted, uncompressed `.code`, shipped in the
image at /usr/share/eternalos/forwarder/). Per game, `build()` patches a copy: the title id (NCCH header, ExHeader jump id and ACI program id), the game id
and mode in the marker the app carries, the SMDH (the game's own title and icon, publisher "EternalOS") in the ExeFS `icon` file, then the ExeFS
file hashes, the ExeFS header hash and the ExHeader hash, so every hash in the file is true again. `games/install.py` installs the result like any
decrypted cart (our own writer of Azahar's layout: synthetic TMD and ticket, verified from disk).

Title ids: 00040000 00D5C000..00D5FFFF (settings-app/titles.conf forwarder_*), derived from the game id and probed past anything taken, so a game keeps
its id across rebuilds. Ownership: state/forwarders.json records every forwarder we installed; only a record of ours, whose id is in the range and
whose content still matches it, is ever uninstalled (destructive: tests/unit/test_games_forwarder.py came first). Saves are not touched (a forwarder has none)."""
import hashlib
import json
import os
import re
import struct
import tempfile
import zlib

from . import art as A
from . import index as X
from . import consoles, install as I

# The slot hash keeps the domain tag it was published under: installed forwarders are keyed by their slot (docs/forwarders.md). Two pieces so
# tools/rename-ids.py leaves it alone (tests/unit/test_wire_constants.py).
FORWARDER_SLOT_TAG = b"du" + b"etos-forwarder-v1"

HI = "00040000"
LOW_FIRST, LOW_LAST = 0x00D5C000, 0x00D5FFFF
MAGIC = b"DSFWD001"
MODES = ("ds", "dsi", "3ds", "retro")
MARK_LEN = len(MAGIC) + 16 + 8
HOME_SLOTS, SYSTEM_SLOTS = 360, 20            # HOME's icon limit and what its own apps use (a reserve, not a measurement)
SCHEMA = 1
MU = 0x200
GID_RE = re.compile(r"^[0-9a-f]{16}$")
TID_RE = re.compile(r"^00040000[0-9A-F]{8}$")
FOLDER_DS, FOLDER_HOMEBREW = "DS", "Homebrew"
PUBLISHER = "EternalOS"
BANNER_W, BANNER_H = 256, 128                 # the 3DS banner texture; the art slot's banner.png
DEFAULT_TEMPLATE = "/usr/share/eternalos/forwarder/forwarder.tpl"


class ForwarderError(Exception):
    pass


# ---- title ids ----

def in_range(tid):
    if not isinstance(tid, str) or not TID_RE.match(tid):
        return False
    return LOW_FIRST <= int(tid[8:], 16) <= LOW_LAST


def title_id(gid, taken=()):
    """The forwarder's title id for a game id: a stable hash slot in our range, linearly probed past `taken` (uppercase title ids)."""
    taken = {t.upper() for t in taken}
    n = LOW_LAST - LOW_FIRST + 1
    base = int.from_bytes(hashlib.sha256(FORWARDER_SLOT_TAG + str(gid).encode()).digest()[:4], "big") % n
    for i in range(n):
        t = "%s%08X" % (HI, LOW_FIRST + (base + i) % n)
        if t not in taken:
            return t
    raise ForwarderError("no free forwarder title id")


# ---- icons ----

def png_rgba(data):
    """-> (w, h, RGBA bytes) for non-interlaced 8-bit RGB or RGBA PNGs (any row filter, so a browser's export decodes); None for anything else."""
    try:
        if data[:8] != b"\x89PNG\r\n\x1a\n":
            return None
        off, idat, hdr = 8, b"", None
        while off + 8 <= len(data):
            n, t = struct.unpack_from(">I4s", data, off)
            body = data[off + 8:off + 8 + n]
            if t == b"IHDR":
                hdr = struct.unpack(">IIBBBBB", body)
            elif t == b"IDAT":
                idat += body
            off += 12 + n
        if not hdr or hdr[2] != 8 or hdr[3] not in (2, 6) or hdr[4:] != (0, 0, 0) or not 0 < hdr[0] <= 4096 or not 0 < hdr[1] <= 4096:
            return None
        w, h, bpp = hdr[0], hdr[1], 4 if hdr[3] == 6 else 3
        stride = w * bpp
        raw = zlib.decompress(idat)
        if len(raw) != h * (stride + 1):
            return None
        out, prev = bytearray(), bytearray(stride)
        for y in range(h):
            f, row = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
            if f > 4:
                return None
            for i in range(stride):                     # PNG filters: 1 Sub, 2 Up, 3 Average, 4 Paeth (a = left, b = up, c = up-left)
                a = row[i - bpp] if i >= bpp else 0
                b = prev[i]
                if f == 1:
                    row[i] = (row[i] + a) & 255
                elif f == 2:
                    row[i] = (row[i] + b) & 255
                elif f == 3:
                    row[i] = (row[i] + (a + b) // 2) & 255
                elif f == 4:
                    c = prev[i - bpp] if i >= bpp else 0
                    pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                    row[i] = (row[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
            prev = row
            if bpp == 3:
                for x in range(w):
                    out += row[x * 3:x * 3 + 3] + b"\xff"
            else:
                out += row
        return w, h, bytes(out)
    except (struct.error, zlib.error, IndexError):
        return None


def _rgb565(r, g, b):
    return ((r * 31 + 127) // 255) << 11 | ((g * 63 + 127) // 255) << 5 | ((b * 31 + 127) // 255)


def _tile(pixels, w, h):
    """RGB565 values row-major -> the 3DS's 8x8 Morton-ordered tiles (bytes)."""
    out = bytearray()
    for ty in range(h // 8):
        for tx in range(w // 8):
            for i in range(64):
                x = y = 0
                for b in range(3):
                    x |= ((i >> (2 * b)) & 1) << b
                    y |= ((i >> (2 * b + 1)) & 1) << b
                out += struct.pack("<H", pixels[(ty * 8 + y) * w + tx * 8 + x])
    return bytes(out)


def _icon_pixels(png):
    """Our own PNG (<= 48x48) centred on a white 48x48 -> [(r, g, b)] row-major; transparent pixels show white (HOME's tile is light). None: not usable."""
    p = png_rgba(png) if png else None
    if not p or p[0] > 48 or p[1] > 48:
        return None
    w, h, px = p
    ox, oy = (48 - w) // 2, (48 - h) // 2
    out = [(255, 255, 255)] * 2304
    for y in range(h):
        for x in range(w):
            r, g, b, a = px[(y * w + x) * 4:(y * w + x) * 4 + 4]
            out[(oy + y) * 48 + ox + x] = tuple((c * a + 255 * (255 - a)) // 255 for c in (r, g, b))
    return out


def _clip(text, units):
    out, n = "", 0
    for ch in text:
        k = 2 if ord(ch) > 0xFFFF else 1
        if n + k > units:
            break
        out, n = out + ch, n + k
    return out


def smdh_patch(base, title, icon_png):
    """The SMDH `base` with `title` (one line) as every language's short and long title, publisher "EternalOS", and the game's icon (large 48x48, small 24x24
    box-filtered). No usable icon keeps the base icon. Same length as base."""
    if len(base) != 0x36C0 or base[:4] != b"SMDH":
        raise ForwarderError("template icon is not an SMDH")
    d = bytearray(base)
    t = " ".join(str(title).split()) or "Game"
    shorts, longs, pub = _clip(t, 63), _clip(t, 127), _clip(PUBLISHER, 63)
    for lang in range(16):
        b = 8 + lang * 0x200
        d[b:b + 0x200] = (shorts.encode("utf-16-le").ljust(0x80, b"\0") + longs.encode("utf-16-le").ljust(0x100, b"\0") + pub.encode("utf-16-le").ljust(0x80, b"\0"))
    px = _icon_pixels(icon_png)
    if px:
        big = [_rgb565(*c) for c in px]
        small = []
        for y in range(24):
            for x in range(24):
                q = [px[(2 * y + dy) * 48 + 2 * x + dx] for dy in (0, 1) for dx in (0, 1)]
                small.append(_rgb565(*[sum(c[i] for c in q) // 4 for i in range(3)]))
        d[0x2040:0x24C0] = _tile(small, 24, 24)
        d[0x24C0:0x36C0] = _tile(big, 48, 48)
    return bytes(d)


# ---- the patched template ----

def build(template, tid, gid, mode, title, icon_png):
    """A copy of the template NCCH for one game; raises ForwarderError when an argument or the template is not what this can patch."""
    if not in_range(tid) or not isinstance(gid, str) or not GID_RE.match(gid) or mode not in MODES:
        raise ForwarderError("bad forwarder arguments")
    if not isinstance(template, (bytes, bytearray)) or len(template) < 0x200 + 0x400 + MU or template[0x100:0x104] != b"NCCH":
        raise ForwarderError("template is not an NCCH")
    t = bytearray(template)
    if not t[0x188 + 7] & 0x04:
        raise ForwarderError("template is encrypted")
    if struct.unpack_from("<I", t, 0x180)[0] != 0x400 or len(t) < 0x200 + 0x800:
        raise ForwarderError("template has no ExHeader")
    eo, es, hs = struct.unpack_from("<III", t, 0x1A0)
    ex0, ex1 = eo * MU, (eo + es) * MU
    if not eo or not es or ex1 > len(t) or hs < 1 or hs > es:
        raise ForwarderError("template has no ExeFS")
    files = {}
    for i in range(10):
        n, o, s = struct.unpack_from("<8sII", t, ex0 + i * 16)
        if s:
            if ex0 + MU + o + s > ex1:
                raise ForwarderError("ExeFS file outside the ExeFS")
            files[n.rstrip(b"\0").decode("latin-1")] = (i, ex0 + MU + o, s)
    if ".code" not in files or "icon" not in files:
        raise ForwarderError("template ExeFS lacks .code or icon")
    tid_le = int(tid, 16).to_bytes(8, "little")
    t[0x108:0x110] = tid_le
    t[0x118:0x120] = tid_le
    t[0x200 + 0x1C8:0x200 + 0x1D0] = tid_le
    t[0x200 + 0x200:0x200 + 0x208] = tid_le
    t[0x160:0x180] = hashlib.sha256(bytes(t[0x200:0x200 + 0x400])).digest()
    _, c0, cn = files[".code"]
    slot = MAGIC + b"?" * 24
    code = bytes(t[c0:c0 + cn])
    if code.count(slot) != 1:
        raise ForwarderError("template .code has no single game-id marker")
    at = c0 + code.index(slot)
    t[at + 8:at + MARK_LEN] = gid.encode() + mode.encode().ljust(8, b"\0")
    i_, o0, on = files["icon"]
    if on != 0x36C0:
        raise ForwarderError("template icon is not an SMDH")
    t[o0:o0 + on] = smdh_patch(bytes(t[o0:o0 + on]), title, icon_png)
    for n, (i, o, s) in files.items():
        t[ex0 + 0xC0 + 0x20 * (9 - i):ex0 + 0xC0 + 0x20 * (10 - i)] = hashlib.sha256(bytes(t[o:o + s])).digest()
    t[0x1C0:0x1E0] = hashlib.sha256(bytes(t[ex0:ex0 + hs * MU])).digest()
    return bytes(t)


# ---- which games get a tile ----

def wanted(games):
    """{game id: {mode, folder, title, icon}} for the index entries that need a forwarder: DS and DSi files, and `.3dsx` homebrew."""
    out = {}
    for gid, e in games.items():
        if not e.get("path"):
            continue
        if e.get("system") in ("ds", "dsi"):
            out[gid] = {"mode": e["system"], "folder": FOLDER_DS}
        elif e.get("system") == "3ds" and I.ext_of(e["path"]) == "3dsx":
            out[gid] = {"mode": "3ds", "folder": FOLDER_HOMEBREW}
        elif e.get("system") in consoles.SHOWN:
            out[gid] = {"mode": "retro", "folder": consoles.folder(e["system"])}
        else:
            continue
        out[gid].update(title=e.get("title") or gid, icon=e.get("icon"))
    return out


def homebrew_titles(games):
    """{title id: "Homebrew"} for installed 3DS homebrew: they live in the Homebrew folder next to the `.3dsx` forwarders."""
    out = {}
    for e in games.values():
        inst = e.get("install") or {}
        if e.get("system") == "3ds" and e.get("homebrew") and inst.get("state") == "installed" and isinstance(inst.get("title_id"), str):
            out[inst["title_id"]] = FOLDER_HOMEBREW
    return out


# ---- sync ----

def _record_ok(rec):
    if not isinstance(rec, dict) or not in_range(rec.get("title_id")) or not isinstance(rec.get("install"), dict):
        return False
    return rec["install"].get("title_id") == rec["title_id"] and I._rec_ok(rec["install"])


class Forwarders:
    def __init__(self, storage, az, template=DEFAULT_TEMPLATE, log=print, capacity=None, art_dir=None):
        self.storage, self.az, self.template, self.log = storage, az, template, log
        self.art_dir = art_dir or os.path.join(storage, "art")
        self.path = os.path.join(storage, "state", "forwarders.json")
        self.capacity = capacity or self._capacity

    def load(self):
        """{game id: record}; a corrupt, foreign or wrong-schema file reads as empty (and so removes nothing)."""
        try:
            with open(self.path) as f:
                d = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict) or d.get("schema") != SCHEMA or not isinstance(d.get("forwarders"), dict):
            return {}
        return {k: v for k, v in d["forwarders"].items() if isinstance(k, str) and isinstance(v, dict)}

    def _save(self, recs, over):
        X.write_atomic(self.path, json.dumps({"schema": SCHEMA, "forwarders": recs, "over_limit": sorted(over)}, indent=1, sort_keys=True).encode())

    def tiles(self):
        """{title id: {folder, game}} for the folder pass (tools/home_layout.py): every forwarder we own."""
        return {r["title_id"]: {"folder": r.get("folder"), "game": g} for g, r in self.load().items() if _record_ok(r)}

    def _capacity(self):
        """How many forwarder tiles HOME can show: its 360 icons minus its own apps and every other application title on the card."""
        mine = {r.get("title_id") for r in self.load().values()}
        try:
            d = os.path.join(self.az.sd, "title", HI)
            others = sum(1 for n in os.listdir(d) if (HI + n.upper()) not in mine)
        except OSError:
            others = 0
        return max(0, HOME_SLOTS - SYSTEM_SLOTS - others)

    def _taken(self, recs):
        t = {r.get("title_id") for r in recs.values() if isinstance(r.get("title_id"), str)}
        try:
            t |= {HI + n.upper() for n in os.listdir(os.path.join(self.az.sd, "title", HI))}
        except OSError:
            pass
        return t

    def _sig(self, spec, icon, tmpl):
        h = hashlib.sha256()
        for part in (spec["mode"], spec["folder"], spec["title"], icon or b"", tmpl):
            h.update(hashlib.sha256(part if isinstance(part, bytes) else part.encode()).digest())
        return h.hexdigest()

    def _art(self, spec, gid, slot):
        """Bytes of the art root's file for `slot` ("icon" or "banner", games/art.py) when this tile may use it: an older-console tile (no art of its own, ours is
        drawn) or any tile whose game has no icon of its own. A DS or 3DS game that carries its own art keeps it. None otherwise."""
        if spec.get("mode") != "retro" and spec.get("icon"):
            return None
        return A.read(self.art_dir, gid, slot)

    def _banner(self, spec, gid):
        """(w, h, rgba) of the art banner when it is a usable 256x128 PNG, else None. Read and checked now; the 3DS banner itself (a CGFX
        texture in the ExeFS `banner`) is not patched yet, so the template's banner shows (docs/classic-consoles.md, Art slot)."""
        data = self._art(spec, gid, "banner")
        p = png_rgba(data) if data else None
        return p if p and p[0] == BANNER_W and p[1] == BANNER_H else None

    def _icon(self, spec, gid=None):
        art = self._art(spec, gid, "icon")
        if art:
            p = png_rgba(art)
            if p and p[0] <= 48 and p[1] <= 48:
                return art
        try:
            with open(os.path.join(self.storage, "state", spec["icon"]), "rb") as f:
                return f.read()
        except (OSError, TypeError):
            return None

    def _remove(self, gid, rec, recs):
        """Uninstall one forwarder; True when gone. Fails safe: anything but a record of ours, in range, still matching its install, is left alone."""
        if not _record_ok(rec):
            self.log("forwarder record for %s is not one of ours: left alone" % gid)
            return False
        owned = {rec["title_id"]: rec["install"]}
        if not I.uninstall(self.az, rec["install"], owned):
            self.log("forwarder %s changed on disk: not removed" % rec["title_id"])
            return False
        return True

    def sync(self, games, roots_ok):
        """Bring the forwarders in line with the index's `games`. roots_ok: the card's games folders exist (False = the scan saw an absent card: remove nothing).
        -> {added, updated, removed, over_limit: [game ids], errors: {game id: reason}}"""
        recs = self.load()
        want = wanted(games)
        rep = {"added": [], "updated": [], "removed": [], "over_limit": [], "errors": {}}
        if roots_ok:
            for gid in sorted(set(recs) - set(want)):
                if self._remove(gid, recs[gid], recs):
                    del recs[gid]
                    rep["removed"].append(gid)
        try:
            with open(self.template, "rb") as f:
                tmpl = f.read()
        except OSError:
            tmpl = None
        if tmpl is not None and want:
            room = self.capacity() - len(recs)
            order = sorted(want, key=lambda g: (games[g].get("added") or 0, g))
            for gid in order:
                spec, rec = want[gid], recs.get(gid)
                if rec is not None and not _record_ok(rec):
                    rep["errors"][gid] = "bad_record"
                    continue
                if rec is None:
                    if room <= 0:
                        rep["over_limit"].append(gid)
                        continue
                    room -= 1
                icon = self._icon(spec, gid)
                sig = self._sig(spec, icon, tmpl)
                if rec is not None and rec.get("sig") == sig and I.verify(self.az, rec["install"]):
                    continue
                try:
                    tid = rec["title_id"] if rec else title_id(gid, self._taken(recs))
                    install = self._install(tid, gid, spec, tmpl, icon, {rec["title_id"]: rec["install"]} if rec else {})
                except (ForwarderError, I.InstallError) as e:
                    rep["errors"][gid] = getattr(e, "reason", None) or str(e)
                    self.log("forwarder for %s not made: %s" % (gid, rep["errors"][gid]))
                    if rec is None:
                        room += 1
                    continue
                recs[gid] = {"title_id": tid, "mode": spec["mode"], "folder": spec["folder"], "title": spec["title"], "sig": sig, "install": install}
                rep["updated" if rec else "added"].append(gid)
        self._save(recs, rep["over_limit"])
        return rep

    def _install(self, tid, gid, spec, tmpl, icon, owned):
        out = build(tmpl, tid, gid, spec["mode"], spec["title"], icon)
        os.makedirs(self.az.user, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".eternalos-fwd-", dir=self.az.user) as tmp:
            p = os.path.join(tmp, tid + ".cxi")
            with open(p, "wb") as f:
                f.write(out)
            return I.install(self.az, p, owned)
