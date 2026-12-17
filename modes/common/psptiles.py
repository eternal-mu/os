"""The PSP games of the Games index as tiles in the XMB's Game column (docs/spikes/psp-home.md, "Game tiles").

The XMB lists PSP/GAME/<dir>/EBOOT.PBP of the memory stick folder PPSSPP is given (psphome.run_paths). For each PSP title in the index this writes one
directory: a stub EBOOT.PBP (PARAM.SFO with the keys the XMB insists on, the index icon as ICON0.PNG) and a marker file naming the game. The stub holds no
code: the patched PPSSPP (ppsspp/patches) sees the marker when the XMB launches the tile and boots the game named in it instead. Nothing here copies a game.

This writes and deletes inside the user's memory stick folder, so: only a directory with our marker AND our name pattern is ever changed or removed, and
only the two files we write are removed from it (a directory that holds anything else stays); the user's own homebrew and PSP/SAVEDATA are never read
or touched; an empty, missing or malformed index changes nothing (a bad scan must not empty the XMB); a game path that leaves the games folder is skipped.
The XMB reads the folder when it starts and again each time a game exits, so a change to the index shows after the next home start or game exit."""
import json, os, re, struct

MARKER = ".eternalos-tile.json"
PREFIX = "EOS"                                   # directory name: EOS + the game id (16 hex digits)
DIR_RE = re.compile(r"^EOS[0-9a-f]{16}$")
ID_RE = re.compile(r"^[0-9a-f]{16}$")
EBOOT = "EBOOT.PBP"
MAX_ICON = 512 * 1024
MAX_TITLE = 100                                  # bytes of UTF-8; PARAM.SFO's TITLE holds 128
PNG = b"\x89PNG\r\n\x1a\n"
STUB = b"EternalOS tile: the patched PPSSPP boots the game named in " + MARKER.encode() + b"\n"


def sfo(items):
    """A PARAM.SFO: items = {key: str | int}, keys sorted as the format wants."""
    keys, data, ents = b"", b"", b""
    items = sorted(items.items())
    for k, v in items:
        ko = len(keys); keys += k.encode() + b"\0"
        if isinstance(v, int):
            b, fmt, ln, mx = struct.pack("<I", v), 0x0404, 4, 4
        else:
            b = v.encode("utf-8") + b"\0"; fmt, ln = 0x0204, len(b); mx = (ln + 3) & ~3
            b = b.ljust(mx, b"\0")
        ents += struct.pack("<HHIII", ko, fmt, ln, mx, len(data)); data += b
    ks = 20 + len(items) * 16
    ds = (ks + len(keys) + 3) & ~3
    return struct.pack("<4sIIII", b"\0PSF", 0x101, ks, ds, len(items)) + ents + keys.ljust(ds - ks, b"\0") + data


def parse_sfo(b):
    """{key: str | int} of a PARAM.SFO (used by the tests and the read-back; raises ValueError on a malformed one)."""
    if len(b) < 20 or b[:4] != b"\0PSF": raise ValueError("not a PARAM.SFO")
    _, ks, ds, n = struct.unpack_from("<IIII", b, 4)
    out = {}
    for i in range(n):
        ko, fmt, ln, mx, do = struct.unpack_from("<HHIII", b, 20 + i * 16)
        k = b[ks + ko:b.index(b"\0", ks + ko)].decode()
        raw = b[ds + do:ds + do + ln]
        out[k] = struct.unpack("<I", raw)[0] if fmt == 0x0404 else raw.rstrip(b"\0").decode("utf-8")
    return out


def disc_id(gid):
    """A made-up id in the shape the XMB expects (4 letters, 5 digits). 'EOSG' is not a real publisher prefix."""
    return "EOSG%05d" % (int(gid, 16) % 100000)


def tile_sfo(gid, title):
    return sfo({"BOOTABLE": 1, "CATEGORY": "MG", "DISC_ID": disc_id(gid), "DISC_VERSION": "1.00", "PARENTAL_LEVEL": 1,
                "PSP_SYSTEM_VER": "1.00", "REGION": 32768, "TITLE": title})


def pbp(sfo_bytes, icon=None, data=STUB):
    """A PBP: header, eight section offsets (SFO, ICON0, ICON1, PIC0, PIC1, SND0, DATA.PSP, DATA.PSAR), then the sections."""
    icon = icon or b""
    o_sfo = 40; o_icon = o_sfo + len(sfo_bytes); o_rest = o_icon + len(icon)
    offs = [o_sfo, o_icon, o_rest, o_rest, o_rest, o_rest, o_rest, o_rest + len(data)]
    return b"\0PBP" + struct.pack("<I", 0x10000) + b"".join(struct.pack("<I", x) for x in offs) + sfo_bytes + icon + data


