"""3DS install pipeline: a decrypted cart image (.3ds/.cci/.cxi/.app) or a CIA becomes an installed SD title in Azahar's user dir, verified
from disk; only then may the caller delete the source. Entry point: we write the same on-disk layout Azahar's own CIAFile writes
(`azahar -i` boots the whole Qt GUI per file and never exits; tools/install_cias.py documents the byte-for-byte check), so no Azahar start is needed.

  <user>/sdmc/Nintendo 3DS/<0*32>/<0*32>/title/<hi>/<lo>/content/{00000000.tmd,<content id>.app}    the title
  <user>/sdmc/Nintendo 3DS/<0*32>/<0*32>/title/<hi>/<lo>/data/                                       its saves: never touched by install or uninstall (D6)
  <user>/nand/dbs/ticket.db/<TID>.<ticket id>.tik                                                    HOME lists a title only with a ticket

A decrypted cart has no TMD or ticket of its own: partition 0 (the executable NCCH) is installed as content 0 with a synthetic TMD (Azahar checks
no signatures or hashes; ours records the content's sha256) and a synthetic ticket. Encrypted content is refused (usbbridge/gamecheck.py refuses it at
copy time too). Only application titles (high word 00040000) are ever installed, so system titles, sysmodules and the settings applet can't be hit.

Destructive code (delete_source, uninstall) fails safe: any doubt returns False and leaves the file or title alone. Tests: tests/unit/test_games_install.py."""
import hashlib
import os
import re
import shutil
import stat
import struct
import sys

try:
    import safeio
except ImportError:   # modes/common is beside this package (/opt/eternalos/modes, or the repo)
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modes", "common"))
    import safeio

