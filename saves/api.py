"""saves.* commands: one layer for sysbridge (settings app, update flow) and the USB bridge (Connect). docs/saves.md.

  saves.list                  {backups:[{id, created, version, kind, files, bytes}], count, summary}   summary = numbered lines, newest first
  saves.backup                back up now: {status, id?, files?, message}
  saves.restore {number|id}   number 1 = the newest listed; keeps the current saves in a before-restore backup first
  saves.export  {id?}         zip of the current saves (or of backup `id`) in the transfer dir: {root, path, size, files}
  saves.import  {path?}       a zip in the transfer dir (default saves-import.zip; put there through the USB bridge or by hand on the card):
                              validated, current saves backed up, placed
`backup_for_update(version)` is the update flow's hook (sysbridge/update_bridge.py): it never raises for 'no room', it says so."""
import json
import os
import re
import time

from . import archive, store
from .errors import SavesError

EXPORT_NAME = "saves-export.zip"
IMPORT_NAME = "saves-import.zip"
IMPORT_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\.zip$")
MiB = 1 << 20


def fmt_size(n):
    return "%d B" % n if n < 1024 else "%.1f KB" % (n / 1024) if n < MiB else "%.1f MB" % (n / MiB)


class SavesApi:
    def __init__(self, roots, backups_dir, transfer_dir=None, version_fn=lambda: "dev", free_fn=None, now=None):
        self.roots, self.backups_dir, self.transfer_dir = roots, backups_dir, transfer_dir
        self.version_fn, self.free_fn, self.now = version_fn, free_fn, now

    # ---- the update flow ---------------------------------------------------------------------------------------
    def backup_for_update(self, version):
        """store.snapshot's result; a 'skipped' one also carries free_mb (what to free, rounded up, at least 1)."""
        r = store.snapshot(self.roots, self.backups_dir, version, now=self.now, free_fn=self.free_fn)
        if r["status"] == "skipped":
            r["free_mb"] = max(1, -(-(r["need_bytes"] - r["free_bytes"]) // MiB))
        return r

    # ---- commands ----------------------------------------------------------------------------------------------
    def handle(self, cmd, req):
        if cmd == "saves.list":
            return self.list()
        if cmd == "saves.backup":
            return self.backup()
        if cmd == "saves.restore":
            return self.restore(req)
        if cmd == "saves.export":
            return self.export(req)
        if cmd == "saves.import":
            return self.import_(req)
        raise SavesError("bad_request", "unknown command")

    def list(self):
        bs = store.list_backups(self.backups_dir)
        lines = []
        for i, b in enumerate(bs, 1):
            when = b["created"].replace("T", " ")[:16] if b["created"] else "?"
            what = b["version"] if b["kind"] == "update" else "before " + b["kind"].split("-")[1]
            lines.append("%d  %s  %s  %s" % (i, when, what, fmt_size(b["bytes"])))
        return {"backups": bs, "count": len(bs), "summary": "\n".join(lines) or "No backups yet."}

    def backup(self):
        r = self.backup_for_update(self.version_fn())
        if r["status"] == "skipped":
            raise SavesError("no_space", "Free up %d MB so saves can be backed up first." % r["free_mb"])
        r["message"] = "No saves to back up yet." if r["status"] == "empty" else "Backed up %d files (%s)." % (r["files"], fmt_size(r["bytes"]))
        return r

    def _resolve(self, req):
        if isinstance(req.get("id"), str):
            return req["id"]
        n = req.get("number")
        if isinstance(n, int) and not isinstance(n, bool):
            n = str(n)
        if not isinstance(n, str) or not re.fullmatch(r"[0-9]{1,3}", n.strip()):
            raise SavesError("bad_request", "which backup? (a number from the list)")
        bs = store.list_backups(self.backups_dir)
        i = int(n.strip())
        if not 1 <= i <= len(bs):
            raise SavesError("not_found", "no backup number %d" % i)
        return bs[i - 1]["id"]

    def restore(self, req):
        r = store.restore(self.roots, self.backups_dir, self._resolve(req), self.version_fn(), now=self.now, free_fn=self.free_fn)
        r["message"] = "Restored %d files. The saves from before are kept in a backup." % r["restored"]
        return r

    def _transfer(self):
        if not self.transfer_dir:
            raise SavesError("bad_request", "no transfer directory on this device")
        os.makedirs(self.transfer_dir, exist_ok=True)
        return self.transfer_dir

    def export(self, req):
        dest = os.path.join(self._transfer(), EXPORT_NAME)
        bid = self._resolve(req) if ("id" in req or "number" in req) else None
        r = archive.export_zip(self.roots, dest, self.backups_dir, bid, self.version_fn(), self.now)
        return {"root": "transfer", "path": EXPORT_NAME, "size": r["size"], "files": r["files"],
                "message": "Saved %d files to transfer/%s on the card." % (r["files"], EXPORT_NAME)}

    def import_(self, req):
        name = req.get("path", IMPORT_NAME)         # the settings app has no file picker: it takes the one file name the card page documents
        if not isinstance(name, str) or not IMPORT_RE.match(name):
            raise SavesError("bad_request", "bad file name")
        path = os.path.join(self._transfer(), name)
        if os.path.islink(path) or not os.path.isfile(path):
            raise SavesError("not_found", "no such file")
        try:
            r = archive.import_zip(self.roots, self.backups_dir, path, self.version_fn(), self.now, self.free_fn)
        except SavesError as e:
            if e.code == "bad_archive":          # will never become valid: do not leave it lying around
                _rm(path)
            raise
        _rm(path)
        r["message"] = "Imported %d files. The saves from before are kept in a backup." % r["imported"]
        return r


def _rm(p):
    try:
        os.unlink(p)
    except OSError:
        pass


def release_version(ota_path="/etc/eternalos/ota.json"):
    """The running version, for a backup's name: ota.json's "release" is the path of the release file (or the dict itself).
    Anything unreadable gives "unknown" (a backup is still made)."""
    try:
        rel = json.load(open(ota_path)).get("release")
        if isinstance(rel, str):
            rel = json.load(open(rel))
        v = rel.get("version") if isinstance(rel, dict) else None
        return v if isinstance(v, str) and v else "unknown"
    except (OSError, ValueError, AttributeError):
        return "unknown"


def from_profile(profile, version_fn=lambda: "dev"):
    """SavesApi from the device profile's `saves` block {backups_dir, transfer_dir, roots:{id:{path, include}}}, or None."""
    s = (profile or {}).get("saves") or {}
    if not s.get("backups_dir") or not s.get("roots"):
        return None
    return SavesApi(s["roots"], s["backups_dir"], s.get("transfer_dir"), version_fn)
