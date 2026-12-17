"""Root-scoped file service of the USB bridge. Every path is relative to a named root; nothing outside a root is
reachable: components are validated, then walked one by one with openat-style dir fds and O_NOFOLLOW, so a symlink
anywhere under a root (even one swapped in mid-request) cannot lead out of it. Writes use private staging names
and are renamed on completion, never over an existing file unless the caller says so.

Destructive paths (delete, overwrite) are covered by tests/unit/test_usbbridge_files.py, which was written first."""
import errno
import os
import stat
import uuid
import zlib

from .wire import ERR, ProtocolError

UPLOAD_PREFIX = ".eternalos-upload-"
PRIVATE_PREFIXES = (UPLOAD_PREFIX, ".eternalos-install-")
MAX_NAME, MAX_PATH = 255, 1024
MAX_OPEN_UPLOADS = 4
LIST_PAGE = 128


def _err(code, msg=""):
    return ProtocolError(ERR[code], msg)


def split_path(path, allow_empty=False):
    """Validate a relative path and return its components. BAD_PATH on anything that could leave the root."""
    if not isinstance(path, str):
        raise _err("BAD_PATH", "path must be a string")
    if path == "":
        if allow_empty:
            return []
        raise _err("BAD_PATH", "empty path")
    if len(path.encode("utf-8", "surrogatepass")) > MAX_PATH:
        raise _err("BAD_PATH", "path too long")
    comps = path.split("/")
    for c in comps:
        if c in ("", ".", "..") or "\0" in c or "\\" in c or any(ord(ch) < 32 for ch in c):
            raise _err("BAD_PATH", "bad path component")
        if c.casefold().startswith(PRIVATE_PREFIXES):
            raise _err("BAD_PATH", "reserved path component")
        if len(c.encode("utf-8", "surrogatepass")) > MAX_NAME:
            raise _err("BAD_PATH", "name too long")
    return comps


def _free(path):
    s = os.statvfs(path)
    return s.f_blocks * s.f_frsize, s.f_bavail * s.f_frsize


def _identity(st):
    if st is not None and stat.S_ISREG(st.st_mode) and st.st_nlink == 1:
        return st.st_dev, st.st_ino, st.st_size, st.st_ctime_ns
    return None


class Upload:
    def __init__(self, fd, dirfd, staged, root, comps, size, crc, overwrite, committed, check=None):
        self.fd, self.dirfd, self.staged, self.root, self.comps = fd, dirfd, staged, root, comps
        self.check, self.checked = check, check is None  # checked: the header rules have passed
        self.size, self.crc, self.overwrite, self.committed = size, crc, overwrite, committed

    @property
    def name(self):
        return self.comps[-1]


