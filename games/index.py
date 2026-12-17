"""The games index: what is on the card, one entry per game, read by every home (3DS HOME forwarders, the DSi Menu importer, the DS Games cart).

Card layout (docs/ds-dsi-integration.md, sysbridge/firstboot.py TREE): <storage>/games/{3ds,ds,dsi}/<file> (and games/other/<x>.rpx or .wuhb: Other homebrew, games/other.py); the index lives in
<storage>/state/games.json (schema 1) with icons as PNGs in <storage>/state/games-icons/<id>.png.

Game id: the first 16 hex digits of sha256(GAME_ID_TAG + size(u64 LE) + sampled bytes). Files up to 8 MiB are hashed whole; bigger ones by their
first 1 MiB, last 1 MiB and 32 evenly spaced 64 KiB blocks (about 4 MiB read, so a boot scan of a full card is quick). The same content is the same
game wherever it sits or whatever it is called. Sampling means two different files could in theory share an id; nothing destructive trusts the id:
a source is deleted only after install.verify() proved the installed bytes (full sha256) from disk. Each file's id, title and icon are cached by
(path, size, mtime_ns) in the previous index, so only new or changed files are read.

Entry: {id, system: 3ds|ds|dsi|other or a classic system ID (games/consoles.py, also needs_bios), path: "3ds/x.3ds" | null (3DS game installed and its file removed), size, mtime_ns, title, icon: "games-icons/<id>.png" | null,
        homebrew: bool (header heuristic, rule in games/fmt.py; .3dsx always: indexed, never installed),
        added, played (epoch seconds | null), install: {state: installed|error|unsupported, ...} (3ds only)}
        install.installed also carries title_id, contents, ticket (games.install's record: what uninstall may remove)."""
import hashlib
import json
import os
import struct
import tempfile

from . import consoles, fmt

SCHEMA = 1
SYSTEMS = {"3ds": {"3ds", "cci", "cxi", "app", "cia", "3dsx"}, "ds": {"nds", "srl"}, "dsi": {"nds", "dsi", "srl"}}
OPTIONAL_SYSTEMS = {"other": {"rpx", "wuhb"}}   # a folder only a Other card has (games/other.py): scanned like the others, never required to exist
WHOLE, HEAD, SAMPLES, BLOCK = 8 << 20, 1 << 20, 32, 64 << 10
VOLATILE = {"added", "played", "mtime_ns"}


# The id is a stored and cross-repo format (Connect on the site computes the same one; saves and installed forwarders are keyed by it), so its
# domain tag keeps the name it was published under. Spelled in two pieces so tools/rename-ids.py leaves it alone (tests/unit/test_wire_constants.py).
GAME_ID_TAG = b"du" + b"etos-game-v1"


