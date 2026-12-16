"""Theme packages, the library of installed themes and HOME's theme extdata (docs/themes.md sections 1 and 3).

The library is our own copy under `<library>/<id>/`; nothing in it is HOME's. The extdata writes touch only ThemeManage.bin, the body / BGM
caches and the theme fields of SaveData.dat, each file through `<name>.new` and a rename, the selection (SaveData.dat) last."""
import errno
import glob
import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import time
import zipfile

from . import format as F
from .errors import ThemesError

ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
NAMES = ("body_LZ.bin", "bgm.bcstm", "info.smdh", "preview.png")
PREVIEW_MAX = 1 << 20
PNG = b"\x89PNG\r\n\x1a\n"
HOME_TO_THEME = {"00000082": "000002cc", "0000008f": "000002cd", "00000098": "000002ce", "000000a9": "000002cf"}  # JPN USA EUR KOR
CHUNK = 1 << 20
FSYNC = True   # the tests turn it off (46 MB shuffle files); on the card a power cut must not leave a torn cache


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", str(name).lower()).strip("-")[:48].strip("-")
    return s or "theme"


def _io(e):
    return ThemesError("no_space" if getattr(e, "errno", None) == errno.ENOSPC else "io", getattr(e, "strerror", None) or "i/o error")


def sha(b):
    return hashlib.sha256(b).hexdigest()


def valid_id(tid):
    if not isinstance(tid, str) or not ID_RE.fullmatch(tid):
        raise ThemesError("bad_request", "bad theme id")
    return tid


# ---- packages ----------------------------------------------------------------------------------------------------------------

class Package:
    def __init__(self, name, files):
        self.name, self.warnings = name, []
        self.body, self.bgm, self.smdh, self.preview = (files.get(n) for n in NAMES)
        if self.body is None:
            raise ThemesError("bad_package", "missing_body")
        F.validate_body(self.body)
        if self.bgm is not None:
            F.validate_bgm(self.bgm)
        self.smdh_raw = self.smdh
        if self.smdh is not None:
            try:
                self.smdh = F.parse_smdh(self.smdh)
            except ThemesError:
                self.smdh = self.smdh_raw = None
                self.warnings.append("bad_smdh")
        if self.preview is not None and not self.preview.startswith(PNG):
            self.preview = None
            self.warnings.append("bad_preview")


LIMITS = {"body_LZ.bin": (F.BODY_MAX, "body_too_big"), "bgm.bcstm": (F.BGM_MAX, "bgm_too_big"), "info.smdh": (F.SMDH_SIZE, "bad_smdh"),
          "preview.png": (PREVIEW_MAX, "bad_preview")}


def _inside(path, base):
    """Resolved `path` strictly inside resolved `base` (a symlink out of it is not inside)."""
    p, b = os.path.realpath(path), os.path.realpath(base)
    return p != b and os.path.commonpath([p, b]) == b


def _small(lookup, name, read):
    """The (case-insensitive) member `name`, at most LIMITS[name] bytes. An optional file over its limit is dropped (None) except the two payloads."""
    limit, why = LIMITS[name]
    data = read(lookup[name], limit + 1) if name in lookup else None
    if data is not None and len(data) > limit:
        if name in ("body_LZ.bin", "bgm.bcstm"):
            raise ThemesError("bad_package", why)
        return b"" if name == "info.smdh" else None   # an oversized SMDH / preview is a warning, never a refusal
    return data


def read_package(path, base):
    """A theme folder or .zip under `base` (the transfer dir; `path` is relative to it) -> Package."""
    if not isinstance(path, str) or not path or os.path.isabs(path) or ".." in path.split("/") or path.strip("/.") == "":
        raise ThemesError("bad_request", "bad path")
    full = os.path.join(base, path)
    if not os.path.lexists(full):
        raise ThemesError("not_found", path)
    if not _inside(full, base):
        raise ThemesError("bad_request", "bad path")
    full = os.path.realpath(full)
    name = os.path.basename(full)
    try:
        if os.path.isdir(full):
            return Package(name, _from_dir(full))
        if os.path.isfile(full) and full.lower().endswith(".zip"):
            return Package(name[:-4], _from_zip(full))
    except (OSError, zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError) as e:
        raise ThemesError("bad_package", "bad_archive") if isinstance(e, (zipfile.BadZipFile, EOFError, NotImplementedError, RuntimeError)) else _io(e)
    raise ThemesError("bad_package", "bad_archive")