def pbp_sections(b):
    """{"sfo": bytes, "icon": bytes, "data": bytes} of a PBP we wrote."""
    if b[:4] != b"\0PBP": raise ValueError("not a PBP")
    o = struct.unpack_from("<8I", b, 8)
    return {"sfo": b[o[0]:o[1]], "icon": b[o[1]:o[2]], "data": b[o[6]:o[7]]}


def load_index(storage):
    """The Games index's {id: entry} from <storage>/state/games.json (schema 1); a missing, corrupt or foreign-schema file, or a non-object entry, is dropped
    (games/index.py reads the same file; this module does not import it so it runs in the mode manager)."""
    try:
        with open(os.path.join(storage, "state", "games.json")) as f: d = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict) or d.get("schema") != 1 or not isinstance(d.get("games"), dict): return {}
    return {k: v for k, v in d["games"].items() if isinstance(v, dict) and v.get("id") == k}


def read_index(storage):
    """Like load_index, but None for a missing, corrupt or foreign-schema file and {} only for a real index that holds no game: the keeper prunes the
    last tile on the second and never on the first (a half-written file must not wipe the XMB's tiles)."""
    try:
        with open(os.path.join(storage, "state", "games.json")) as f: d = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("schema") != 1 or not isinstance(d.get("games"), dict): return None
    return {k: v for k, v in d["games"].items() if isinstance(v, dict) and v.get("id") == k}


def clean_title(title, fallback):
    t = "".join(c for c in (title or "") if c.isprintable() and c not in "\r\n\t").strip()
    t = t.encode("utf-8")[:MAX_TITLE].decode("utf-8", "ignore").strip()
    return t or fallback


def _safe_rel(rel):
    """The game's path under the games folder, or None: relative, no .. and no empty parts."""
    if not isinstance(rel, str) or not rel or len(rel.encode("utf-8", "replace")) > 512 or rel != rel.strip(): return None
    if any(c in '"\\' or ord(c) < 0x20 or ord(c) == 0x7f for c in rel): return None       # the patched PPSSPP's marker reader takes no escapes (ppsspp/eternalos/tile.h)
    parts = rel.split("/")
    if rel.startswith("/") or any(p in ("", ".", "..") for p in parts): return None
    return rel


def wanted(games, storage):
    """{id: {"title", "path", "icon"}} for every PSP title with a file in the index (`games`: the index's {id: entry}); malformed entries are skipped."""
    out = {}
    if not isinstance(games, dict): return out
    root = os.path.join(storage, "games")
    for gid, e in games.items():
        if not isinstance(e, dict) or e.get("system") != "psp" or not isinstance(gid, str) or not ID_RE.match(gid) or e.get("id") != gid: continue
        rel = _safe_rel(e.get("path"))
        if rel is None: continue
        p = os.path.join(root, *rel.split("/"))
        if os.path.islink(p) or not os.path.isfile(p): continue
        out[gid] = {"title": clean_title(e.get("title"), os.path.splitext(rel.rsplit("/", 1)[-1])[0] or "PSP game"), "path": rel, "icon": e.get("icon")}
    return out


def _icon(storage, rel):
    """The index icon's bytes when it is a PNG inside state/, small enough, else None."""
    if not isinstance(rel, str) or not rel.startswith("games-icons/") or ".." in rel.split("/"): return None
    p = os.path.join(storage, "state", *rel.split("/"))
    try:
        if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > MAX_ICON: return None
        with open(p, "rb") as f: b = f.read()
    except OSError:
        return None
    return b if b[:8] == PNG else None


def _read(p):
    try:
        with open(p, "rb") as f: return f.read()
    except OSError:
        return None


def _write(p, data):
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)


def _marker_ok(d, gid):
    """True when `d` is a tile directory of ours for `gid`: the marker is a plain file naming that id."""
    m = os.path.join(d, MARKER)
    if os.path.islink(m) or not os.path.isfile(m): return False
    try:
        with open(m) as f: j = json.load(f)
    except (OSError, ValueError):
        return False
    return isinstance(j, dict) and j.get("id") == gid


def ours(game_dir):
    """{id: path} of the tile directories we made: the name pattern, a real directory, and our marker naming the same id."""
    out = {}
    try: names = os.listdir(game_dir)
    except OSError: return out
    for n in names:
        d = os.path.join(game_dir, n)
        if DIR_RE.match(n) and os.path.isdir(d) and not os.path.islink(d) and _marker_ok(d, n[len(PREFIX):]): out[n[len(PREFIX):]] = d
    return out


