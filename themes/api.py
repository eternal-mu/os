"""themes.* commands: one layer for sysbridge and the USB bridge (THEMES, 0x1F). docs/themes.md.

  themes.list                  {ready, reason?, themes:[{id, name, author, description, body_size, bgm_size, has_bgm, has_preview, added, active}], active, limits, free_bytes}
  themes.install {path, activate?}   a package in the transfer dir (folder or .zip, put there through the USB bridge): validated, copied to the library
  themes.activate {ids}        1 id = HOME's theme, 2..10 = shuffle; only while Azahar is stopped
  themes.reset                 HOME's default theme
  themes.apply {ids | reset, confirm?}  show a theme now: 3DS HOME idle -> restart HOME (needs confirm), game open -> refused, DS/DSi -> written now
  themes.apply_pending         run by eternalos-mode while the system is stopped between the two halves of that restart
  themes.remove {id}           the library copy only; HOME's cache is not touched
  themes.preview {id}          copies preview.png to the transfer dir (theme-preview.png)"""
import os
import shutil
import time

from . import format as F, store as S
from .apply import decide
from .errors import ThemesError

MiB = 1 << 20
PENDING_TTL_S = 120    # a restart takes seconds; an older request is stale (a switch that never got to the stop) and is dropped
PREVIEW_NAME = "theme-preview.png"
SINGLE_BYTES = F.BODY_MAX + F.BGM_MAX + F.MANAGE_SIZE + 0x3000
SHUFFLE_BYTES = F.SHUFFLE_MAX * (F.BODY_MAX + F.BGM_MAX) + F.MANAGE_SIZE + 0x3000


def process_running(prefix):
    """True while a process whose name starts with `prefix` exists (HOME rewrites SaveData.dat at exit, so no writes then)."""
    try:
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open("/proc/%s/comm" % d) as f:
                        if f.read().strip().startswith(prefix[:15]):
                            return True
                except OSError:
                    pass
    except OSError:
        pass
    return False


def _free(path):
    while path and not os.path.exists(path):
        path = os.path.dirname(path)
    return shutil.disk_usage(path or "/").free


def _bad(msg):
    return ThemesError("bad_request", msg)


