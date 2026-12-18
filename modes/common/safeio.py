"""Safe file replacement for root writers that work inside folders the emulator user owns (SR-16, docs/security-review.md).

`kiosk` owns the state folders the homes write to, so it can plant anything at the temp name a root writer would use (a link to /etc/..., a folder,
a pipe). A plain `open(tmp, "wb")` as root would write through that link. Here the temp name is removed first (unlink never follows a link), then
created with O_EXCL|O_NOFOLLOW: a name that comes back between the two steps fails the write (OSError) instead of being followed. The mode and owner
of the file being replaced stay (sysbridge runs as root; the emulator must still read and write its file)."""
import os
import stat


def write_atomic(path, data, mode=None, suffix=".eternalos-tmp", tmp=None, owner=None, chown=os.fchown):
    """Replace `path` with `data`: temp file in the same folder, fsync, rename. `mode`: the new file's mode (default: that of the file replaced, else 0644).
    `owner`: (uid, gid) the new file is handed to (the session user, for a root writer in its tree); a refused chown is an error, so root never leaves its own file
    behind. Without it the file replaced keeps its owner, and a new file stays the writer's. Raises OSError and leaves `path` as it was on any failure."""
    tmp = tmp or path + suffix
    old = None
    try:
        old = os.lstat(path)
    except FileNotFoundError:
        pass
    if old is not None and not stat.S_ISREG(old.st_mode):
        raise OSError("not a regular file: " + os.path.basename(path))
    want = mode if mode is not None else stat.S_IMODE(old.st_mode) if old is not None else 0o644
    fd = create_temp(tmp)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), want)
            if owner is not None:
                chown(f.fileno(), owner[0], owner[1])
            elif old is not None:
                try:
                    chown(f.fileno(), old.st_uid, old.st_gid)
                except OSError:
                    pass
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def tree_owner(path):
    """(uid, gid) of the nearest existing folder above `path`: whoever owns the tree a root writer works in. None when that is root (nothing to hand down)."""
    p = os.path.dirname(os.path.abspath(path))
    while not os.path.isdir(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    st = os.stat(p)
    return None if st.st_uid == 0 else (st.st_uid, st.st_gid)


def makedirs_owned(path, owner, chown=os.lchown):
    """`os.makedirs(path, exist_ok=True)` as root, handing each folder it creates to `owner` (uid, gid) so the session user can still write in it. Folders that
    were there stay as they are. `owner` None: plain makedirs."""
    path = os.path.abspath(path)
    missing = []
    p = path
    while not os.path.lexists(p) and os.path.dirname(p) != p:
        missing.append(p); p = os.path.dirname(p)
    os.makedirs(path, exist_ok=True)
    if owner is not None:
        for d in reversed(missing):
            chown(d, owner[0], owner[1])


def read_bounded(path, limit=1 << 20):
    """The bytes of a plain file of at most `limit` bytes, for root reading a file the session user can replace (SR-19). A link is not followed (O_NOFOLLOW),
    a pipe or device is not waited on (O_NONBLOCK, then it must be a regular file) and a file over the limit is refused: OSError for all of them."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            raise OSError("not a regular file: " + os.path.basename(path))
        if st.st_size > limit:
            raise OSError("file too large: " + os.path.basename(path))
        data = f.read(limit + 1)
    if len(data) > limit:
        raise OSError("file too large: " + os.path.basename(path))
    return data


def create_temp(tmp):
    """A new empty file at `tmp` (mode 0600) for a root writer to fill, then rename: what a planted link or file there was is removed first, never followed."""
    try:
        st = os.lstat(tmp)
    except FileNotFoundError:
        st = None
    if st is not None:
        if stat.S_ISDIR(st.st_mode):
            raise OSError("a folder is in the way of the temp file")
        os.unlink(tmp)   # a link is removed itself, never followed
    return os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
