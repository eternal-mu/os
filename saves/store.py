"""Save backups: snapshot, list, verify, prune, restore. DESTRUCTIVE code (prune deletes backups, restore overwrites saves): written
after tests/unit/test_saves.py, which pins every fail-safe path. docs/saves.md.

A backup is a directory in `backups_dir` named `<UTC time>-<from version>` (`20261216T123000Z-0.3.1`; safety copies are named
`<time>-before-restore` / `<time>-before-import`):
    manifest.json   {format:1, created, from_version, kind, files:[{file:"<root>/<relative path>", size, sha256}]}
    data/<root>/<relative path>   the copied files
It is built in `<name>.partial`, every file re-read and hashed, fsynced, and only then renamed into place. Leftover `.partial`
directories (power loss) are never listed or restored and are removed after the next complete backup.

`roots` is {root id: {"path": directory, "include": [glob, ...]}}; `*` matches within one path component, `**` across components.
Only files matching an include glob are ever read, copied, overwritten or listed: games, BIOS, firmware and states are not saves."""
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import time

from .errors import SavesError

try:
    import safeio
except ImportError:   # modes/common is beside this package (/opt/eternalos/modes, or the repo)
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modes", "common"))
    import safeio

KEEP = 5            # update backups kept (the newest)
KEEP_SAFETY = 3     # before-restore / before-import copies kept (the newest), counted apart so they never push update backups out
FORMAT = 1
SAFETY = ("before-restore", "before-import")
ID_RE = re.compile(r"^(\d{8}T\d{6}Z)-(?!.*\.partial$)(before-restore|before-import|[A-Za-z0-9._+]+)$")
PARTIAL_RE = re.compile(r"^\d{8}T\d{6}Z-[A-Za-z0-9._+-]+\.partial$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
MiB = 1 << 20
SYNC = True         # fsync everything that must survive a power cut; only the unit tests switch it off (a loaded disk fsyncs in ~0.5 s)


def fsync(fd):
    if SYNC:
        os.fsync(fd)


# ---- paths -------------------------------------------------------------------------------------------------------
def safe_rel(rel):
    """True for a relative path of plain components: no '', '.', '..', backslash, NUL or control characters, not absolute."""
    if not isinstance(rel, str) or not rel or rel.startswith("/") or "\\" in rel:
        return False
    return all(c not in ("", ".", "..") and not any(ord(ch) < 32 for ch in c) for c in rel.split("/"))


def _glob_re(pat):
    out = []
    for i, part in enumerate(pat.split("**")):
        if i:
            out.append(".*")
        out.append("[^/]*".join(re.escape(p) for p in part.split("*")))
    return re.compile("^" + "".join(out) + "$")


def _matchers(roots):
    return {rid: [_glob_re(g) for g in (r.get("include") or [])] for rid, r in roots.items()}


ROOT_ALIASES = {"eternalos-saves": "saves"}   # old root id -> current one: pre-release exports and on-card backups carry the old name; nothing writes it any more


def split_entry(roots, name, matchers=None):
    """'<root>/<relative path>' -> (root id, relative path). ValueError unless the root exists, the path is plain and it names a save
    file (matches the root's include globs): the one gate for every name that comes from a manifest or a zip."""
    if not isinstance(name, str) or "/" not in name:
        raise ValueError("bad name")
    rid, rel = name.split("/", 1)
    rid = ROOT_ALIASES.get(rid, rid) if rid not in roots else rid
    if rid not in roots or not safe_rel(rel):
        raise ValueError("bad name")
    ms = (matchers or _matchers(roots))[rid]
    if not any(m.match(rel) for m in ms):
        raise ValueError("not a save path")
    return rid, rel


def safe_dest(root_path, rel):
    """Absolute destination for `rel` under the root, refusing a symlink anywhere below the root (a link could lead out of it)."""
    if not safe_rel(rel):
        raise SavesError("bad_request", "bad path")
    cur = root_path
    comps = rel.split("/")
    for i, c in enumerate(comps):
        cur = os.path.join(cur, c)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            break
        if stat.S_ISLNK(st.st_mode):
            raise SavesError("bad_request", "a link in the way")
        if i < len(comps) - 1 and not stat.S_ISDIR(st.st_mode):
            raise SavesError("bad_request", "not a directory")
        if i == len(comps) - 1 and stat.S_ISDIR(st.st_mode):
            raise SavesError("bad_request", "a directory in the way")
    return os.path.join(root_path, *comps)


def _check_dirs(roots, backups_dir):
    if not isinstance(backups_dir, str) or not backups_dir or os.path.realpath(backups_dir) == "/":
        raise SavesError("bad_request", "no backup directory")
    b = os.path.realpath(backups_dir)
    for r in roots.values():
        p = os.path.realpath(r["path"])
        if b == p or b.startswith(p + os.sep) or p.startswith(b + os.sep):
            raise SavesError("bad_request", "backup directory overlaps the saves")


def _free(path):
    while path and not os.path.exists(path):
        path = os.path.dirname(path)
    st = os.statvfs(path or "/")
    return st.f_bavail * st.f_frsize


def _fsync_dir(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        return
    try:
        fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


@contextlib.contextmanager
def lock(backups_dir):
    """One backup/restore/import at a time across processes (sysbridge and the USB daemon): non-blocking, `busy` otherwise."""
    os.makedirs(backups_dir, exist_ok=True)
    fd = os.open(os.path.join(backups_dir, ".lock"), os.O_CREAT | os.O_RDWR | os.O_CLOEXEC, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SavesError("busy", "another save operation is running")
        yield
    finally:
        os.close(fd)


# ---- scanning and copying ----------------------------------------------------------------------------------------
def scan(roots):
    """[(root id, relative path, absolute path, size)] of every save file, sorted. Missing roots are empty; links are skipped."""
    out = []
    ms = _matchers(roots)
    for rid in sorted(roots):
        base = roots[rid]["path"]
        if not os.path.isdir(base):
            continue
        for d, dirs, files in os.walk(base, followlinks=False):
            dirs.sort()
            for f in sorted(files):
                p = os.path.join(d, f)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode):
                    continue
                rel = os.path.relpath(p, base).replace(os.sep, "/")
                if safe_rel(rel) and any(m.match(rel) for m in ms[rid]):
                    out.append((rid, rel, p, st.st_size))
    return out


def _open_in(path):
    """Read a save for root: a link is not followed and only a regular file is opened (the save folders belong to the session user; SR-21)."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise OSError("not a regular file")
    return os.fdopen(fd, "rb")


def _open_out(path):
    """Write a temp file for root: never through a link (O_NOFOLLOW), created by the caller's `safeio.create_temp` first."""
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o666), "wb")