class ThemesApi:
    def __init__(self, user_dir, library_dir, transfer_dir=None, running_fn=None, free_fn=None, now=None, context_fn=None, restart_fn=None):
        self.user_dir, self.library_dir, self.transfer_dir = user_dir, library_dir, transfer_dir
        # context_fn() -> {"mode": running system, "game_running": bool}; restart_fn() stops and starts 3DS HOME (both set by sysbridge)
        self.context_fn, self.restart_fn, self.pending = context_fn, restart_fn, None
        self.running_fn, self.free_fn, self.now = running_fn or (lambda: process_running("azahar")), free_fn or _free, now
        self.library = S.Library(library_dir)

    def handle(self, cmd, req):
        if not isinstance(req, dict) or not isinstance(cmd, str):
            raise _bad("bad request")
        fn = {"themes.list": self.list, "themes.install": self.install, "themes.activate": self.activate, "themes.reset": self.reset,
              "themes.remove": self.remove, "themes.preview": self.preview, "themes.apply": self.apply, "themes.apply_pending": self.apply_pending}.get(cmd)
        if fn is None:
            raise _bad("unknown command")
        return fn(req)

    # ---- helpers ------------------------------------------------------------------------------------------------------------
    def _need_space(self, path, n):
        if self.free_fn(path) < n:
            raise ThemesError("no_space", "need %d MB" % -(-n // MiB))

    def _writable(self):
        """The extdata, when HOME may be edited: Azahar stopped and both extdata present."""
        if self.running_fn():
            raise ThemesError("busy", "stop the 3DS system first")
        return S.find_extdata(self.user_dir)

    def _active(self, themes):
        try:
            ah = S.find_extdata(self.user_dir).active_hashes()
        except ThemesError:
            return {"mode": "default", "ids": []}
        by = {t["sha256"]: t["id"] for t in themes}
        return {"mode": ah["mode"], "ids": [by[h] for h in ah["hashes"] if h in by]}

    # ---- commands -----------------------------------------------------------------------------------------------------------
    def list(self, req):
        themes = self.library.list()
        reason = "busy" if self.running_fn() else None
        try:
            S.find_extdata(self.user_dir)
        except ThemesError as e:
            reason = reason or e.code
        active = self._active(themes)
        r = {"ready": reason is None, "themes": [{"id": t["id"], "name": t.get("name", t["id"]), "author": t.get("author", ""), "description": t.get("description", ""),
                                                   "body_size": t["body_size"], "bgm_size": t["bgm_size"], "has_bgm": t["bgm_size"] > 0, "has_preview": bool(t.get("preview")),
                                                   "added": t.get("added", 0), "active": t["id"] in active["ids"]} for t in themes],
             "active": active, "limits": {"max_themes": self.library.max_themes, "shuffle_max": F.SHUFFLE_MAX, "body_max": F.BODY_MAX, "bgm_max": F.BGM_MAX},
             "free_bytes": self.free_fn(self.library_dir)}
        if reason:
            r["reason"] = reason
        return r

    def install(self, req):
        path, act = req.get("path"), req.get("activate", False)
        if not isinstance(path, str) or not path or not isinstance(act, bool):
            raise _bad("need {path, activate?}")
        if not self.transfer_dir:
            raise _bad("no transfer directory on this device")
        pkg = S.read_package(path, self.transfer_dir)
        meta, already = self.library.install(pkg, self.now() if self.now else None, check=lambda n: self._need_space(self.library_dir, n))
        r = {"id": meta["id"], "name": meta["name"], "already": already, "warnings": pkg.warnings, "activated": False}
        if act:
            try:
                self.activate({"ids": [meta["id"]]})
                r["activated"] = True
            except ThemesError as e:
                r["activate_error"] = e.code
        return r

    def activate(self, req):
        ids = req.get("ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= F.SHUFFLE_MAX or len(set(map(str, ids))) != len(ids):
            raise _bad("need {ids: 1..%d theme ids}" % F.SHUFFLE_MAX)
        for i in ids:
            S.valid_id(i)
        metas = [self.library.get(i) for i in ids]
        ext = self._writable()
        self._need_space(ext.theme_dir, (SINGLE_BYTES if len(ids) == 1 else SHUFFLE_BYTES) + 4 * MiB)
        items = []
        for i in ids:
            body = open(self.library.path(i, "body_LZ.bin"), "rb").read()
            bgm = self.library.path(i, "bgm.bcstm")
            items.append((body, open(bgm, "rb").read() if os.path.isfile(bgm) else None))
        if len(ids) == 1:
            ext.write_single(*items[0])
        else:
            ext.write_shuffle(items)
        del metas
        return {"mode": "single" if len(ids) == 1 else "shuffle", "ids": list(ids)}

    def reset(self, req):
        ext = self._writable()
        self._need_space(ext.theme_dir, SHUFFLE_BYTES + 4 * MiB)
        ext.reset()
        return {"mode": "default"}

    def _write(self, ids):
        """ids -> activate, None -> reset (the system is stopped, checked by _writable)."""
        return self.activate({"ids": ids}) if ids is not None else self.reset({})

    def apply(self, req):
        ids, reset, confirm = req.get("ids"), req.get("reset", False), req.get("confirm", False)
        if not isinstance(reset, bool) or not isinstance(confirm, bool) or (ids is None) == (not reset):
            raise _bad("need {ids} or {reset: true}, and optionally {confirm: bool}")
        if ids is not None:
            if not isinstance(ids, list) or not 1 <= len(ids) <= F.SHUFFLE_MAX or len(set(map(str, ids))) != len(ids):
                raise _bad("need {ids: 1..%d theme ids}" % F.SHUFFLE_MAX)
            for i in ids:
                S.valid_id(i)
                self.library.get(i)
        if self.context_fn is None:
            raise _bad("applying now is not available here")
        ctx = self.context_fn()
        what = decide(ctx.get("mode"), bool(ctx.get("game_running")))
        if what == "game_running":
            raise ThemesError("game_running", "Close your game or app first, then apply the theme.")
        if what == "write":
            r = self._write(ids)
            return dict(r, applied=True, restarting=False)
        if not confirm:
            return {"needs_confirm": True, "action": "restart_home", "message": "Apply now? HOME restarts."}
        if self.restart_fn is None:
            raise _bad("applying now is not available here")
        self.pending = {"ids": ids, "at": time.monotonic()}
        try:
            self.restart_fn()
        except Exception:
            self.pending = None
            raise
        return {"restarting": True, "applied": False}

    def apply_pending(self, req):
        """The system is stopped and about to start again: write what apply asked for. Never raises (HOME starts either way); the outcome is in the reply."""
        p, self.pending = self.pending, None
        if p is None or time.monotonic() - p["at"] > PENDING_TTL_S:
            return {"applied": False}
        try:
            self._write(p["ids"])
        except ThemesError as e:
            return {"applied": False, "error": e.code}
        return {"applied": True}

    def remove(self, req):
        tid = req.get("id")
        S.valid_id(tid)
        was = tid in self._active(self.library.list())["ids"]
        self.library.remove(tid)
        return {"removed": tid, "was_active": was}

    def preview(self, req):
        tid = req.get("id")
        S.valid_id(tid)
        if not self.library.get(tid).get("preview"):
            raise ThemesError("not_found", "no preview")
        if not self.transfer_dir:
            raise _bad("no transfer directory on this device")
        os.makedirs(self.transfer_dir, exist_ok=True)
        dest = os.path.join(self.transfer_dir, PREVIEW_NAME)
        try:
            shutil.copyfile(self.library.path(tid, "preview.png"), dest + ".part")
            os.replace(dest + ".part", dest)
        except OSError as e:
            raise S._io(e)
        return {"root": "transfer", "path": PREVIEW_NAME, "size": os.path.getsize(dest)}


def from_profile(profile):
    """ThemesApi from the device profile's `themes` block {azahar, library_dir, transfer_dir?, process?}; the Azahar dir and the transfer dir
    default to the `saves` block's. None without both an Azahar dir and a library dir."""
    p = profile or {}
    t, s = p.get("themes") or {}, p.get("saves") or {}
    azahar = t.get("azahar") or ((s.get("roots") or {}).get("azahar") or {}).get("path")
    if not azahar or not t.get("library_dir"):
        return None
    proc = t.get("process", "azahar")
    return ThemesApi(azahar, t["library_dir"], t.get("transfer_dir") or s.get("transfer_dir"), running_fn=lambda: process_running(proc))
