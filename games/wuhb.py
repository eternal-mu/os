"""Reader for .wuhb, the Other homebrew bundle (devkitPro wut's wuhbtool, what Aroma and Other load): a RomFS-style container, the 0x50-byte header
("WUHB", the rest big-endian) naming a directory table, a file table and the file data. A bundle from outside is untrusted: every offset is checked against
the file, the lists are walked with a visited set and a depth and entry limit (a loop or a flood is refused), and a name that is empty, "." or "..",
or holds a slash, backslash, control character or invalid UTF-8 refuses the whole bundle, so no path built from the names can leave its folder.
Hash tables are not used (the lists are walked). Layout of what a bundle holds: code/root.rpx, content/..., meta/{meta.ini,iconTex.tga,...}.
Tests: tests/unit/test_games_wuhb.py (bundles built by tests/unit/wuhb_fixture.py)."""
import hashlib
import os
import struct

MAGIC, HEADER = b"WUHB", 0x50
EMPTY = 0xFFFFFFFF
MAX_ENTRIES, MAX_DEPTH, MAX_NAME, MAX_TABLE, MAX_READ = 20000, 32, 255, 8 << 20, 16 << 20


class WuhbError(Exception):
    pass


def is_wuhb(path):
    """True for a regular, non-symlink file with the bundle's magic and header size."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        with open(path, "rb") as f:
            h = f.read(8)
    except OSError:
        return False
    return len(h) == 8 and h[:4] == MAGIC and struct.unpack(">I", h[4:])[0] == HEADER


def _name(raw):
    try:
        n = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise WuhbError("name is not UTF-8")
    if not n or n in (".", "..") or "/" in n or "\\" in n or any(ord(c) < 0x20 or ord(c) == 0x7F for c in n):
        raise WuhbError("unsafe name")
    return n


class Bundle:
    """`files` {relative path: (absolute offset, size)}, every one lying fully inside the file. Raises WuhbError for anything malformed or truncated."""

    def __init__(self, path):
        self.path = path
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                raise WuhbError("not a regular file")
            self.size = os.path.getsize(path)
            with open(path, "rb") as f:
                head = f.read(HEADER)
                if len(head) < HEADER or head[:4] != MAGIC:
                    raise WuhbError("not a bundle")
                hs, dhto, dhts, dto, dts, fhto, fhts, fto, fts, pof = struct.unpack(">I9Q", head[4:])
                if hs != HEADER:
                    raise WuhbError("header size")
                for o, s in ((dhto, dhts), (dto, dts), (fhto, fhts), (fto, fts)):
                    if o < HEADER or o > self.size or s > self.size - o:
                        raise WuhbError("table outside the file")
                if pof < HEADER or pof > self.size or dts > MAX_TABLE or fts > MAX_TABLE:
                    raise WuhbError("table outside the file")
                f.seek(dto)
                dtab = f.read(dts)
                f.seek(fto)
                ftab = f.read(fts)
            if len(dtab) != dts or len(ftab) != fts:
                raise WuhbError("table cut short")
        except OSError as e:
            raise WuhbError(str(e))
        self.files = self._walk(dtab, ftab, pof)

    def _dir(self, tab, o):
        if o % 4 or o + 24 > len(tab):
            raise WuhbError("directory entry outside its table")
        parent, nxt, child, files, _h, ns = struct.unpack_from(">6I", tab, o)
        if ns > MAX_NAME or o + 24 + ns > len(tab):
            raise WuhbError("directory name outside its table")
        return parent, nxt, child, files, bytes(tab[o + 24:o + 24 + ns])

    def _file(self, tab, o):
        if o % 4 or o + 32 > len(tab):
            raise WuhbError("file entry outside its table")
        parent, nxt, off, size, _h, ns = struct.unpack_from(">IIQQII", tab, o)
        if ns > MAX_NAME or o + 32 + ns > len(tab):
            raise WuhbError("file name outside its table")
        return parent, nxt, off, size, bytes(tab[o + 32:o + 32 + ns])

    def _walk(self, dtab, ftab, pof):
        out, seen_d, seen_f = {}, set(), set()
        root = self._dir(dtab, 0)
        if root[4] != b"":
            raise WuhbError("root has a name")
        stack = [(0, "", 0)]
        seen_d.add(0)
        while stack:
            off, prefix, depth = stack.pop()
            _p, _n, child, fo, _name_raw = self._dir(dtab, off)
            while fo != EMPTY:
                if fo in seen_f or len(seen_f) + len(seen_d) > MAX_ENTRIES:
                    raise WuhbError("file list loops or is too long")
                seen_f.add(fo)
                parent, nxt, foff, size, raw = self._file(ftab, fo)
                rel = prefix + _name(raw)
                if parent != off or rel in out or pof + foff + size > self.size:
                    raise WuhbError("file entry inconsistent or past the end of the file")
                out[rel] = (pof + foff, size)
                fo = nxt
            co = child
            while co != EMPTY:
                if co in seen_d or len(seen_f) + len(seen_d) > MAX_ENTRIES or depth + 1 > MAX_DEPTH:
                    raise WuhbError("directory list loops, is too long or too deep")
                seen_d.add(co)
                parent, nxt, _c, _f, raw = self._dir(dtab, co)
                if parent != off:
                    raise WuhbError("directory entry inconsistent")
                stack.append((co, prefix + _name(raw) + "/", depth + 1))
                co = nxt
        return out

    def read(self, rel, limit=MAX_READ):
        """The file's bytes, None when the bundle has no such file or it is over `limit`."""
        e = self.files.get(rel)
        if e is None or e[1] > limit:
            return None
        with open(self.path, "rb") as f:
            f.seek(e[0])
            b = f.read(e[1])
        if len(b) != e[1]:
            raise WuhbError("file cut short")
        return b

    def copy(self, rel, dst):
        """Write the file `rel` to the path `dst` (flushed and fsynced) -> sha256 hex of its bytes."""
        off, size = self.files[rel]
        h, left = hashlib.sha256(), size
        with open(self.path, "rb") as f, open(dst, "wb") as o:
            f.seek(off)
            while left:
                b = f.read(min(left, 1 << 20))
                if not b:
                    raise WuhbError("file cut short")
                h.update(b)
                o.write(b)
                left -= len(b)
            o.flush()
            os.fsync(o.fileno())
        return h.hexdigest()

    def meta(self):
        """{longname, shortname, author} from meta/meta.ini's [menu] section (only those present; {} for none)."""
        raw = self.read("meta/meta.ini", 64 << 10)
        out, section = {}, None
        for line in (raw or b"").decode("utf-8", "replace").splitlines():
            line = line.strip()
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip().lower()
            elif section == "menu" and "=" in line:
                k, v = line.split("=", 1)
                k, v = k.strip().lower(), "".join(c for c in v.strip() if c >= " ")[:200]
                if k in ("longname", "shortname", "author") and v:
                    out[k] = v
        return out
