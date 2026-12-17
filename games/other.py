"""Other homebrew in the games library: an .rpx under games/other becomes an installed title in the user's own mlc01, so the Other Menu (Other, modes/
common/otherhome.py) lists a tile for it, launches it and keeps its saves where Other keeps them.

  <mlc01>/usr/title/00050000/<low>/code/{app.xml,cos.xml,<name>.rpx}      the program
  <mlc01>/usr/title/00050000/<low>/content/                                 (empty: Other's title scanner wants code, content and meta)
  <mlc01>/usr/title/00050000/<low>/meta/{meta.xml,iconTex.tga,bootTvTex.tga,bootDrcTex.tga,bootLogoTex.tga}
  <mlc01>/usr/title/00050000/<low>/eternalos-owner                             "eternalos-game-v1 <game id>": what uninstall and verify check before they touch a thing
  <mlc01>/usr/save/00050000/<low>/                                          its saves: never touched by install or uninstall

Title id 00050000 dc<first 6 hex of the game id>: the same file is the same title wherever it sits, so its saves follow it. The icon and boot
textures are generated (flat colour from the id): the sizes and formats are the ones the menu insists on (docs/spikes/other-other-menu.md). Nothing here
reads or writes the firmware: only usr/title/00050000/<low> of a title this module installed, found by its owner file. Only .rpx (an .wuhb needs its
RomFS unpacked first: not supported yet, the entry is indexed with install.state "unsupported"). Tests: tests/unit/test_games_other.py."""
import hashlib
import os
import re
import shutil
import socket
import struct
from xml.sax.saxutils import escape

HI = "00050000"
OWNER = "eternalos-owner"
LANGS = ("ja", "en", "fr", "de", "it", "es", "zhs", "ko", "nl", "pt", "ru", "zht")
SAFE = re.compile(r"[^A-Za-z0-9._ -]")
MAX_RPX = 256 << 20


class OtherError(Exception):
    """reason: bad_file | conflict | verify_failed | io"""
    def __init__(self, reason, message=""):
        self.reason = reason
        super().__init__(message or reason)


def is_rpx(path):
    """True for a regular, non-symlink file whose ELF identification is an RPX's: big-endian 32-bit, OSABI 0xCA, ABI version 0xFE."""
    try:
        if os.path.islink(path) or not os.path.isfile(path):
            return False
        with open(path, "rb") as f:
            h = f.read(9)
    except OSError:
        return False
    return len(h) == 9 and h[:4] == b"\x7fELF" and h[4] == 1 and h[5] == 2 and h[7] == 0xCA and h[8] == 0xFE


def title_id(gid):
    return HI + "dc" + gid[:6].lower()


def has_store(mlc):
    """The user's firmware is there (Connect copied it): a directory sys/title in the mlc01. Nothing installs without it, and no store is created."""
    return isinstance(mlc, str) and os.path.isdir(os.path.join(mlc, "sys", "title")) and not os.path.islink(os.path.join(mlc, "sys", "title"))


def title_dir(mlc, tid):
    return os.path.join(mlc, "usr", "title", tid[:8], tid[8:])


def rpx_name(path_or_name):
    n = SAFE.sub("_", os.path.basename(path_or_name))
    stem = n[:-4] if n.lower().endswith(".rpx") else n
    return (stem.strip(" .") or "game")[:60] + ".rpx"


# ---- the title's files ----
def _el(name, kind, length, value):
    return '  <%s type="%s" length="%d">%s</%s>\n' % (name, kind, length, value, name)


def app_xml(tid):
    return ('﻿<?xml version="1.0" encoding="utf-8"?>\n<app type="complex" access="777">\n'
            + _el("version", "unsignedInt", 4, 16) + _el("os_version", "hexBinary", 8, "000500101000400A") + _el("title_id", "hexBinary", 8, tid.upper())
            + _el("title_version", "hexBinary", 2, "0000") + _el("sdk_version", "unsignedInt", 4, 21203) + _el("app_type", "hexBinary", 4, "80000000")
            + _el("group_id", "hexBinary", 4, "00000000") + _el("os_mask", "hexBinary", 32, "0" * 64) + _el("common_id", "hexBinary", 8, "0" * 16)
            + "</app>\n")