def copy_file(src, dst):
    """Copy src to dst (fsynced); returns (size, sha256 of the bytes copied)."""
    h, n = hashlib.sha256(), 0
    with _open_in(src) as fi, _open_out(dst) as fo:
        for chunk in iter(lambda: fi.read(MiB), b""):
            fo.write(chunk)
            h.update(chunk)
            n += len(chunk)
        fo.flush()
        fsync(fo.fileno())
    return n, h.hexdigest()


def _hash_file(path):
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(MiB), b""):
            h.update(chunk)
            n += len(chunk)
    return n, h.hexdigest()


def sanitize_version(v):
    v = re.sub(r"[^A-Za-z0-9._+]", "_", str(v or "")).strip("_") or "unknown"
    return re.sub(r"\.partial$", "_partial", v[:40])


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


# ---- manifests ---------------------------------------------------------------------------------------------------
def _load_manifest(d):
    try:
        with open(os.path.join(d, "manifest.json"), "rb") as f:
            m = json.loads(f.read(16 << 20).decode("utf-8"))
        ok = isinstance(m, dict) and m.get("format") == FORMAT and isinstance(m.get("files"), list)
        if ok:
            seen = set()
            for e in m["files"]:
                if not (isinstance(e, dict) and isinstance(e.get("file"), str) and isinstance(e.get("size"), int)
                        and not isinstance(e["size"], bool) and e["size"] >= 0 and isinstance(e.get("sha256"), str)
                        and SHA_RE.match(e["sha256"]) and e["file"] not in seen and safe_rel(e["file"])):
                    ok = False
                    break
                seen.add(e["file"])
    except (OSError, ValueError, UnicodeDecodeError):
        raise SavesError("damaged", "manifest unreadable")
    if not ok:
        raise SavesError("damaged", "manifest invalid")
    return m


def _check_id(backups_dir, backup_id):
    if not isinstance(backup_id, str) or not backup_id:
        raise SavesError("bad_request", "no backup id")
    if not ID_RE.match(backup_id):
        raise SavesError("not_found", "no such backup")
    d = os.path.join(backups_dir, backup_id)
    if os.path.islink(d) or not os.path.isdir(d):
        raise SavesError("not_found", "no such backup")
    return d


def _verify_dir(d, m):
    for e in m["files"]:
        p = os.path.join(d, "data", *e["file"].split("/"))
        try:
            if not stat.S_ISREG(os.lstat(p).st_mode):
                raise SavesError("damaged", "not a file")
            n, h = _hash_file(p)
        except OSError:
            raise SavesError("damaged", "file missing or unreadable")
        if n != e["size"] or h != e["sha256"]:
            raise SavesError("damaged", "checksum mismatch")