APP_HI = "00040000"
MU = 0x200
SIG = {0x10000: 0x240, 0x10001: 0x140, 0x10002: 0x80, 0x10003: 0x240, 0x10004: 0x140, 0x10005: 0x80}   # signature block size (with padding)
TID_RE = re.compile(r"^[0-9A-F]{16}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
SYNTH_TICKET_ID = "0004DEADBEEF0001"
Z = "0" * 32
CART_EXT, NCCH_EXT = {"3ds", "cci"}, {"cxi", "app"}
INSTALLABLE_EXT = CART_EXT | NCCH_EXT | {"cia"}


class InstallError(Exception):
    """reason: encrypted | bad_file | incomplete | unsupported_title | conflict | changed | verify_failed | io"""
    def __init__(self, reason, message=""):
        self.reason = reason
        super().__init__(message or reason)


class Azahar:
    def __init__(self, user):
        self.user = os.path.abspath(user)
        self.sd = os.path.join(self.user, "sdmc", "Nintendo 3DS", Z, Z)
        self.tickets = os.path.join(self.user, "nand", "dbs", "ticket.db")
        self.staging = os.path.join(self.user, "eternalos-staging")

    def title_dir(self, tid):
        return os.path.join(self.sd, "title", tid[:8].lower(), tid[8:].lower())

    def content_dir(self, tid):
        return os.path.join(self.title_dir(tid), "content")

    def ticket_names(self, tid):
        try:
            return sorted(n for n in os.listdir(self.tickets) if n.startswith(tid + ".") and n.endswith(".tik"))
        except OSError:
            return []


def snapshot(path):
    """(size, mtime_ns, inode) of a regular file that is not a symlink, else None: what delete_source compares against."""
    try:
        st = os.lstat(path)
    except (OSError, ValueError, TypeError):
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return (st.st_size, st.st_mtime_ns, st.st_ino)


def ext_of(name):
    return name.rsplit(".", 1)[1].lower() if "." in name else ""


# ---- reading the source ----

def _rd(f, off, n):
    f.seek(off)
    b = f.read(n)
    if len(b) != n:
        raise InstallError("incomplete" if off + n > 0 else "bad_file")
    return b


def _ncch_info(f, off, size, fsize):
    """-> (program id BE bytes, content size) of a decrypted NCCH at off; `size` is the size the container claims (None: the NCCH's own)."""
    h = _rd(f, off, 0x200) if off + 0x200 <= fsize else None
    if h is None:
        raise InstallError("incomplete")
    if h[0x100:0x104] != b"NCCH":
        raise InstallError("bad_file", "not an NCCH")
    if not h[0x188 + 7] & 0x04:
        raise InstallError("encrypted")
    own = struct.unpack_from("<I", h, 0x104)[0] * MU
    n = size if size is not None else own
    if n < 0x200 or off + n > fsize:
        raise InstallError("incomplete")
    return h[0x118:0x120][::-1], n


def _synth_tmd(tid, contents):
    h = 0x140
    tmd = bytearray(h + 0xC4 + 64 * 0x24 + 0x30 * len(contents))
    struct.pack_into(">I", tmd, 0, 0x10004)
    tmd[h:h + 6] = b"Root-C"
    tmd[h + 0x40] = 1
    tmd[h + 0x4C:h + 0x54] = tid
    struct.pack_into(">I", tmd, h + 0x54, 0x40)
    struct.pack_into(">H", tmd, h + 0x9E, len(contents))
    for i, c in enumerate(contents):
        rec = h + 0xC4 + 64 * 0x24 + 0x30 * i
        struct.pack_into(">IHHQ", tmd, rec, c["id"], i, 0, c["size"])
    return bytes(tmd)


def _synth_ticket(tid):
    tik = bytearray(0x140 + 0x210)
    struct.pack_into(">I", tik, 0, 0x10004)
    tik[0x140 + 0x90:0x140 + 0x98] = bytes.fromhex(SYNTH_TICKET_ID)
    tik[0x140 + 0x9C:0x140 + 0xA4] = tid
    return bytes(tik)


def plan(src):
    """Read the source's structure. -> {tid (8 bytes BE), tmd, ticket, ticket_id (hex), contents: [{id, size, off}]}; raises InstallError."""
    ext = ext_of(os.path.basename(src))
    if ext not in INSTALLABLE_EXT:
        raise InstallError("bad_file", "not an installable type")
    try:
        fsize = os.stat(src).st_size
        with open(src, "rb") as f:
            if ext in CART_EXT:
                if fsize < 0x200:
                    raise InstallError("bad_file")
                h = _rd(f, 0, 0x200)
                if h[0x100:0x104] != b"NCSD":
                    raise InstallError("bad_file", "not an NCSD")
                off, n = struct.unpack_from("<II", h, 0x120)
                if off == 0 or n == 0:
                    raise InstallError("bad_file")
                tid, size = _ncch_info(f, off * MU, n * MU, fsize)
                contents = [{"id": 0, "size": size, "off": off * MU}]
                tmd, tik, tikid = None, _synth_ticket(tid), SYNTH_TICKET_ID
            elif ext in NCCH_EXT:
                tid, size = _ncch_info(f, 0, None, fsize)
                contents = [{"id": 0, "size": size, "off": 0}]
                tmd, tik, tikid = None, _synth_ticket(tid), SYNTH_TICKET_ID
            else:
                tid, contents, tmd, tik, tikid = _plan_cia(f, fsize)
    except OSError as e:
        raise InstallError("io", e.strerror or "read")
    if tid.hex()[:8] != APP_HI:
        raise InstallError("unsupported_title", "only application titles are installed")
    if tmd is None:
        tmd = _synth_tmd(tid, contents)
    return {"tid": tid, "tmd": tmd, "ticket": tik, "ticket_id": tikid, "contents": contents}


def _al(x):
    return (x + 0x3F) & ~0x3F


def _plan_cia(f, fsize):
    if fsize < 0x2020:
        raise InstallError("bad_file")
    hs, ctype, ver, cc, tk, tmdsz, ms, cs = struct.unpack("<IHHIIIIQ", _rd(f, 0, 0x20))
    if hs != 0x2020 or ctype != 0 or ver != 0 or not 0x140 <= tmdsz <= 0x100000 or cc > 0x100000 or not 0x140 <= tk <= 0x100000:
        raise InstallError("bad_file")
    ot = _al(_al(hs) + cc)
    om = _al(ot + tk)
    od = _al(om + tmdsz)
    if od > fsize:
        raise InstallError("incomplete")
    tik, tmd = _rd(f, ot, tk), _rd(f, om, tmdsz)
    ssig, tsig = SIG.get(struct.unpack_from(">I", tik, 0)[0]), SIG.get(struct.unpack_from(">I", tmd, 0)[0])
    if ssig is None or tsig is None or ssig + 0xA4 > len(tik) or tsig + 0xC4 + 64 * 0x24 > len(tmd):
        raise InstallError("bad_file")
    tid, tikid = tmd[tsig + 0x4C:tsig + 0x54], tik[ssig + 0x90:ssig + 0x98]
    if tik[ssig + 0x9C:ssig + 0xA4] != tid:
        raise InstallError("bad_file", "ticket and TMD disagree")
    n = struct.unpack_from(">H", tmd, tsig + 0x9E)[0]
    rec = tsig + 0xC4 + 64 * 0x24
    if n == 0 or rec + 0x30 * n > len(tmd):
        raise InstallError("bad_file")
    contents, pos = [], od
    for i in range(n):
        cid, _idx, typ, size = struct.unpack_from(">IHHQ", tmd, rec + 0x30 * i)
        if typ & 1:
            raise InstallError("encrypted")
        if pos + size > fsize:
            raise InstallError("incomplete")
        contents.append({"id": cid, "size": size, "off": pos})
        pos += size
    return tid, contents, bytes(tmd), bytes(tik), tikid.hex().upper()


# ---- install ----

def _sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _copy_hashed(src_f, off, size, dst):
    h, left = hashlib.sha256(), size
    src_f.seek(off)
    with open(dst, "wb") as o:
        while left:
            b = src_f.read(min(left, 1 << 20))
            if not b:
                raise InstallError("incomplete")
            o.write(b)
            h.update(b)
            left -= len(b)
        o.flush()
        os.fsync(o.fileno())
    return h.hexdigest()


def _slurp(path):
    with open(path, "rb") as f:
        return f.read()


def _write(path, data):
    safeio.write_atomic(path, data)   # root in the session user's tree: a link at the name or at the temp name is never written through (SR-25)


def install(az, src, owned):
    """Install `src`. owned: {title id: record} the index installed earlier (a title there is replaced; an unowned title with other
    content is a conflict). Returns the record {title_id, contents: [{id, size, sha256}], ticket}. The record is verified from disk before
    returning; on any failure the previous install (if any) is restored and the source is untouched."""
    p = plan(src)
    tid = p["tid"].hex().upper()
    snap = snapshot(src)
    stage = os.path.join(az.staging, tid)
    shutil.rmtree(stage, ignore_errors=True)
    try:
        sc = os.path.join(stage, "content")
        os.makedirs(sc)
        contents = []
        with open(src, "rb") as f:
            for c in p["contents"]:
                contents.append({"id": c["id"], "size": c["size"], "sha256": _copy_hashed(f, c["off"], c["size"], os.path.join(sc, "%08x.app" % c["id"]))})
        _write(os.path.join(sc, "00000000.tmd"), p["tmd"])
        if snapshot(src) != snap:
            raise InstallError("changed", "the file changed while it was read")
        rec = {"title_id": tid, "contents": contents, "ticket": "%s.%s.tik" % (tid, p["ticket_id"])}
        dest, old = az.content_dir(tid), None
        if os.path.exists(dest) or os.path.islink(dest):
            if tid not in (owned or {}) and not _same_content(dest, contents):
                raise InstallError("conflict", "a title with this id is already installed")
            old = os.path.join(az.title_dir(tid), "content.old")
            shutil.rmtree(old, ignore_errors=True)
            os.rename(dest, old)
        os.makedirs(az.title_dir(tid), exist_ok=True)
        old_tickets = {}
        try:
            os.rename(sc, dest)
            os.makedirs(az.tickets, exist_ok=True)
            for n in az.ticket_names(tid):
                old_tickets[n] = _slurp(os.path.join(az.tickets, n))
                os.unlink(os.path.join(az.tickets, n))
            _write(os.path.join(az.tickets, rec["ticket"]), p["ticket"])
            if not verify(az, rec):
                raise InstallError("verify_failed", "the installed title does not match its source")
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            if os.path.exists(os.path.join(az.tickets, rec["ticket"])):
                os.unlink(os.path.join(az.tickets, rec["ticket"]))
            for n, b in old_tickets.items():
                _write(os.path.join(az.tickets, n), b)
            if old:
                os.rename(old, dest)
            raise
        if old:
            shutil.rmtree(old, ignore_errors=True)
        _adopt(az, az.title_dir(tid), os.path.join(az.tickets, rec["ticket"]))
        return rec
    except OSError as e:
        raise InstallError("io", e.strerror or "install")
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        try:
            os.rmdir(az.staging)
        except OSError:
            pass


def _adopt(az, *paths):
    """Running as root (the USB daemon): hand what we created to the user who owns the Azahar tree, so Azahar (the kiosk user) can write saves into it."""
    if os.geteuid() != 0:
        return
    try:
        st = os.stat(az.user)
        for p in paths:
            q = p
            while q != az.user and q.startswith(az.user + os.sep):       # parents we may have just created
                os.chown(q, st.st_uid, st.st_gid, follow_symlinks=False)   # a link the session user planted on the way is not followed (SR-25)
                q = os.path.dirname(q)
            for d, dirs, files in os.walk(p):
                for n in dirs + files:
                    os.chown(os.path.join(d, n), st.st_uid, st.st_gid, follow_symlinks=False)
    except OSError:
        pass


def _same_content(dest, contents):
    try:
        names = sorted(os.listdir(dest))
        if names != sorted(["00000000.tmd"] + ["%08x.app" % c["id"] for c in contents]) and names != sorted(["%08x.app" % c["id"] for c in contents]):
            return False
        return all(_sha_file(os.path.join(dest, "%08x.app" % c["id"])) == c["sha256"] for c in contents)
    except OSError:
        return False


# ---- verify ----

def _rec_ok(rec):
    if not isinstance(rec, dict):
        return False
    tid, cs = rec.get("title_id"), rec.get("contents")
    if not isinstance(tid, str) or not TID_RE.match(tid) or not isinstance(cs, list) or not cs:
        return False
    for c in cs:
        if not isinstance(c, dict) or not isinstance(c.get("id"), int) or isinstance(c.get("id"), bool) or not 0 <= c["id"] <= 0xFFFFFFFF:
            return False
        if not isinstance(c.get("size"), int) or c["size"] < 0 or not isinstance(c.get("sha256"), str) or not SHA_RE.match(c["sha256"]):
            return False
    return True


def _content_matches(az, rec):
    """The installed content dir holds exactly the record's files, with its sizes and hashes, and a TMD for this title."""
    d = az.content_dir(rec["title_id"])
    try:
        if os.path.islink(d) or not os.path.isdir(d):
            return False
        tmd_p = os.path.join(d, "00000000.tmd")
        if not stat.S_ISREG(os.lstat(tmd_p).st_mode):
            return False
        tmd = _slurp(tmd_p)
        sig = SIG.get(struct.unpack_from(">I", tmd, 0)[0])
        if sig is None or tmd[sig + 0x4C:sig + 0x54].hex().upper() != rec["title_id"]:
            return False
        if struct.unpack_from(">H", tmd, sig + 0x9E)[0] != len(rec["contents"]):
            return False
        for c in rec["contents"]:
            p = os.path.join(d, "%08x.app" % c["id"])
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode) or st.st_size != c["size"] or _sha_file(p) != c["sha256"]:
                return False
        return True
    except (OSError, struct.error):
        return False