def cos_xml(name):
    perms = "".join('    <p%d type="complex">\n      <group type="unsignedInt" length="4">%d</group>\n      <mask type="hexBinary" length="8">%s</mask>\n'
                    '    </p%d>\n' % (i, g, m, i) for i, (g, m) in enumerate(
                        [(1, "000000000000FF00"), (3, "0000000000000007"), (9, "FFFFFFFFFFFFFFFF"), (12, "0000000000000001"), (11, "0000000030B03001"),
                         (13, "000000000000001D"), (14, "0000000000004000"), (15, "0000000000000043"), (16, "0000000000000003"), (17, "0000000000000001")]))
    return ('<?xml version="1.0" encoding="utf-8"?>\n<app type="complex" access="777">\n'
            + _el("version", "unsignedInt", 4, 20) + _el("cmdFlags", "unsignedInt", 4, 0) + _el("argstr", "string", 4096, escape(name))
            + _el("avail_size", "hexBinary", 4, "00000000") + _el("codegen_size", "hexBinary", 4, "00000000") + _el("codegen_core", "hexBinary", 4, "00000001")
            + _el("max_size", "hexBinary", 4, "40000000") + _el("max_codesize", "hexBinary", 4, "02000000") + _el("overlay_arena", "hexBinary", 4, "00000000")
            + '  <permissions type="complex">\n' + perms + "  </permissions>\n"
            + "".join(_el(n, "hexBinary", 4, v) for n, v in (("default_stack0_size", "00000000"), ("default_stack1_size", "00000000"),
                    ("default_stack2_size", "00000000"), ("default_redzone0_size", "00000000"), ("default_redzone1_size", "00000000"),
                    ("default_redzone2_size", "00000000"), ("exception_stack0_size", "00001000"), ("exception_stack1_size", "00001000"),
                    ("exception_stack2_size", "00001000")))
            + _el("num_codearea_heap_blocks", "unsignedInt", 4, 0) + _el("num_workarea_heap_blocks", "unsignedInt", 4, 0) + "</app>\n")


def meta_xml(tid, title):
    t = escape(title)
    body = (_el("version", "unsignedInt", 4, 33) + _el("product_code", "string", 32, "WUP-N-ETERNALOS") + _el("content_platform", "string", 32, "WUP")
            + _el("company_code", "string", 8, "0001") + _el("mastering_date", "string", 32, "") + _el("logo_type", "unsignedInt", 4, 0)
            + _el("app_launch_type", "hexBinary", 4, "00000000") + _el("invisible_flag", "hexBinary", 4, "00000000")
            + _el("no_managed_flag", "hexBinary", 4, "00000000") + _el("no_event_log", "hexBinary", 4, "00000001")
            + _el("no_icon_database", "hexBinary", 4, "00000000") + _el("launching_flag", "hexBinary", 4, "00000004")
            + _el("install_flag", "hexBinary", 4, "00000000") + _el("closing_msg", "unsignedInt", 4, 0) + _el("title_version", "unsignedInt", 4, 0)
            + _el("title_id", "hexBinary", 8, tid.upper()) + _el("group_id", "hexBinary", 4, "00000000") + _el("boss_id", "hexBinary", 8, "0" * 16)
            + _el("os_version", "hexBinary", 8, "000500101000400A") + _el("app_size", "hexBinary", 8, "0" * 16)
            + _el("common_save_size", "hexBinary", 8, "0" * 16) + _el("account_save_size", "hexBinary", 8, "0" * 16)
            + _el("save_no_rollback", "unsignedInt", 4, 0) + _el("region", "hexBinary", 4, "007FFFFF") + _el("eula_version", "unsignedInt", 4, 0)
            + _el("drc_use", "unsignedInt", 4, 1) + _el("network_use", "unsignedInt", 4, 0) + _el("online_account_use", "unsignedInt", 4, 0)
            + _el("direct_boot", "unsignedInt", 4, 0)
            + "".join(_el("longname_" + lg, "string", 512, t) for lg in LANGS) + "".join(_el("shortname_" + lg, "string", 256, t) for lg in LANGS)
            + "".join(_el("publisher_" + lg, "string", 256, "EternalOS") for lg in LANGS))
    return '﻿<?xml version="1.0" encoding="utf-8"?>\n<menu type="complex" access="777">\n' + body + "</menu>\n"


def tga(w, h, bpp, rgb):
    """An uncompressed true-colour TGA of one flat colour (bpp 24 or 32; 32 carries 8 alpha bits, origin bottom-left), ending in the TGA 2.0 footer like
    the system titles' textures: the menu shows a "?" tile for an icon without it (observed on the Deck)."""
    px = bytes((rgb[2], rgb[1], rgb[0])) + (b"\xff" if bpp == 32 else b"")
    return struct.pack("<BBBHHBHHHHBB", 0, 0, 2, 0, 0, 0, 0, 0, w, h, bpp, 8 if bpp == 32 else 0) + px * (w * h) + bytes(8) + b"TRUEVISION-XFILE.\0"


def colour(gid):
    h = hashlib.sha256(b"eternalos-other-tile" + gid.encode()).digest()
    return (60 + h[0] % 120, 60 + h[1] % 120, 60 + h[2] % 120)