def _from_dir(d):
    def listing(dd):
        return {n.lower(): os.path.join(dd, n) for n in os.listdir(dd)}

    lookup = listing(d)
    if "body_lz.bin" not in lookup:
        subs = [p for p in lookup.values() if os.path.isdir(p) and not os.path.islink(p)]
        if len(subs) == 1:
            lookup = listing(subs[0])

    def read(p, n):
        st = os.lstat(p)
        if not stat.S_ISREG(st.st_mode):   # a link or device named body_LZ.bin is not a file of the theme
            return None
        with open(p, "rb") as f:
            return f.read(n)

    return {n: _small({n: lookup[n.lower()] for n in NAMES if n.lower() in lookup}, n, read) for n in NAMES}


def _from_zip(path):
    with zipfile.ZipFile(path) as z:
        best = {}
        for i in z.infolist():
            parts = i.filename.split("/")
            if i.is_dir() or len(parts) > 2 or ".." in parts or parts[-1].lower() not in [n.lower() for n in NAMES]:
                continue
            key = next(n for n in NAMES if n.lower() == parts[-1].lower())
            if key not in best or len(parts) < len(best[key].filename.split("/")):
                best[key] = i

        def read(info, n):
            with z.open(info) as f:
                return f.read(n)

        return {n: _small(best, n, read) for n in NAMES}


# ---- library -----------------------------------------------------------------------------------------------------------------

class Library:
    def __init__(self, root, max_themes=100):
        self.root, self.max_themes = root, max_themes

    def _dir(self, tid):
        return os.path.join(self.root, tid)

    def _load(self, tid):
        d = self._dir(tid)
        if os.path.islink(d) or not os.path.isdir(d):
            return None
        try:
            with open(os.path.join(d, "theme.json")) as f:
                m = json.load(f)
        except (OSError, ValueError):
            return None
        return m if isinstance(m, dict) and m.get("id") == tid else None

    def list(self):
        try:
            names = sorted(os.listdir(self.root))
        except OSError:
            return []
        out = [m for n in names if ID_RE.fullmatch(n) for m in [self._load(n)] if m]
        return sorted(out, key=lambda m: (m.get("name", "").lower(), m["id"]))

    def get(self, tid):
        m = self._load(valid_id(tid))
        if m is None:
            raise ThemesError("not_found", tid)
        return m

    def path(self, tid, name):
        self.get(tid)
        return os.path.join(self._dir(tid), name)

    def install(self, pkg, now=None, check=None):
        """-> (meta, already). `check(bytes_needed)` runs just before anything is written (the space gate)."""
        body = F.with_bgm_flag(pkg.body) if pkg.bgm else pkg.body
        sm = pkg.smdh or {}
        meta = {"v": 1, "name": sm.get("name") or pkg.name, "author": sm.get("author", ""), "description": sm.get("description", ""),
                "body_size": len(body), "bgm_size": len(pkg.bgm or b""), "sha256": sha(body), "bgm_sha256": sha(pkg.bgm) if pkg.bgm else None,
                "added": int(now if now is not None else time.time()), "preview": pkg.preview is not None}
        existing = self.list()
        for m in existing:
            if m.get("sha256") == meta["sha256"] and m.get("bgm_sha256") == meta["bgm_sha256"]:
                return m, True
        if len(existing) >= self.max_themes:
            raise ThemesError("library_full")
        need = len(body) + meta["bgm_size"] + len(pkg.preview or b"") + (F.SMDH_SIZE if pkg.smdh else 0) + (1 << 20)
        if check:
            check(need)
        base, tid, n = slug(meta["name"]), None, 1
        while tid is None or os.path.lexists(self._dir(tid)):
            n += 1
            tid = base if n == 2 else "%s-%d" % (base[:60], n - 1)
        meta["id"] = tid
        tmp = None
        try:
            os.makedirs(self.root, exist_ok=True)
            tmp = tempfile.mkdtemp(prefix=".tmp-", dir=self.root)
            for n_, data in (("body_LZ.bin", body), ("bgm.bcstm", pkg.bgm), ("info.smdh", pkg.smdh_raw), ("preview.png", pkg.preview), ("theme.json", json.dumps(meta, indent=1).encode())):
                if data is not None:
                    with open(os.path.join(tmp, n_), "wb") as f:
                        f.write(data)
                        f.flush()
                        FSYNC and os.fsync(f.fileno())
            os.replace(tmp, self._dir(tid))
            tmp = None
        except OSError as e:
            raise _io(e)
        finally:
            if tmp:
                shutil.rmtree(tmp, ignore_errors=True)
        return meta, False

    def remove(self, tid):
        """Delete one library entry: a real directory directly under the library root that carries our theme.json, nothing else."""
        valid_id(tid)
        meta = self._load(tid)
        d = self._dir(tid)
        if meta is None or os.path.realpath(d) != os.path.join(os.path.realpath(self.root), tid):
            raise ThemesError("not_found", tid)
        gone = tempfile.mkdtemp(prefix=".tmp-del-", dir=self.root)
        try:
            os.replace(d, os.path.join(gone, tid))
        except OSError as e:
            shutil.rmtree(gone, ignore_errors=True)
            raise _io(e)
        shutil.rmtree(gone, ignore_errors=True)
        return meta


