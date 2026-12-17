"""Sync the card's games with the index and with Azahar: scan, diff, install new 3DS games, delete their sources once verified, uninstall what's gone.

Run at boot (`python3 -m games sync`, eternalos-games-sync.service, before kiosk.service) and after each Connect copy or delete (usbbridge/usbd.py).
One lock serialises runs. The index is saved before any source is deleted, so a crash between install and delete leaves a record that owns the
title and the next sync finishes the job. What parts 2-5 read: `Library.games()` / state/games.json (games/index.py).

3DS lifecycle: file lands in games/3ds -> indexed (install pending) -> installed + verified -> source deleted, entry keeps path null and the
install record. An installed game has no file to delete, so it leaves through Library.remove(id) (uninstall: content and ticket go, saves stay).
A source deleted before its install finished simply leaves the index. Nothing is ever uninstalled that this index did not install."""
import fcntl
import os
import time

from . import art as A
from . import index as X
from . import install as I
from . import other as W
from . import forwarder as F

PERMANENT = {"encrypted", "bad_file", "unsupported_title", "conflict"}   # retried only when the file changes


class Library:
    def __init__(self, storage, azahar_user, now=time.time, settle=2.0, log=None, forwarder_template=F.DEFAULT_TEMPLATE, art_dir=None):
        self.storage, self.now, self.settle = storage, now, settle
        self.log = log or (lambda m: print("eternalos-games: " + m, flush=True))
        self.games_root = os.path.join(storage, "games")
        self.state = os.path.join(storage, "state")
        self.path = os.path.join(self.state, "games.json")
        self.az = I.Azahar(azahar_user)
        self.mlc = os.path.join(storage, "system", "other", "mlc01")     # the user's own Other firmware tree (Connect writes it); Other homebrew installs into it
        self.art_dir = art_dir or os.path.join(storage, "art")       # games/art.py: Connect's art for games that lack their own
        self.fw = F.Forwarders(storage, self.az, forwarder_template, log=self.log, art_dir=self.art_dir)

    def games(self):
        return X.load(self.path)

    def other_changed(self):
        """A Other title was installed or removed: a running patched Other rescans (best effort, never fails the sync)."""
        try:
            W.refresh_running()
        except Exception as e:          # noqa: BLE001
            self.log("other refresh: %s" % e)

    def art_status(self, offset=0, limit=200, include_all=False):
        """-> {games: [{id, system, title, missing: [slot...]}], total, slots}: the ART verb. A DS or 3DS game with an icon of its own misses nothing (its own art
        always wins); every other game misses the slots the art root has no usable file for. By default only games that miss something, sorted by title."""
        rows = []
        for e in self.games().values():
            own = e.get("system") in ("3ds", "ds", "dsi") and bool(e.get("icon"))
            miss = [] if own else [s for s in A.SLOTS if s not in (e.get("art") or [])]
            if miss or include_all:
                rows.append({"id": e["id"], "system": e.get("system"), "title": e.get("title") or e["id"], "missing": miss})
        rows.sort(key=lambda r: (r["title"].lower(), r["id"]))
        return {"games": rows[offset:offset + limit], "total": len(rows), "slots": A.SLOTS}

    def layout_tiles(self):
        """{title id (int): folder name} for HOME's folders: every forwarder we own, and installed 3DS homebrew (the Homebrew folder)."""
        tiles = {t: v["folder"] for t, v in self.fw.tiles().items() if v.get("folder")}
        tiles.update(F.homebrew_titles(self.games()))
        return {int(t, 16): n for t, n in tiles.items()}

    def _icon(self, gid, png):
        rel = "games-icons/%s.png" % gid
        X.write_atomic(os.path.join(self.state, rel), png)
        return rel

    def _lock(self):
        os.makedirs(self.state, exist_ok=True)
        f = open(os.path.join(self.state, "games.lock"), "a+")
        fcntl.flock(f, fcntl.LOCK_EX)
        return f

    def sync(self, settle=None, install=True):
        """-> {"added", "removed", "changed": [ids], "installed": [ids], "errors": {id: reason}}"""
        lock = self._lock()
        try:
            return self._sync(self.settle if settle is None else settle, install)
        finally:
            lock.close()

    def _sync(self, settle, install):
        old = X.load(self.path)
        new = X.scan(self.games_root, old, self.now(), settle, self._icon)
        for gid, e in old.items():                      # installed games have no file: they stay while their title is intact on disk
            if gid not in new and (e.get("install") or {}).get("state") == "installed" and e.get("path") is None:
                if I.verify(self.az, e["install"]):
                    new[gid] = e
                else:
                    self.log("installed game %s no longer on disk: dropped from the index" % gid)
        for gid, e in old.items():                      # a Other game whose file left games/other: its title goes, its saves stay
            if gid not in new and e.get("system") == "other" and (e.get("install") or {}).get("state") == "installed":
                if not W.uninstall(self.mlc, gid, e["install"]):
                    self.log("other title of %s not removed: not ours or not readable" % gid)
        for e in new.values():
            if e["system"] == "3ds" and "install" not in e and I.ext_of(e["path"]) not in I.INSTALLABLE_EXT:
                e["install"] = {"state": "unsupported", "reason": "not_installable"}
        report = {"installed": [], "errors": {}}
        if install:
            for gid in sorted(new):
                if gid in new:                                  # an install may supersede a later entry
                    self._install_one(new, gid, report)
        for e in new.values():                                  # the art slots filled for each game; an arrival shows as a change and rebuilds the tile
            have = A.present(self.art_dir, e["id"])
            if have:
                e["art"] = have
            else:
                e.pop("art", None)
        d = X.diff(old, new)
        d.update(report)
        X.save(self.path, new)
        if any((new.get(g) or old.get(g) or {}).get("system") == "other" for g in d["added"] + d["removed"] + d["installed"]):
            self.other_changed()                                 # after the index is saved: a running Other rescans its titles
        d["forwarders"] = self._forwarders(new)
        return d

    def _forwarders(self, games):
        """DS, DSi and .3dsx games get a tile on 3DS HOME (games/forwarder.py). A failure here never fails the sync."""
        roots_ok = all(os.path.isdir(os.path.join(self.games_root, s)) for s in X.SYSTEMS)
        try:
            return self.fw.sync(games, roots_ok)
        except Exception as e:          # noqa: BLE001 - the games sync must finish whatever the forwarders do
            self.log("forwarders: %s" % e)
            return {"added": [], "updated": [], "removed": [], "over_limit": [], "errors": {}}

    def _install_one(self, games, gid, report):
        e = games[gid]
        inst = e.get("install") or {}
        if e["system"] == "other":
            return self._install_other(e, gid, report)
        if e["system"] != "3ds" or not e.get("path") or inst.get("state") == "unsupported":
            return
        src = os.path.join(self.games_root, e["path"])
        snap = I.snapshot(src)
        owned = {g["install"]["title_id"]: g["install"] for g in games.values() if (g.get("install") or {}).get("state") == "installed"}
        if inst.get("state") == "installed":                   # an earlier run installed it but could not delete the file: finish that
            rec = inst
        else:
            if inst.get("state") == "error" and inst.get("reason") in PERMANENT and inst.get("size") == e["size"] and inst.get("mtime_ns") == e["mtime_ns"]:
                report["errors"][gid] = inst["reason"]
                return
            try:
                rec = I.install(self.az, src, owned)
            except I.InstallError as ex:
                e["install"] = {"state": "error", "reason": ex.reason, "size": e["size"], "mtime_ns": e["mtime_ns"]}
                report["errors"][gid] = ex.reason
                self.log("install of %s refused: %s" % (e["path"], ex.reason))
                return
            e["install"] = dict(rec, state="installed")
            report["installed"].append(gid)
            for other in [g for g, o in games.items() if g != gid and (o.get("install") or {}).get("title_id") == rec["title_id"]]:
                del games[other]                                # another version of the same title: replaced by this one
            X.save(self.path, games)                          # own the title in the index before the file goes
        if I.delete_source(self.games_root, e["path"], snap, self.az, rec):
            e["path"], e["size"], e["mtime_ns"] = None, None, None
        else:
            self.log("kept %s: not deleted (changed or not verified)" % e["path"])

    def _install_other(self, e, gid, report):
        """An .rpx under games/other becomes a title in the user's mlc01 (games/other.py). Nothing happens, and nothing is recorded, until the firmware is
        there: the next sync installs it. The source file stays. A refusal is remembered for this file (size, mtime) so it is not retried every sync."""
        inst = e.get("install") or {}
        if not e.get("path") or not W.has_store(self.mlc):
            return
        src = os.path.join(self.games_root, e["path"])
        if inst.get("state") == "installed" and W.verify(self.mlc, gid, inst):
            return
        if inst.get("state") == "error" and inst.get("reason") in PERMANENT and inst.get("size") == e["size"] and inst.get("mtime_ns") == e["mtime_ns"]:
            report["errors"][gid] = inst["reason"]
            return
        try:
            rec = W.install(self.mlc, src, gid, e.get("title") or gid)
        except W.OtherError as ex:
            e["install"] = {"state": "error", "reason": ex.reason, "size": e["size"], "mtime_ns": e["mtime_ns"]}
            report["errors"][gid] = ex.reason
            self.log("other install of %s refused: %s" % (e["path"], ex.reason))
            return
        e["install"] = dict(rec, state="installed")
        report["installed"].append(gid)

    def remove(self, gid):
        """Uninstall an installed 3DS game and drop it from the index (saves stay). False when the index didn't install it or the title changed."""
        lock = self._lock()
        try:
            games = X.load(self.path)
            e = games.get(gid)
            rec = (e or {}).get("install") or {}
            if not e or rec.get("state") != "installed":
                return False
            if e.get("system") == "other":                       # uninstall the title (saves stay) and delete the file: the game is gone, not reinstalled next sync
                if not W.uninstall(self.mlc, gid, rec):
                    return False
                if e.get("path"):
                    p = os.path.join(self.games_root, e["path"])
                    if os.path.isfile(p) and not os.path.islink(p):
                        os.unlink(p)
                del games[gid]
                X.save(self.path, games)
                return True
            owned = {g["install"]["title_id"]: g["install"] for g in games.values() if (g.get("install") or {}).get("state") == "installed"}
            if not I.uninstall(self.az, rec, owned):
                return False
            del games[gid]
            X.save(self.path, games)
            return True
        finally:
            lock.close()

    def mark_played(self, gid):
        lock = self._lock()
        try:
            games = X.load(self.path)
            if gid not in games:
                return False
            games[gid]["played"] = self.now()
            X.save(self.path, games)
            return True
        finally:
            lock.close()
