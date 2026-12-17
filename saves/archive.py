"""Export and import of saves as one zip (docs/saves.md). Import is DESTRUCTIVE and is written after tests/unit/test_saves_archive.py.

Zip layout = a backup's: `manifest.json` ({format:1, created, from_version, kind:"export", files:[{file:"<root>/<path>", size, sha256}]})
and one member per file named exactly `<root>/<path>`. Import trusts nothing in the zip: the manifest must parse, every name must be a
plain save path of a known root (no `..`, no absolute path, nothing outside the include globs, no links, no encryption), every member must
match its manifest size and sha256, and nothing may be in the zip that the manifest does not list. All of that is checked before the
current saves are touched, and the current saves are backed up (`before-import`) before the first file is placed."""
import errno
import hashlib
import json
import os
import shutil
import stat
import time
import zipfile
from zlib import error as zlib_error

from . import store
from .errors import SavesError

MAX_MANIFEST = 8 << 20
MiB = 1 << 20


def _add_file(z, arcname, src, t):
    """Streams one file into the zip; returns (size, sha256). A link or a pipe swapped in after the scan is refused (the save folders are the session user's, SR-21)."""
    zi = zipfile.ZipInfo(arcname, date_time=time.gmtime(max(t, 315532800))[:6])
    h, n = hashlib.sha256(), 0
    with store._open_in(src) as fi:
        size = os.fstat(fi.fileno()).st_size
        zi.compress_type, zi.external_attr, zi.file_size = zipfile.ZIP_DEFLATED, 0o644 << 16, size
        with z.open(zi, "w", force_zip64=size >= (1 << 30)) as fo:
            for chunk in iter(lambda: fi.read(MiB), b""):
                fo.write(chunk)
                h.update(chunk)
                n += len(chunk)
    return n, h.hexdigest()


def export_zip(roots, dest, backups_dir=None, backup_id=None, from_version="", now=None):
    """Writes the zip to dest atomically (dest.partial, fsync, rename): an old dest survives any failure. With `backup_id` the zip holds
    that (verified) backup; without, the saves as they are now. {"files", "bytes", "size"}."""
    t = (now or time.time)()
    if backup_id is not None:
        if not backups_dir:
            raise SavesError("bad_request", "no backup directory")
        store.verify_backup(backups_dir, backup_id)
        base = os.path.join(backups_dir, backup_id, "data")
        items = [(e["file"], os.path.join(base, *e["file"].split("/"))) for e in store._load_manifest(os.path.join(backups_dir, backup_id))["files"]]
    else:
        items = [("%s/%s" % (rid, rel), p) for rid, rel, p, _ in store.scan(roots)]
    part = dest + ".partial"
    entries = []
    try:
        with os.fdopen(store.safeio.create_temp(part), "wb") as out, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:   # never through a link planted at the temp name (SR-21)
            for name, src in items:
                try:
                    n, h = _add_file(z, name, src, t)
                except FileNotFoundError:
                    if os.path.exists(src):
                        raise
                    continue
                entries.append({"file": name, "size": n, "sha256": h})
            m = {"format": store.FORMAT, "created": store._iso(t), "from_version": str(from_version), "kind": "export", "files": entries}
            z.writestr("manifest.json", json.dumps(m, indent=1))
        with open(part, "rb") as f:
            store.fsync(f.fileno())
        os.replace(part, dest)
        store._fsync_dir(os.path.dirname(dest))
    except OSError as e:
        _rm(part)
        if e.errno == errno.ENOSPC:
            raise SavesError("no_space", "no room to write the export")
        raise
    except BaseException:
        _rm(part)
        raise
    return {"files": len(entries), "bytes": sum(e["size"] for e in entries), "size": os.path.getsize(dest)}


def _rm(p):
    try:
        os.unlink(p)
    except OSError:
        pass


def _bad(detail):
    return SavesError("bad_archive", detail)