def verify_backup(backups_dir, backup_id):
    """Re-reads every file against the manifest. Returns the manifest or raises `damaged` / `not_found`."""
    d = _check_id(backups_dir, backup_id)
    m = _load_manifest(d)
    _verify_dir(d, m)
    return m


def list_backups(backups_dir):
    """Complete, readable backups, newest first: [{id, created, version, kind, files, bytes}]. Partial or damaged ones are not listed."""
    if not isinstance(backups_dir, str) or not os.path.isdir(backups_dir):
        return []
    out = []
    for name in os.listdir(backups_dir):
        mt = ID_RE.match(name)
        d = os.path.join(backups_dir, name)
        if not mt or os.path.islink(d) or not os.path.isdir(d):
            continue
        try:
            m = _load_manifest(d)
        except SavesError:
            continue
        kind = mt.group(2) if mt.group(2) in SAFETY else "update"
        out.append({"id": name, "created": m.get("created") or "", "version": str(m.get("from_version", "")), "kind": kind,
                    "files": len(m["files"]), "bytes": sum(e["size"] for e in m["files"])})
    out.sort(key=lambda b: b["id"], reverse=True)
    return out


def _clean_partials(backups_dir):
    for name in os.listdir(backups_dir):
        d = os.path.join(backups_dir, name)
        if PARTIAL_RE.match(name) and os.path.isdir(d) and not os.path.islink(d):
            shutil.rmtree(d, ignore_errors=True)


def prune(backups_dir, keep=KEEP, keep_safety=KEEP_SAFETY, protect=()):
    """Deletes complete, readable backups beyond the newest `keep` (update) / `keep_safety` (safety copies). Never touches anything
    else: not partial or damaged directories, not foreign files, not `protect`ed ids. Returns the deleted ids."""
    if not isinstance(backups_dir, str) or not backups_dir or os.path.realpath(backups_dir) == "/":
        raise SavesError("bad_request", "no backup directory")
    if not os.path.isdir(backups_dir) or keep < 1 or keep_safety < 1:
        return []
    deleted, bs = [], list_backups(backups_dir)
    for kinds, n in ((("update",), keep), (SAFETY, keep_safety)):
        for b in [b for b in bs if b["kind"] in kinds][n:]:
            if b["id"] in protect:
                continue
            d = os.path.join(backups_dir, b["id"])
            gone = d + ".partial"
            try:
                os.rename(d, gone)          # atomic: a half-deleted backup is never listed, and the leftover is cleaned later
            except OSError:
                continue
            shutil.rmtree(gone, ignore_errors=True)
            deleted.append(b["id"])
    return deleted


# ---- snapshot ----------------------------------------------------------------------------------------------------
def _new_id(backups_dir, t, tag):
    while True:
        bid = "%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(t)), tag)
        if not os.path.exists(os.path.join(backups_dir, bid)) and not os.path.exists(os.path.join(backups_dir, bid + ".partial")):
            return bid
        t += 1


def _skipped(need, free):
    return {"status": "skipped", "reason": "no_space", "need_bytes": need, "free_bytes": free}


