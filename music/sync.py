"""Make the card's music library (<storage>/music) visible to 3DS Sound (Azahar's sdmc) and DSi Sound (melonDS's DSi SD folder).

Each target gets a copy under Music/EternalOS/. What a sync placed is recorded in <state>/music-<app>.json; only recorded files are ever
overwritten or deleted, so user files in the target (and anything outside it) are never touched. A lost manifest leaves copies behind,
never removes anything else. DSi is only written while melonDS is stopped: it imports the folder when it starts and exports its image
back when it stops, so a change made meanwhile would be lost. A busy DSi leaves the work `pending`; the mode switch runs sync again."""
import json
import os
import shutil
import threading

from .check import EXT_3DS, EXT_DSI, MAX_TOTAL_3DS, PER_FOLDER, ext_of

SUB = os.path.join("Music", "EternalOS")
APPS = {"3ds": EXT_3DS, "dsi": EXT_DSI}
REASON = {"mp3_not_supported": "DSi Sound plays AAC only (.m4a .mp4 .3gp), not MP3",
          "folder_limit": "more than %d tracks in this folder: the app shows only the first %d" % (PER_FOLDER, PER_FOLDER),
          "total_limit": "more than %d tracks: the app shows no more" % MAX_TOTAL_3DS}


def scan(lib):
    """-> {rel: (size, mtime_ns)} of every regular, non-hidden file with a playable extension; symlinks are ignored."""
    out = {}
    for d, dirs, files in os.walk(lib, followlinks=False):
        dirs[:] = sorted(x for x in dirs if not x.startswith(".") and not os.path.islink(os.path.join(d, x)))
        for f in sorted(files):
            p = os.path.join(d, f)
            if f.startswith(".") or ext_of(f) not in EXT_3DS or os.path.islink(p):
                continue
            try:
                st = os.lstat(p)
            except OSError:
                continue
            out[os.path.relpath(p, lib)] = (st.st_size, st.st_mtime_ns)
    return out


def plan(files, app):
    """files = scan(). -> (want {rel: sig}, skipped [{path, reason}]) for one app. Order is by path, so limits are stable."""
    want, skipped, per = {}, [], {}
    for rel in sorted(files):
        if ext_of(rel) not in APPS[app]:
            skipped.append({"path": rel, "reason": "mp3_not_supported"})
            continue
        d = os.path.dirname(rel)
        if len(want) >= MAX_TOTAL_3DS:
            skipped.append({"path": rel, "reason": "total_limit"})
        elif per.get(d, 0) >= PER_FOLDER:
            skipped.append({"path": rel, "reason": "folder_limit"})
        else:
            per[d] = per.get(d, 0) + 1
            want[rel] = files[rel]
    return want, skipped


def diff(want, have):
    """have = manifest {rel: sig}. -> (copy [rel], remove [rel])."""
    copy = [r for r in sorted(want) if have.get(r) != list(want[r])]
    return copy, sorted(r for r in have if r not in want)


def _safe(rel):
    return isinstance(rel, str) and rel and not os.path.isabs(rel) and ".." not in rel.split("/") and "\\" not in rel


def _inside(base, p):
    base = os.path.realpath(base)
    return os.path.commonpath([base, os.path.realpath(p)]) == base


class Music:
    def __init__(self, lib, state, azahar, dsi_sd, dsi_busy=lambda: False, log=print):
        self.lib, self.state, self.log, self.dsi_busy = lib, state, log, dsi_busy
        self.targets = {"3ds": os.path.join(azahar, "sdmc", SUB), "dsi": os.path.join(dsi_sd, SUB)}
        self.owner = {"3ds": azahar, "dsi": dsi_sd}
        self.lock = threading.Lock()

    def _mpath(self, app):
        return os.path.join(self.state, "music-%s.json" % app)

    def _load(self, app):
        try:
            with open(self._mpath(app)) as f:
                m = json.load(f).get("files", {})
            return {k: v for k, v in m.items() if _safe(k) and isinstance(v, list)}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save(self, app, files):
        os.makedirs(self.state, exist_ok=True)
        tmp = self._mpath(app) + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"files": files}, f, sort_keys=True)
        os.replace(tmp, self._mpath(app))

    def _chown(self, app, p):
        try:
            top = self.owner[app]
            while not os.path.exists(top) and top != "/":
                top = os.path.dirname(top)
            st = os.stat(top)
            os.chown(p, st.st_uid, st.st_gid)
        except OSError:
            pass

    def _mkdirs(self, app, d):
        top = self.owner[app]
        todo = []
        while not os.path.isdir(d) and len(d) > len(top):
            todo.append(d)
            d = os.path.dirname(d)
        for x in reversed(todo):
            os.makedirs(x, exist_ok=True)
            self._chown(app, x)

    def _prune(self, target, rel):
        d = os.path.dirname(os.path.join(target, rel))
        while d != target and _inside(target, d):
            try:
                os.rmdir(d)  # only an empty directory goes
            except OSError:
                return
            d = os.path.dirname(d)

    def _apply(self, app, files):
        """-> manifest after the run. Failures are logged and leave that file out of (or in) the manifest as it really is."""
        target = self.targets[app]
        have = self._load(app)
        want, _ = plan(files, app)
        copy, remove = diff(want, have)
        for rel in remove:
            p = os.path.join(target, rel)
            try:
                if _inside(target, p) and os.path.isfile(p) and not os.path.islink(p):
                    os.unlink(p)
                    self._prune(target, rel)
                have.pop(rel, None)
            except OSError as e:
                self.log("music %s: could not remove %s: %r" % (app, rel, e))
        for rel in copy:
            src, dst = os.path.join(self.lib, rel), os.path.join(target, rel)
            try:
                if not _inside(target, dst):
                    continue
                if os.path.lexists(dst) and rel not in have:
                    self.log("music %s: %s is already there and isn't ours: left alone" % (app, rel))
                    continue
                self._mkdirs(app, os.path.dirname(dst))
                tmp = dst + ".part"
                shutil.copyfile(src, tmp)
                self._chown(app, tmp)
                os.replace(tmp, dst)
                have[rel] = list(want[rel])
            except OSError as e:
                self.log("music %s: could not copy %s: %r" % (app, rel, e))
        return have

    def sync(self):
        """-> {"3ds": {...}, "dsi": {..., "pending": bool}} counts. Safe to call from any thread; one run at a time."""
        with self.lock:
            files = scan(self.lib) if os.path.isdir(self.lib) else {}
            out = {}
            for app in APPS:
                if app == "dsi" and self.dsi_busy():
                    out[app] = {"pending": True}
                    continue
                try:
                    have = self._apply(app, files)
                    self._save(app, have)
                    out[app] = {"visible": len(have), "pending": False}
                except OSError as e:
                    self.log("music %s failed: %r" % (app, e))
                    out[app] = {"error": str(e)}
            return out

    def status(self):
        files = scan(self.lib) if os.path.isdir(self.lib) else {}
        try:
            free = shutil.disk_usage(self.lib if os.path.isdir(self.lib) else os.path.dirname(self.lib)).free
        except OSError:
            free = 0
        per = {}
        for app in APPS:
            want, skipped = plan(files, app)
            have = self._load(app)
            vis = [r for r in have if os.path.isfile(os.path.join(self.targets[app], r))]
            e = {"visible": len(vis), "skipped": skipped}
            if app == "dsi":
                e["pending"] = set(have) != set(want) or any(list(want[r]) != list(have[r]) for r in want if r in have)
            per[app] = e
        return {"tracks": len(files), "bytes": sum(s for s, _ in files.values()), "free_bytes": free, "per_app": per}
