"""Safe file replacement for root writers that work inside folders the emulator user owns (SR-16, docs/security-review.md).

`kiosk` owns the state folders the homes write to, so it can plant anything at the temp name a root writer would use (a link to /etc/..., a folder,
a pipe). A plain `open(tmp, "wb")` as root would write through that link. Here the temp name is removed first (unlink never follows a link), then
created with O_EXCL|O_NOFOLLOW: a name that comes back between the two steps fails the write (OSError) instead of being followed. The mode and owner
of the file being replaced stay (sysbridge runs as root; the emulator must still read and write its file)."""
import os
import stat


def write_atomic(path, data, mode=None, suffix=".eternalos-tmp"):
    """Replace `path` with `data`: temp file in the same folder, fsync, rename. `mode`: the new file's mode (default: that of the file replaced, else 0644).
    Raises OSError and leaves `path` as it was on any failure."""
    tmp = path + suffix
    old = None
    try:
        old = os.lstat(path)
    except FileNotFoundError:
        pass
    if old is not None and not stat.S_ISREG(old.st_mode):
        raise OSError("not a regular file: " + os.path.basename(path))
    want = mode if mode is not None else stat.S_IMODE(old.st_mode) if old is not None else 0o644
    try:
        st = os.lstat(tmp)
    except FileNotFoundError:
        st = None
    if st is not None:
        if stat.S_ISDIR(st.st_mode):
            raise OSError("a folder is in the way of the temp file")
        os.unlink(tmp)   # a link is removed itself, never followed
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fchmod(f.fileno(), want)
            if old is not None:
                try:
                    os.fchown(f.fileno(), old.st_uid, old.st_gid)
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