def _safe_game_dir(memstick):
    """<memstick>/PSP/GAME, created when missing; None when any part is a link or not a directory."""
    p = memstick
    for part in ("", "PSP", "GAME"):
        p = os.path.join(p, part) if part else p
        if os.path.islink(p) or (os.path.lexists(p) and not os.path.isdir(p)): return None
    os.makedirs(p, exist_ok=True)
    return p


def _remove(d):
    """Remove the two files we write; the directory only when nothing else is in it."""
    for n in (EBOOT, EBOOT + ".tmp", MARKER, MARKER + ".tmp"):
        try: os.remove(os.path.join(d, n))
        except OSError: pass
    try: os.rmdir(d)
    except OSError: pass


def sync(memstick, storage, games, log=lambda m: None, allow_empty=False):
    """Make the memory stick's tiles match `games` (the index's {id: entry}). -> {"added": [ids], "updated": [ids], "removed": [ids], "skipped": [ids], "noop": reason|None}.
    An empty or malformed index is a no-op (never prunes), unless the caller read a real, empty one (`allow_empty`, sync_index)."""
    res = {"added": [], "updated": [], "removed": [], "skipped": [], "noop": None}
    if not isinstance(games, dict) or (not games and not allow_empty):
        res["noop"] = "no index"; return res
    gd = _safe_game_dir(memstick)
    if gd is None:
        log("psp: tiles skipped (the memory stick folder is not a plain directory)"); res["noop"] = "unsafe folder"; return res
    want, have = wanted(games, storage), ours(gd)
    for gid, w in sorted(want.items()):
        d = os.path.join(gd, PREFIX + gid)
        marker = json.dumps({"v": 1, "id": gid, "path": w["path"]}, sort_keys=True, ensure_ascii=False).encode("utf-8")
        body = pbp(tile_sfo(gid, w["title"]), _icon(storage, w["icon"]))
        try:
            if gid in have:
                if _read(os.path.join(d, EBOOT)) == body and _read(os.path.join(d, MARKER)) == marker: continue
                _write(os.path.join(d, MARKER), marker); _write(os.path.join(d, EBOOT), body); res["updated"].append(gid)
            elif os.path.lexists(d):
                res["skipped"].append(gid); log("psp: a folder named like a tile is not ours, left alone"); continue
            else:
                os.makedirs(d)
                _write(os.path.join(d, MARKER), marker); _write(os.path.join(d, EBOOT), body); res["added"].append(gid)
        except OSError:
            res["skipped"].append(gid); log("psp: a tile could not be written")
    for gid, d in sorted(have.items()):
        if gid not in want: _remove(d); res["removed"].append(gid)
    return res


def sync_index(memstick, storage, log=lambda m: None):
    """sync() from the Games index on disk. A real index with no games removes our tiles; a missing or unreadable one changes nothing."""
    games = read_index(storage)
    if games is None: return {"added": [], "updated": [], "removed": [], "skipped": [], "noop": "no index"}
    return sync(memstick, storage, games, log=log, allow_empty=True)


class Watch:
    """The PSP home's tiles follow the Games index while it runs (a game sent from Connect or copied, a game removed). tick() is cheap: it stats the
    index and re-reads it only when it changed. When a tile was added, changed or removed it calls `rescan()` (the emulator reboots the XMB, which lists
    the folder again); a rescan that answers False is asked again on the next tick."""
    def __init__(self, memstick, storage, log=lambda m: None):
        self.ms, self.storage, self.log, self.stamp, self.pending = memstick, storage, log, None, False

    def _stamp(self):
        try: st = os.stat(os.path.join(self.storage, "state", "games.json"))
        except OSError: return None
        return (st.st_mtime_ns, st.st_size, st.st_ino)

    def tick(self, rescan):
        try:
            st = self._stamp()
            if st is not None and st != self.stamp:
                r = sync_index(self.ms, self.storage, log=self.log)
                if r["noop"] != "no index":      # an index not readable yet is looked at again next tick
                    self.stamp = st
                    if r["added"] or r["updated"] or r["removed"]:
                        self.log(f"psp: tiles +{len(r['added'])} ~{len(r['updated'])} -{len(r['removed'])}")
                        self.pending = True
            if self.pending and rescan() is not False: self.pending = False
        except Exception as e: self.log(f"psp: tile watch failed ({type(e).__name__})")   # noqa: BLE001 (never ends the keeper)