class FileService:
    def __init__(self, roots, free_fn=None, checks=None, on_change=None):
        """roots: {name: {"path": dir, "readonly": bool}}. Root directories are resolved once, here.
        checks: {root: gamecheck.GameCheck}, content rules for puts into that root (usbbridge/gamecheck.py)."""
        self.checks = checks or {}
        self.on_change = on_change  # on_change(root, path, "put" | "delete") after a file was committed or removed; its errors are ignored
        self.roots = {}
        for n, r in roots.items():
            self.roots[n] = {"path": os.path.realpath(r["path"]), "readonly": bool(r.get("readonly"))}
        self.free_fn = free_fn or _free
        self.uploads, self.next_handle = {}, 1
        self.pending = {}  # (root, path) -> (exclusive staging name, file identity at disconnect)

    # ---- plumbing ----
    def _root(self, root, write=False):
        r = self.roots.get(root) if isinstance(root, str) else None
        if r is None:
            raise _err("BAD_ROOT", "unknown root")
        if write and r["readonly"]:
            raise _err("READONLY", "root is read-only")
        return r

    def _open_dir(self, r, comps, create=False, missing_ok=False):
        """Directory fd for `comps` under the root. Never follows a symlink; with create, makes missing directories."""
        try:
            fd = os.open(r["path"], os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        except FileNotFoundError:
            raise _err("NOT_FOUND", "root directory missing")
        except OSError as e:
            raise _err("IO", e.strerror or "open root")
        try:
            for c in comps:
                try:
                    nfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise _err("NOT_FOUND", "no such directory")
                    try:
                        os.mkdir(c, 0o755, dir_fd=fd)
                        nfd = os.open(c, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=fd)
                    except OSError as e:
                        raise _err("IO", e.strerror or "mkdir")
                except OSError as e:
                    if e.errno in (errno.ELOOP, errno.ENOTDIR):
                        raise _err("BAD_PATH", "path leaves the root or is not a directory")
                    raise _err("IO", e.strerror or "open dir")
                os.close(fd)
                fd = nfd
            return fd
        except BaseException:
            os.close(fd)
            raise

    def _lstat(self, dirfd, name):
        try:
            return os.stat(name, dir_fd=dirfd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError as e:
            raise _err("IO", e.strerror or "stat")

    def _entry(self, name, st):
        if stat.S_ISREG(st.st_mode):
            return {"name": name, "type": "file", "size": st.st_size, "mtime": int(st.st_mtime)}
        if stat.S_ISDIR(st.st_mode):
            return {"name": name, "type": "dir", "size": 0, "mtime": int(st.st_mtime)}
        return None  # symlinks and devices are not exposed

    # ---- read side ----
    def list(self, root, path="", offset=0, limit=LIST_PAGE, missing_ok=False):
        r = self._root(root)
        comps = split_path(path, allow_empty=True)
        try:
            fd = self._open_dir(r, comps)
        except ProtocolError as e:
            if missing_ok and e.code == ERR["NOT_FOUND"]:
                return {"entries": [], "next": None}
            raise
        try:
            names = sorted(n for n in os.listdir(fd) if not n.casefold().startswith(PRIVATE_PREFIXES))
            out, i = [], int(offset)
            limit = max(1, min(int(limit), LIST_PAGE))
            while i < len(names) and len(out) < limit:
                st = self._lstat(fd, names[i])
                e = self._entry(names[i], st) if st else None
                if e:
                    out.append(e)
                i += 1
            return {"entries": out, "next": i if i < len(names) else None}
        finally:
            os.close(fd)

    def stat(self, root, path):
        r = self._root(root)
        comps = split_path(path, allow_empty=True)
        if not comps:
            return {"name": "", "type": "dir", "size": 0, "mtime": 0}
        fd = self._open_dir(r, comps[:-1])
        try:
            st = self._lstat(fd, comps[-1])
            if st is None:
                raise _err("NOT_FOUND", "no such file")
            e = self._entry(comps[-1], st)
            if e is None:
                raise _err("BAD_PATH", "not a regular file or directory")
            return e
        finally:
            os.close(fd)

    def read(self, root, path, offset, length):
        """-> (data, total_size). Empty data at or past the end."""
        r = self._root(root)
        comps = split_path(path)
        dfd = self._open_dir(r, comps[:-1])
        try:
            try:
                fd = os.open(comps[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, dir_fd=dfd)
            except FileNotFoundError:
                raise _err("NOT_FOUND", "no such file")
            except OSError as e:
                if e.errno == errno.ELOOP:
                    raise _err("BAD_PATH", "symlink")
                raise _err("IO", e.strerror or "open")
            try:
                st = os.fstat(fd)
                if stat.S_ISDIR(st.st_mode):
                    raise _err("IS_DIR", "is a directory")
                if not stat.S_ISREG(st.st_mode):
                    raise _err("BAD_PATH", "not a regular file")
                return os.pread(fd, max(0, int(length)), int(offset)), st.st_size
            finally:
                os.close(fd)
        finally:
            os.close(dfd)

    def free(self, root):
        r = self._root(root)
        try:
            total, free = self.free_fn(r["path"])
        except FileNotFoundError:
            raise _err("NOT_FOUND", "root directory missing")
        return {"total": total, "free": free}

    def _changed(self, root, path, kind):
        if self.on_change:
            try:
                self.on_change(root, path, kind)
            except Exception:
                pass

    # ---- delete ----
    def delete(self, root, path):
        """One regular file. Directories, symlinks and anything outside the root are refused and left alone."""
        r = self._root(root, write=True)
        comps = split_path(path)
        dfd = self._open_dir(r, comps[:-1])
        try:
            st = self._lstat(dfd, comps[-1])
            if st is None:
                raise _err("NOT_FOUND", "no such file")
            if stat.S_ISDIR(st.st_mode):
                raise _err("IS_DIR", "is a directory")
            if not stat.S_ISREG(st.st_mode):
                raise _err("BAD_PATH", "not a regular file")
            try:
                os.unlink(comps[-1], dir_fd=dfd)
            except OSError as e:
                raise _err("IO", e.strerror or "unlink")
        finally:
            os.close(dfd)
        self._changed(root, path, "delete")

    # ---- put ----
    def put_begin(self, root, path, size, crc, overwrite=False, resume=False):
        """-> (handle, committed). Reopen only a staging file this service created and still recognizes."""
        r = self._root(root, write=True)
        comps = split_path(path)
        if not (isinstance(size, int) and size >= 0):
            raise _err("BAD_REQUEST", "bad size")
        chk = self.checks.get(root)
        if chk:
            chk.name(comps, size)
        key = (root, path)
        for old, u in list(self.uploads.items()):  # a client that died without a disconnect: its handle is stale
            if u.root == root and u.comps == comps:
                self._park(old, u)
        if len(self.uploads) >= MAX_OPEN_UPLOADS:
            raise _err("BAD_STATE", "too many uploads in flight")
        dfd = self._open_dir(r, comps[:-1], create=True)
        fd = None
        try:
            st = self._lstat(dfd, comps[-1])
            if st is not None:
                if stat.S_ISDIR(st.st_mode):
                    raise _err("IS_DIR", "is a directory")
                if not stat.S_ISREG(st.st_mode):
                    raise _err("BAD_PATH", "not a regular file")
                if not overwrite:
                    raise _err("EXISTS", "file exists")
            pending = self.pending.get(key)
            have = 0
            flags = os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
            if pending:
                staged, identity = pending
                if _identity(self._lstat(dfd, staged)) == identity:
                    try:
                        fd = os.open(staged, flags, dir_fd=dfd)
                    except OSError as e:
                        if e.errno not in (errno.ENOENT, errno.ELOOP, errno.EISDIR):
                            raise _err("IO", e.strerror or "open staging file")
                    if fd is not None and _identity(os.fstat(fd)) != identity:
                        os.close(fd)
                        fd = None
                if fd is None:
                    self.pending.pop(key)
                elif resume and identity[2] <= size:
                    have = identity[2]
            try:
                _total, free = self.free_fn(r["path"])
            except OSError:
                free = None
            if free is not None and size - have > free:
                raise chk.no_space() if chk else _err("NO_SPACE", "not enough free space")
            try:
                if fd is None:
                    staged = UPLOAD_PREFIX + uuid.uuid4().hex
                    fd = os.open(staged, flags | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=dfd)
                elif not have:
                    os.ftruncate(fd, 0)
            except OSError as e:
                raise _err("NO_SPACE" if e.errno == errno.ENOSPC else "IO", e.strerror or "open staging file")
        except BaseException:
            if fd is not None:
                os.close(fd)
            os.close(dfd)
            raise
        self.pending.pop(key, None)
        h = self.next_handle
        self.next_handle += 1
        u = self.uploads[h] = Upload(fd, dfd, staged, root, comps, size, crc & 0xFFFFFFFF, bool(overwrite), have, chk)
        if chk:
            self._gate(h, u, final=False)
        return h, have

    def _gate(self, h, u, final):
        """Run the content rules on the leading bytes held so far; a refusal discards the upload."""
        if u.checked and not final:
            return
        try:
            extra = (u.comps,) if getattr(u.check, "wants_path", False) else ()   # a check that needs the slot (usbbridge/artcheck.py)
            if u.check.header(u.comps[-1].rsplit(".", 1)[-1] if "." in u.comps[-1] else "", lambda o, n: os.pread(u.fd, n, o), u.size, *extra) is None:
                u.checked = True
            elif final:  # the whole file is here and the rules still want more bytes
                from .gamecheck import Refusal
                raise Refusal("mismatch")
        except ProtocolError:
            self._discard(h, u)
            raise

    def _up(self, h):
        u = self.uploads.get(h)
        if u is None:
            raise _err("BAD_STATE", "no such upload")
        return u

    def put_chunk(self, h, offset, data):
        u = self._up(h)
        if offset > u.committed:
            raise ProtocolError(ERR["GAP"], "gap", u.committed)
        if offset + len(data) > u.size:
            raise _err("TOO_BIG", "past the declared size")
        if offset + len(data) <= u.committed:
            return u.committed  # a resend of data already held
        data = memoryview(data)[u.committed - offset:]
        written = 0
        try:
            while written < len(data):
                n = os.pwrite(u.fd, data[written:], u.committed + written)
                if n == 0:
                    raise _err("IO", "short write")
                written += n
        except OSError as e:
            raise _err("NO_SPACE" if e.errno == errno.ENOSPC else "IO", e.strerror or "write")
        u.committed += written
        if not u.checked:
            self._gate(h, u, final=False)
        return u.committed

    def put_end(self, h):
        u = self._up(h)
        if u.committed != u.size:
            raise _err("BAD_STATE", "upload incomplete")
        if u.check:
            self._gate(h, u, final=True)
        os.fsync(u.fd)
        crc, off = 0, 0
        while off < u.size:
            b = os.pread(u.fd, 1 << 20, off)
            if not b:
                break
            crc, off = zlib.crc32(b, crc), off + len(b)
        if crc & 0xFFFFFFFF != u.crc or off != u.size or os.fstat(u.fd).st_size != u.size:
            self._discard(h, u)
            raise _err("VERIFY", "checksum mismatch; upload discarded")
        try:
            st = self._lstat(u.dirfd, u.name)
            if st is not None and (not u.overwrite or not stat.S_ISREG(st.st_mode)):
                raise _err("EXISTS", "file exists")
            if self._owned(u) is None:
                self._drop(h)
                raise _err("BAD_STATE", "staging file changed")
            os.rename(u.staged, u.name, src_dir_fd=u.dirfd, dst_dir_fd=u.dirfd)
            try:
                os.fsync(u.dirfd)
            except OSError:
                pass
        except OSError as e:
            raise _err("IO", e.strerror or "rename")
        self._drop(h)
        self._changed(u.root, "/".join(u.comps), "put")
        return {"size": u.size}

    def _owned(self, u):
        identity = _identity(os.fstat(u.fd))
        return identity if identity and _identity(self._lstat(u.dirfd, u.staged)) == identity else None

    def _discard(self, h, u):
        try:
            if self._owned(u) is not None:
                os.unlink(u.staged, dir_fd=u.dirfd)
        except (OSError, ProtocolError):
            pass
        finally:
            self._drop(h)

    def _park(self, h, u):
        try:
            identity = self._owned(u)
            if identity is not None:
                self.pending[(u.root, "/".join(u.comps))] = (u.staged, identity)
        except (OSError, ProtocolError):
            pass
        finally:
            self._drop(h)

    def _drop(self, h):
        u = self.uploads.pop(h, None)
        if u:
            for fd in (u.fd, u.dirfd):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def abandon_all(self):
        """The host went away: close every upload and remember the staging files it can resume."""
        for h, u in list(self.uploads.items()):
            self._park(h, u)