def snapshot_locked(roots, backups_dir, from_version, label=None, now=None, free_fn=None, keep=KEEP, do_prune=True, protect=()):
    files = scan(roots)
    if not files:
        return {"status": "empty"}
    total = sum(f[3] for f in files)
    need = 2 * total
    free = (free_fn or _free)(backups_dir)
    if free < need:
        return _skipped(need, free)
    t = (now or time.time)()
    bid = _new_id(backups_dir, t, label or sanitize_version(from_version))
    part = os.path.join(backups_dir, bid + ".partial")
    entries = []
    try:
        for rid, rel, src, _ in files:
            dst = os.path.join(part, "data", rid, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                n, h = copy_file(src, dst)
            except FileNotFoundError:
                if os.path.exists(src):
                    raise
                continue                    # a save deleted while we copied: nothing to back up
            entries.append({"file": "%s/%s" % (rid, rel), "size": n, "sha256": h})
        m = {"format": FORMAT, "created": _iso(t), "from_version": str(from_version), "kind": label or "update", "files": entries}
        with open(os.path.join(part, "manifest.json"), "w") as f:
            json.dump(m, f, indent=1)
            f.flush()
            fsync(f.fileno())
        _verify_dir(part, m)                # re-read everything from the copy before it counts
        for d, _, _ in os.walk(part):
            _fsync_dir(d)
    except OSError as e:
        shutil.rmtree(part, ignore_errors=True)
        if e.errno == errno.ENOSPC:
            return _skipped(need, _free(backups_dir))
        raise
    except Exception:
        shutil.rmtree(part, ignore_errors=True)
        raise
    final = os.path.join(backups_dir, bid)
    os.rename(part, final)
    _fsync_dir(backups_dir)
    _clean_partials(backups_dir)
    if do_prune:
        prune(backups_dir, keep=keep, protect=protect)
    return {"status": "created", "id": bid, "files": len(entries), "bytes": sum(e["size"] for e in entries)}


def snapshot(roots, backups_dir, from_version, label=None, now=None, free_fn=None, keep=KEEP):
    """Backs up every save into a new backup. {"status": "created", id, files, bytes} | {"status": "empty"} (no saves: nothing made,
    nothing pruned) | {"status": "skipped", "reason": "no_space", need_bytes, free_bytes} (free space below 2x the saves: nothing made,
    nothing pruned). Prunes only after the new backup is complete and verified."""
    _check_dirs(roots, backups_dir)
    with lock(backups_dir):
        return snapshot_locked(roots, backups_dir, from_version, label, now, free_fn, keep)


# ---- placing files (restore and import) --------------------------------------------------------------------------
def plan_dests(roots, items):
    """items: [(root id, relative path)] -> absolute destinations, every one checked (no links, no escapes) before anything is written."""
    return [safe_dest(roots[rid]["path"], rel) for rid, rel in items]


def _write_atomic(dest, size, sha256, write):
    """`write(tmp)` -> (bytes written, sha256 hex) into dest.restoring; checked against size and sha256, then renamed over dest. A
    leftover `.restoring` (power loss) is overwritten by the next attempt and never mistaken for a save."""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tmp = dest + ".restoring"
    try:
        os.close(safeio.create_temp(tmp))   # what a planted link, file or pipe at the temp name was is removed, never followed
        n, h = write(tmp)
        if n != size or h != sha256:
            raise SavesError("damaged", "checksum mismatch")
        os.replace(tmp, dest)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    _fsync_dir(os.path.dirname(dest))


def place_file(dest, src, size, sha256):
    _write_atomic(dest, size, sha256, lambda tmp: copy_file(src, tmp))


def place_stream(dest, opener, size, sha256):
    """Like place_file for a stream (a zip member): reads at most size+1 bytes, so a lying archive cannot fill the disk."""
    def write(tmp):
        h, n = hashlib.sha256(), 0
        with opener() as fi, _open_out(tmp) as fo:
            for chunk in iter(lambda: fi.read(min(MiB, size + 1 - n)) if n <= size else b"", b""):
                n += len(chunk)
                if n > size:
                    break
                fo.write(chunk)
                h.update(chunk)
            fo.flush()
            fsync(fo.fileno())
        return n, h.hexdigest()
    _write_atomic(dest, size, sha256, write)


def make_safety(roots, backups_dir, from_version, label, now, free_fn):
    """The 'keep the newer data' step: a verified copy of the current saves before restore/import touches them. None when there
    are no saves yet; `no_space` when it cannot be made (the caller then refuses to go on)."""
    r = snapshot_locked(roots, backups_dir, from_version, label=label, now=now, free_fn=free_fn, do_prune=False)
    if r["status"] == "skipped":
        raise SavesError("no_space", "not enough space to keep the current saves first")
    return r.get("id")


def restore(roots, backups_dir, backup_id, from_version="", now=None, free_fn=None):
    """Puts a backup's files back over the saves. Order: verify the backup -> check every destination -> keep the current saves in a
    `before-restore` backup -> place files one by one (each atomic). Files the backup does not have are left alone. Any refusal before
    the third step changes nothing. {"restored": n, "safety": id or None}."""
    _check_dirs(roots, backups_dir)
    with lock(backups_dir):
        d = _check_id(backups_dir, backup_id)
        m = _load_manifest(d)
        ms = _matchers(roots)
        items = []
        for e in m["files"]:
            try:
                items.append(split_entry(roots, e["file"], ms))
            except ValueError:
                raise SavesError("damaged", "backup lists a path that is not a save")
        _verify_dir(d, m)
        dests = plan_dests(roots, items)
        safety = make_safety(roots, backups_dir, from_version, "before-restore", now, free_fn)
        for dest, e in zip(dests, m["files"]):
            src = os.path.join(d, "data", *e["file"].split("/"))   # the backup's own name for the file (an old backup may say eternalos-saves)
            place_file(dest, src, e["size"], e["sha256"])
        prune(backups_dir, protect=(backup_id,))
        return {"restored": len(items), "safety": safety}