def validate_zip(roots, path, max_bytes=None):
    """Checks the whole zip against its manifest without writing anything. Returns the manifest with each file entry extended by
    `root` and `rel`. `bad_archive` for anything wrong, `not_found` for a missing file, `no_space` above max_bytes (declared total)."""
    if not isinstance(path, str) or not os.path.isfile(path):
        raise SavesError("not_found", "no such file")
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, EOFError, ValueError, NotImplementedError, OverflowError):
        raise _bad("not a zip file")
    with z:
        return _validate(roots, z, max_bytes)


def _validate(roots, z, max_bytes):
    try:
        infos = z.infolist()
        members = {}
        for zi in infos:
            if zi.flag_bits & 0x1:
                raise _bad("encrypted entry")
            mode = (zi.external_attr >> 16) & 0o170000
            if mode and mode not in (stat.S_IFREG, stat.S_IFDIR):
                raise _bad("link or special entry")
            if zi.is_dir():
                if zi.file_size:
                    raise _bad("bad directory entry")
                continue
            if zi.filename in members:
                raise _bad("duplicate entry")
            members[zi.filename] = zi
        mz = members.pop("manifest.json", None)
        if mz is None or mz.file_size > MAX_MANIFEST:
            raise _bad("no manifest")
        with z.open(mz) as f:
            raw = f.read(MAX_MANIFEST + 1)
        try:
            m = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            raise _bad("manifest is not JSON")
        if not isinstance(m, dict) or m.get("format") != store.FORMAT or not isinstance(m.get("files"), list):
            raise _bad("manifest not understood")
        ms, seen, files, total = store._matchers(roots), set(), [], 0
        for e in m["files"]:
            if not (isinstance(e, dict) and isinstance(e.get("file"), str) and isinstance(e.get("size"), int) and not isinstance(e["size"], bool)
                    and e["size"] >= 0 and isinstance(e.get("sha256"), str) and store.SHA_RE.match(e["sha256"])):
                raise _bad("manifest entry malformed")
            try:
                rid, rel = store.split_entry(roots, e["file"], ms)
            except ValueError:
                raise _bad("a path in the archive is not a save path")
            if e["file"] in seen:
                raise _bad("duplicate manifest entry")
            seen.add(e["file"])
            zi = members.get(e["file"])
            if zi is None:
                raise _bad("listed file missing from the archive")
            if zi.file_size != e["size"]:
                raise _bad("size differs from the manifest")
            total += e["size"]
            files.append(dict(e, root=rid, rel=rel))
        if set(members) - seen:
            raise _bad("archive holds files the manifest does not list")
        if max_bytes is not None and total > max_bytes:
            raise SavesError("no_space", "the archive is larger than the room available")
        for e in files:                      # content check: bounded reads, so a member bigger than declared cannot run away
            h, n = hashlib.sha256(), 0
            with z.open(members[e["file"]]) as f:
                for chunk in iter(lambda: f.read(min(MiB, e["size"] + 1 - n)) if n <= e["size"] else b"", b""):
                    n += len(chunk)
                    h.update(chunk)
            if n != e["size"] or h.hexdigest() != e["sha256"]:
                raise _bad("a file does not match its checksum")
        m["files"] = files
        return m
    except (zipfile.BadZipFile, zlib_error, EOFError, OSError, RuntimeError, NotImplementedError, OverflowError) as e:
        if isinstance(e, OSError) and e.errno in (errno.ENOSPC, errno.EIO):
            raise
        raise _bad("damaged archive")


def import_zip(roots, backups_dir, path, from_version="", now=None, free_fn=None):
    """Validates the zip, backs up the current saves (`before-import`), then places the files. Any refusal up to the backup changes
    nothing. Files the zip does not have are left alone. {"imported": n, "safety": backup id or None}."""
    store._check_dirs(roots, backups_dir)
    with store.lock(backups_dir):
        m = validate_zip(roots, path)
        items = [(e["root"], e["rel"]) for e in m["files"]]
        dests = store.plan_dests(roots, items)
        safety = store.make_safety(roots, backups_dir, from_version, "before-import", now, free_fn)
        with zipfile.ZipFile(path) as z:
            for e, dest in zip(m["files"], dests):
                store.place_stream(dest, lambda e=e: z.open(e["file"]), e["size"], e["sha256"])
        store.prune(backups_dir)
        return {"imported": len(items), "files": len(items), "safety": safety}
