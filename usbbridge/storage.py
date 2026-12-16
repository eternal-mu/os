"""STORAGE (0x22): the read-only storage breakdown Connect's Storage page shows (installer/PROTOCOL.md). Sizes only. Nothing here reads a
file's content; names appear only for what Connect's own panels already list (games, saves, save states, music, themes, screenshots).
A system file is never named: it shows as its home folder (3ds, ds, dsi) at most, a crash report not at all. Symlinks are never followed,
a root inside another root is counted once, and a scan that runs long stops and says `partial`."""
import heapq
import os
import time

CATEGORIES = ["games_3ds", "games_ds", "games_dsi", "saves", "states", "system", "music", "themes", "screenshots", "reports", "other"]
NAMED = {"games_3ds", "games_ds", "games_dsi", "saves", "states", "music", "themes", "screenshots"}
HOMES = ("3ds", "ds", "dsi")
EXT = {".3ds": "3ds", ".3dsx": "3ds", ".cia": "3ds", ".cci": "3ds", ".cxi": "3ds", ".nds": "ds", ".srl": "ds", ".dsi": "dsi"}
MAX_TOP = 20


def _game_category(rel_parts):
    """games_<system> from a games-root-relative path: a leading 3ds/ds/dsi folder says it, else the extension; None is not a game."""
    ext = EXT.get(os.path.splitext(rel_parts[-1])[1].lower())
    top = rel_parts[0] if len(rel_parts) > 1 and rel_parts[0] in HOMES else None
    system = top or ext
    return ("games_" + system) if system and ext else None


class StorageReport:
    def __init__(self, volume, roots, themes_dir=None, statvfs=os.statvfs, deadline=5.0, max_entries=400000, top=10):
        """volume: the card's data volume (/storage/eternalos). roots: {name: path} for games, saves, states, system, music, screenshots, reports.
        themes_dir: the theme library. statvfs: injectable for tests."""
        self.volume, self.statvfs, self.deadline, self.max_entries, self.top = volume, statvfs, deadline, max_entries, top
        paths = {n: os.path.realpath(p) for n, p in roots.items() if isinstance(p, str) and p}
        if themes_dir:
            paths["themes"] = os.path.realpath(themes_dir)
        self.paths = paths

    def _walk(self, root, skip):
        """(relative parts, size) of every regular file under root; stops at the deadline or the entry cap (self.partial)."""
        stack = [(root, ())]
        while stack:
            d, parts = stack.pop()
            try:
                it = os.scandir(d)
            except OSError:
                continue
            with it:
                for e in it:
                    self.seen += 1
                    if self.seen > self.max_entries or time.monotonic() > self.stop:
                        self.partial = True
                        return
                    try:
                        if e.is_symlink():
                            continue
                        if e.is_dir(follow_symlinks=False):
                            if os.path.realpath(e.path) not in skip:
                                stack.append((e.path, parts + (e.name,)))
                        elif e.is_file(follow_symlinks=False):
                            yield parts + (e.name,), e.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue

    def report(self, top=None):
        top = self.top if top is None else top
        try:
            v = self.statvfs(self.volume)
            total, free = v.f_blocks * v.f_frsize, v.f_bavail * v.f_frsize
        except (OSError, TypeError):
            return {"ready": False, "reason": "no_storage"}
        self.seen, self.partial, self.stop = 0, False, time.monotonic() + self.deadline
        sums = {c: [0, 0] for c in CATEGORIES}
        items = {}   # (category, name) -> bytes

        def add(cat, size, name=None):
            sums[cat][0] += size
            sums[cat][1] += 1
            if name is not None and cat in NAMED | {"system"}:
                items[(cat, name)] = items.get((cat, name), 0) + size

        for name in ("system", "saves", "states", "music", "themes", "screenshots", "reports", "games"):
            root = self.paths.get(name)
            if not root:
                continue
            skip = {p for n, p in self.paths.items() if n != name and p != root}
            for parts, size in self._walk(root, skip):
                if name == "games":
                    cat = _game_category(parts)
                    if cat:
                        add(cat, size, parts[-1])
                elif name == "system":
                    add("system", size, parts[0] if len(parts) > 1 and parts[0] in HOMES else None)
                elif name in ("saves", "states", "themes"):
                    add(name, size, parts[0] if len(parts) > 1 else None)   # a game's or a theme's folder is one item
                elif name == "reports":
                    add("reports", size)
                else:
                    add(name, size, parts[-1])
        known = sum(b for c, (b, _) in sums.items() if c != "other")
        used = max(total - free, known)
        sums["other"][0] = used - known
        largest = heapq.nlargest(top, ((b, c, n) for (c, n), b in items.items()), key=lambda t: (t[0], t[1], t[2]))
        return {"ready": True, "total": total, "free": free, "used": used,
                "categories": [{"id": c, "bytes": sums[c][0], "files": sums[c][1]} for c in CATEGORIES],
                "largest": [{"category": c, "name": n, "bytes": b} for b, c, n in largest], "partial": self.partial}