def write_title(root, gid, title, name, data):
    """Write the whole title into `root` (an empty or new directory)."""
    tid = title_id(gid)
    for d in ("code", "content", "meta"):
        os.makedirs(os.path.join(root, d), exist_ok=True)
    c = colour(gid)
    files = {"code/app.xml": app_xml(tid).encode(), "code/cos.xml": cos_xml(name).encode(), "code/" + name: data,
             "meta/meta.xml": meta_xml(tid, title).encode(), "meta/iconTex.tga": tga(128, 128, 32, c),
             "meta/bootTvTex.tga": tga(1280, 720, 24, (16, 16, 24)), "meta/bootDrcTex.tga": tga(854, 480, 24, (16, 16, 24)),
             "meta/bootLogoTex.tga": tga(170, 42, 32, c), OWNER: ("eternalos-game-v1 %s\n" % gid).encode()}
    for rel, b in files.items():
        with open(os.path.join(root, rel), "wb") as f:
            f.write(b)
            f.flush()
            os.fsync(f.fileno())


def _owner(root):
    try:
        with open(os.path.join(root, OWNER), "rb") as f:
            return f.read(80).decode("ascii", "replace").strip()
    except OSError:
        return None


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def install(mlc, src, gid, title):
    """Install `src` (an .rpx) as the title of game `gid` -> record {title_id, name, sha256}. Writes a staging directory next to it and renames it in, so a
    half-written title is never visible to the menu. A title directory this module did not write (no matching owner file) is a conflict: left alone."""
    if not has_store(mlc):
        raise OtherError("io", "no Other firmware store")
    if not is_rpx(src):
        raise OtherError("bad_file")
    try:
        if os.path.getsize(src) > MAX_RPX:
            raise OtherError("bad_file", "too large")
        with open(src, "rb") as f:
            data = f.read()
    except OSError as e:
        raise OtherError("io", str(e))
    tid, name = title_id(gid), rpx_name(src)
    dest = title_dir(mlc, tid)
    if os.path.lexists(dest):
        if _owner(dest) != "eternalos-game-v1 " + gid:
            raise OtherError("conflict")
        shutil.rmtree(dest)                                # ours (same game): replace it
    stage = os.path.join(os.path.dirname(dest), ".eternalos-stage-" + tid[8:])
    try:
        if os.path.lexists(stage):
            shutil.rmtree(stage)
        write_title(stage, gid, title, name, data)
        os.replace(stage, dest)
    except OSError as e:
        shutil.rmtree(stage, ignore_errors=True)
        raise OtherError("io", str(e))
    return {"title_id": tid, "name": name, "sha256": hashlib.sha256(data).hexdigest()}


def verify(mlc, gid, rec):
    """True when the installed title is whole: our owner file for this game and the program's bytes as recorded."""
    try:
        d = title_dir(mlc, rec["title_id"])
        return (rec["title_id"] == title_id(gid) and not os.path.islink(d) and _owner(d) == "eternalos-game-v1 " + gid
                and all(os.path.isfile(os.path.join(d, p)) for p in ("code/app.xml", "code/cos.xml", "meta/meta.xml", "meta/iconTex.tga"))
                and _sha(os.path.join(d, "code", rec["name"])) == rec["sha256"])
    except (OSError, KeyError, TypeError):
        return False


def uninstall(mlc, gid, rec):
    """Remove the installed title (never its saves). True when it is gone; False for anything that is not ours (no owner file for this game)."""
    try:
        tid = rec["title_id"]
        if tid != title_id(gid) or not re.fullmatch(r"[0-9a-f]{16}", tid):
            return False
        d = title_dir(mlc, tid)
        if not os.path.lexists(d):
            return True
        if os.path.islink(d) or _owner(d) != "eternalos-game-v1 " + gid:
            return False
        shutil.rmtree(d)
        return True
    except (OSError, KeyError, TypeError):
        return False


def refresh_running(sock=None):
    """Tell a running patched Other (control line $ETERNALOS_CTL, default $ETERNALOS_RUN/other.sock, other/patches/0007) to rescan its title list, so a new or removed
    title shows in its menu. True when it answered ok; False when nobody listens or it does not know `refresh` (a stock Other, patch 0006 only)."""
    sock = sock or os.environ.get("ETERNALOS_CTL") or os.path.join(os.environ.get("ETERNALOS_RUN") or "/run/eternalos", "other.sock")
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(15)
    try:
        s.connect(sock)
        s.sendall(b"refresh\n")
        buf = b""
        while not buf.endswith(b"\n") and len(buf) < 4096:
            c = s.recv(1024)
            if not c:
                break
            buf += c
        return b'"ok":true' in buf
    except OSError:
        return False
    finally:
        s.close()