# ---- theme extdata -----------------------------------------------------------------------------------------------------------

def find_extdata(user_dir):
    """The Azahar user dir's HOME extdata (SaveData.dat) and its sibling theme extdata for the same region."""
    missing = None
    for home, theme in HOME_TO_THEME.items():
        for sav in sorted(glob.glob(os.path.join(glob.escape(user_dir), "sdmc", "Nintendo 3DS", "*", "*", "extdata", "00000000", home, "user", "SaveData.dat"))):
            if not os.path.isfile(sav):
                continue
            tdir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(sav))), theme, "user")
            if os.path.isdir(tdir):
                return Extdata(os.path.dirname(sav), tdir, sav)
            missing = True
    raise ThemesError("no_theme_extdata" if missing else "no_home")


class Extdata:
    def __init__(self, home_dir, theme_dir, savedata):
        self.home_dir, self.theme_dir, self.savedata = home_dir, theme_dir, savedata

    def _p(self, name):
        return os.path.join(self.theme_dir, name)

    def _read(self, path, limit=None):
        try:
            with open(path, "rb") as f:
                return f.read(limit) if limit is not None else f.read()
        except OSError:
            return None

    def _manage(self):
        m = self._read(self._p("ThemeManage.bin"), F.MANAGE_SIZE + 1)
        return m if m is not None and len(m) == F.MANAGE_SIZE else None

    def _commit(self, files):
        """files: [(path, [bytes or int zero-run lengths...])] in commit order. Every `<path>.new` is written first (a full card fails here, with
        nothing changed), then they are renamed over the originals in order, the last one being the selection."""
        made = []
        try:
            for path, parts in files:
                tmp = path + ".new"
                made.append(tmp)
                with open(tmp, "wb") as f:
                    for p in parts:
                        if isinstance(p, int):
                            for _ in range(p // CHUNK):
                                f.write(bytes(CHUNK))
                            f.write(bytes(p % CHUNK))
                        else:
                            f.write(p)
                    f.flush()
                    FSYNC and os.fsync(f.fileno())
                try:
                    st = os.stat(path)
                    os.chmod(tmp, stat.S_IMODE(st.st_mode))
                except OSError:
                    st = os.stat(os.path.dirname(path))
                try:
                    os.chown(tmp, st.st_uid, st.st_gid)
                except OSError:
                    pass
        except OSError as e:
            for t in made:
                try:
                    os.unlink(t)
                except OSError:
                    pass
            raise _io(e)
        try:
            for path, _ in files:
                os.replace(path + ".new", path)
        except OSError as e:
            raise _io(e)

    @staticmethod
    def _slot(data, size):
        return [data, size - len(data)]

    def write_single(self, body, bgm):
        if len(body) > F.BODY_MAX:
            raise ThemesError("bad_package", "body_too_big")
        if bgm is not None and len(bgm) > F.BGM_MAX:
            raise ThemesError("bad_package", "bgm_too_big")
        sd = F.patch_savedata(self._read(self.savedata), "single")
        mg = F.build_manage(self._manage(), "single", [len(body)], [len(bgm or b"")])
        self._commit([(self._p("BodyCache.bin"), self._slot(body, F.BODY_MAX)), (self._p("BgmCache.bin"), self._slot(bgm or b"", F.BGM_MAX)),
                      (self._p("ThemeManage.bin"), [mg]), (self.savedata, [sd])])

    def write_shuffle(self, items):
        n = len(items)
        if not 2 <= n <= F.SHUFFLE_MAX:
            raise ThemesError("bad_request", "shuffle count")
        for body, bgm in items:
            if len(body) > F.BODY_MAX:
                raise ThemesError("bad_package", "body_too_big")
            if bgm is not None and len(bgm) > F.BGM_MAX:
                raise ThemesError("bad_package", "bgm_too_big")
        sd = F.patch_savedata(self._read(self.savedata), "shuffle", n)
        mg = F.build_manage(self._manage(), "shuffle", [len(b) for b, _ in items], [len(g or b"") for _, g in items])
        body_rd = []
        for i in range(F.SHUFFLE_MAX):
            body_rd += self._slot(items[i][0], F.BODY_MAX) if i < n else [F.BODY_MAX]
        files = [(self._p("BodyCache_rd.bin"), body_rd)]
        for i in range(F.SHUFFLE_MAX):
            g = (items[i][1] or b"") if i < n else b""
            files.append((self._p("BgmCache_%02d.bin" % i), self._slot(g, F.BGM_MAX)))
        self._commit(files + [(self._p("ThemeManage.bin"), [mg]), (self.savedata, [sd])])

    def reset(self):
        sd = F.reset_savedata(self._read(self.savedata))
        mg = F.reset_manage(self._manage())
        files = [(self._p("BodyCache.bin"), [F.BODY_MAX]), (self._p("BgmCache.bin"), [F.BGM_MAX])]
        if os.path.exists(self._p("BodyCache_rd.bin")):
            files.append((self._p("BodyCache_rd.bin"), [F.BODY_MAX * F.SHUFFLE_MAX]))
        files += [(self._p("BgmCache_%02d.bin" % i), [F.BGM_MAX]) for i in range(F.SHUFFLE_MAX) if os.path.exists(self._p("BgmCache_%02d.bin" % i))]
        self._commit(files + [(self._p("ThemeManage.bin"), [mg]), (self.savedata, [sd])])

    def state(self):
        return F.theme_state(self._manage(), self._read(self.savedata))

    def active_hashes(self):
        """{mode, hashes}: sha256 of each cached body in use, in selection order (what library entries' `sha256` is compared with)."""
        st = self.state()
        out = []
        if st["mode"] == "single":
            sizes = [(self._p("BodyCache.bin"), 0, s) for s in st["body_sizes"]]
        elif st["mode"] == "shuffle":
            sizes = [(self._p("BodyCache_rd.bin"), i * F.BODY_MAX, s) for i, s in enumerate(st["body_sizes"])]
        else:
            sizes = []
        for path, off, size in sizes:
            if not 0 < size <= F.BODY_MAX:
                out.append(None)
                continue
            try:
                with open(path, "rb") as f:
                    f.seek(off)
                    data = f.read(size)
            except OSError:
                data = b""
            out.append(sha(data) if len(data) == size else None)
        return {"mode": st["mode"], "hashes": [h for h in out if h]}