def verify(az, rec):
    """True only if the record's title is on disk exactly as installed (content hashes and sizes, TMD title id) and has its ticket."""
    try:
        if not _rec_ok(rec) or not _content_matches(az, rec):
            return False
        name = rec.get("ticket")
        if not isinstance(name, str) or name not in az.ticket_names(rec["title_id"]):
            return False
        tik = _slurp(os.path.join(az.tickets, name))
        sig = SIG.get(struct.unpack_from(">I", tik, 0)[0])
        return sig is not None and tik[sig + 0x9C:sig + 0xA4].hex().upper() == rec["title_id"]
    except (OSError, struct.error):
        return False


# ---- destructive ----

def uninstall(az, rec, owned):
    """Remove an installed title's content and tickets; its saves (data/) stay. Only a title the index installed (rec is in `owned`), in the
    application range, and still byte-identical to what was installed; anything else returns False and is left alone. Already gone = True."""
    try:
        if not isinstance(owned, dict) or not _rec_ok(rec) or owned.get(rec["title_id"]) != rec or not rec["title_id"].startswith(APP_HI):
            return False
        tid = rec["title_id"]
        d = az.content_dir(tid)
        if os.path.lexists(d):
            if not _content_matches(az, rec):
                return False
            gone = d + ".removing"
            shutil.rmtree(gone, ignore_errors=True)
            os.rename(d, gone)
            shutil.rmtree(gone)
        for n in az.ticket_names(tid):
            os.unlink(os.path.join(az.tickets, n))
        try:
            os.rmdir(az.title_dir(tid))      # only when no saves are left
        except OSError:
            pass
        return True
    except OSError:
        return False


def delete_source(root, rel, snap, az, rec):
    """Delete the source file `rel` under `root` after the install verified. Refuses (False) unless: root is an existing dir, rel is a plain relative
    path to a regular non-symlink file inside it, the file is unchanged since `snap`, and the record verifies from disk right now."""
    try:
        if not isinstance(root, str) or not root or not isinstance(rel, str) or not rel or snap is None or not os.path.isdir(root):
            return False
        parts = rel.split("/")
        if rel.startswith("/") or any(c in ("", ".", "..") or "\0" in c for c in parts) or len(parts) < 2:
            return False
        rroot = os.path.realpath(root)
        full = os.path.join(rroot, *parts)
        if os.path.realpath(os.path.dirname(full)) != os.path.join(rroot, *parts[:-1]) or snapshot(full) != snap:
            return False
        if not verify(az, rec):
            return False
        os.unlink(full)
        return True
    except (OSError, ValueError):
        return False