def game_id(path, size=None):
    st = os.stat(path)
    size = st.st_size if size is None else size
    h = hashlib.sha256(GAME_ID_TAG + struct.pack("<Q", size))
    with open(path, "rb") as f:
        if size <= WHOLE:
            h.update(f.read())
        else:
            h.update(f.read(HEAD))
            f.seek(size - HEAD)
            h.update(f.read(HEAD))
            for i in range(SAMPLES):
                f.seek(i * (size - BLOCK) // (SAMPLES - 1))
                h.update(f.read(BLOCK))
    return h.hexdigest()[:16]


def list_files(games_root):
    """[(system, rel path, abs path, lstat)] for regular, non-symlink, non-hidden files with a known extension under games/<system>/ (recursive).
    Older-console candidates (system None: their system comes from consoles.detect) are the files with a classic extension anywhere else under games/."""
    out = []
    for system, exts in list(SYSTEMS.items()) + list(OPTIONAL_SYSTEMS.items()):
        base = os.path.join(games_root, system)
        for dirpath, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = sorted(d for d in dirs if not d.startswith("."))
            for n in sorted(files):
                p = os.path.join(dirpath, n)
                if n.startswith(".") or "." not in n or n.rsplit(".", 1)[1].lower() not in exts:
                    continue
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                out.append((system, os.path.relpath(p, games_root).replace(os.sep, "/"), p, st))
    for dirpath, dirs, files in os.walk(games_root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and not (dirpath == games_root and (d in SYSTEMS or d in OPTIONAL_SYSTEMS)))
        for n in sorted(files):
            p = os.path.join(dirpath, n)
            if n.startswith(".") or "." not in n or n.rsplit(".", 1)[1].lower() not in consoles.ALL_EXTS:
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if os.path.islink(p) or not os.path.isfile(p):
                continue
            out.append((None, os.path.relpath(p, games_root).replace(os.sep, "/"), p, st))
    return out


def scan(games_root, old, now, settle=0.0, icon_sink=None):
    """-> {id: entry} for the files on the card. `old`: the previous index's games (cache and carried added/played/install).
    New files modified within `settle` seconds are left for the next scan (still being copied). icon_sink(id, png) stores a new icon."""
    cache = {e["path"]: e for e in old.values() if e.get("path")}
    games = {}
    found = list_files(games_root)
    parts = set()                                   # images and tracks a .cue / .gdi sheet pulls in: part of that game, not games of their own
    for system, rel, p, st in found:
        if system is None and rel.rsplit(".", 1)[1].lower() in ("cue", "gdi"):
            parts |= consoles.companions(p)
    for system, rel, p, st in found:
        c = cache.get(rel)
        if system is None:
            if p in parts:
                continue
            if c and c.get("size") == st.st_size and c.get("mtime_ns") == st.st_mtime_ns and c.get("system") in consoles.SHOWN:
                system = c["system"]
            else:
                if settle and now - st.st_mtime < settle:
                    continue
                system = consoles.detect(p)         # unsupported or unrecognised files are ignored, silently
                if system is None:
                    continue
        if c and c.get("size") == st.st_size and c.get("mtime_ns") == st.st_mtime_ns and c.get("system") == system:
            e = dict(c)
        else:
            if settle and now - st.st_mtime < settle and not (c and c.get("size") == st.st_size):
                continue
            try:
                gid = game_id(p, st.st_size)
            except OSError:
                continue
            info = fmt.inspect(p, system)
            e = {"id": gid, "system": system, "path": rel, "size": st.st_size, "mtime_ns": st.st_mtime_ns, "title": info["title"], "icon": None,
                 "homebrew": info["homebrew"], "added": None, "played": None}
            if system in consoles.SYSTEMS:
                e["needs_bios"] = consoles.needs_bios(system)
            if info["icon"] and icon_sink:
                e["icon"] = icon_sink(gid, info["icon"])
        prev = old.get(e["id"])
        if prev:
            for k in ("added", "played"):
                e[k] = prev.get(k)
            if prev.get("install"):
                e["install"] = prev["install"]
            if not e.get("icon"):
                e["icon"] = prev.get("icon")
        if e["added"] is None:
            e["added"] = now
        if e["id"] in games:                      # the same content twice: the first path is the game, the other stays untouched
            games[e["id"]].setdefault("dupes", []).append(rel)
            continue
        games[e["id"]] = e
    return games


def diff(old, new):
    """{"added": [ids], "removed": [ids], "changed": [ids]} between two {id: entry} maps. changed = same id, but path, size, system, title,
    icon or install state differ (timestamps don't count)."""
    key = lambda e: {k: v for k, v in e.items() if k not in VOLATILE}
    return {"added": sorted(set(new) - set(old)), "removed": sorted(set(old) - set(new)),
            "changed": sorted(i for i in set(old) & set(new) if key(old[i]) != key(new[i]))}


def load(path):
    """{id: entry}; a missing, empty, corrupt or foreign-schema file is an empty index (the next scan rebuilds it)."""
    try:
        with open(path) as f:
            d = json.load(f)
        if isinstance(d, dict) and d.get("schema") == SCHEMA and isinstance(d.get("games"), dict):
            return {k: v for k, v in d["games"].items() if isinstance(v, dict) and v.get("id") == k}
    except (OSError, ValueError):
        pass
    return {}


def write_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save(path, games):
    write_atomic(path, json.dumps({"schema": SCHEMA, "games": games}, indent=1, sort_keys=True).encode())
