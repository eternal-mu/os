#!/usr/bin/env python3
"""Put our own title first in HOME's icon grid (docs/image.md "Applets: where HOME shows the tile").
  home_layout.py apply <azahar-emu user dir> <title id>     patch once, print waiting | placed | first | unknown format
  home_layout.py listed <azahar-emu user dir> <title id>    print True when HOME's SaveData.dat and Cache.dat list the title
  home_layout.py watch <azahar-emu user dir> <title id>     first boot: after HOME's first start writes Launcher.dat, prime its layout, restart HOME once
Folders (fill_folders / apply_folders / watch_folders; the tiles come from games/ via `python3 -m games folders`): the DS and Homebrew folders of the forwarders.
HOME (Nintendo's own code, run by Azahar) appends a title it has not seen before to the end of its grid, behind the system apps, and writes its
layout at its first start. Two files hold it, each 360 title-id slots (u64, from 0x8) and a grid position per slot (u16, 0xFFFF = none):
SaveData.dat (SD extdata 0000008F/009?/00A?, the titles on the card) and Launcher.dat (NAND sysdata/0002008F, the system apps). The positions
are only a sort key (HOME draws the game card slot itself as the second tile), so "first" is: ours = 0, every other position + 1. HOME reads
the files at its start, so it has to be restarted once after the patch; the user's own moves are never touched again (a stamp, see watch)."""
import contextlib
import fcntl
import glob
import json
import os
import struct
import subprocess
import sys
import time

SLOTS = 360
SLOT0 = 0x8
SAVE_SIZE, SAVE_POS = 11680, 0xCB0
LAUNCHER_SIZE, LAUNCHER_POS = 9560, 0xD9A
NONE = 0xFFFF
EMPTY = 2 ** 64 - 1
CACHE_SIZE, CACHEDAT_SIZE = 5768, 5045760
SMDH_SIZE = 0x36C0                      # one slot of CacheD.dat: the SMDH HOME cached for the title in the same slot of Cache.dat
STAMP = "eternalos-applets.json"
KEY = "home_layout"
# Folders (3dbrew "Home Menu": Launcher.dat holds the folder table, both files hold each title's folder id). One table for the NAND and SD titles.
FOLDERS = 60
SAVE_FOLDER_ID = 0xF80                  # SaveData.dat: 360 x s8, the folder a title is in (-1 = none), parallel to the slots and SAVE_POS
L_FOLDER_ID = 0x106A                    # Launcher.dat: the same array for the system apps
L_FOLDER_NEXT = 0xD80                   # u16: the number the next folder created gets (starts at 1)
L_FOLDER_POS = 0x11DC                   # 60 x s16: the folder's own tile position, -1 = unused slot. Same sort key as the icons' positions
L_FOLDER_ROWS = 0x1434                  # 60 x u8 (default 2)
L_FOLDER_CURSOR, L_FOLDER_SCROLL = 0x1470, 0x14E8   # 60 x u16 each (default 0)
L_FOLDER_NAME = 0x1560                  # 60 x 0x22 bytes UTF-16LE, not terminated: at most 17 characters
L_FOLDER_NUMBER = 0x1D58                # 60 x u32: each folder's number
FOLDER_NAME_MAX = 17
# VM 2026-12-17: HOME shows the folder we create (name, tile) but its list is empty: it ignores the folder id we set in SaveData.dat for a listed forwarder, and its next
# write puts the title back at the top level (position 14, folder -1). Until the real membership field is found the folder pass only lists titles; flip this to file them.
FILE_INTO_FOLDERS = False
FOLDER_STAMP = "eternalos-folders.json"    # {"placed": {title id: folder name}} in the Azahar user dir: tiles we filed once are never filed again


class NotReady(Exception):
    """HOME has not written its layout files yet."""


class Unknown(Exception):
    """A layout file that is not the shape this code knows: left alone."""


def _check(d, size, pos_off):
    if len(d) != size:
        raise Unknown("size %d, expected %d" % (len(d), size))
    for i in range(SLOTS):
        p = struct.unpack_from("<H", d, pos_off + 2 * i)[0]
        if p != NONE and p >= SLOTS:
            raise Unknown("position %d out of range" % p)


def _slots(d):
    return [struct.unpack_from("<Q", d, SLOT0 + 8 * i)[0] for i in range(SLOTS)]


def _positions(d, pos_off):
    return [struct.unpack_from("<H", d, pos_off + 2 * i)[0] for i in range(SLOTS)]


def is_first(save, launcher, tid):
    _check(save, SAVE_SIZE, SAVE_POS); _check(launcher, LAUNCHER_SIZE, LAUNCHER_POS)
    sp = _positions(save, SAVE_POS)
    if tid not in _slots(save):
        return False
    mine = sp[_slots(save).index(tid)]
    every = [p for p in sp + _positions(launcher, LAUNCHER_POS) if p != NONE]
    return mine == min(every) and every.count(mine) == 1


def place_first(save, launcher, tid):
    """(SaveData.dat, Launcher.dat) with `tid` at position 0 and every other position moved up by one. Only position bytes change."""
    _check(save, SAVE_SIZE, SAVE_POS); _check(launcher, LAUNCHER_SIZE, LAUNCHER_POS)
    slots = _slots(save)
    if tid not in slots:
        raise NotReady("title not in SaveData.dat yet")
    if is_first(save, launcher, tid):
        return save, launcher
    s, l = bytearray(save), bytearray(launcher)
    for d, off in ((s, SAVE_POS), (l, LAUNCHER_POS)):
        for i in range(SLOTS):
            p = struct.unpack_from("<H", d, off + 2 * i)[0]
            if p != NONE:
                struct.pack_into("<H", d, off + 2 * i, p + 1)
    struct.pack_into("<H", s, SAVE_POS + 2 * slots.index(tid), 0)
    return bytes(s), bytes(l)


CACHE_KNOWN = 0x100000000               # Cache.dat: the u64 after a title id, as HOME writes it for a title it knows (the system apps hold their own values)
CACHE_USED = 0xB48                      # SaveData.dat: 360 x u8 by Cache.dat entry, 1 = the entry is in use (HOME's own write sets exactly the used ones)


def _cache_ids(cache):
    return [struct.unpack_from("<Q", cache, 8 + 16 * i)[0] for i in range(SLOTS)]


def list_titles(save, launcher, cache, tids):
    """Write the titles in `tids` into HOME's list the way HOME does when it has seen them: HOME itself only does this when a tile is launched (VM, 2026-12-17: an
    installed title stays out of SaveData.dat and Cache.dat, as a gift box, however long HOME runs). A title not in SaveData.dat gets the first free slot, the position
    after every other one, no folder; a title not in Cache.dat gets the first free entry (known flag, entry marked used). Titles already in both are not touched,
    nor is anything else (the icon cache slot of a new entry is emptied by apply_folders). -> (SaveData.dat', Cache.dat', [titles written]). Unknown: a size is not HOME's."""
    _check(save, SAVE_SIZE, SAVE_POS); _check(launcher, LAUNCHER_SIZE, LAUNCHER_POS)
    if len(cache) != CACHE_SIZE:
        raise Unknown("Cache.dat size %d, expected %d" % (len(cache), CACHE_SIZE))
    s, c = bytearray(save), bytearray(cache)
    added = []
    for tid in dict.fromkeys(tids):
        if tid == EMPTY:
            continue
        slots, ids = _slots(bytes(s)), _cache_ids(bytes(c))
        k = slots.index(tid) if tid in slots else (slots.index(EMPTY) if EMPTY in slots else None)
        j = ids.index(tid) if tid in ids else (ids.index(EMPTY) if EMPTY in ids else None)
        if (tid in slots and tid in ids) or k is None or j is None:
            continue
        pos = max([p for p in _positions(bytes(s), SAVE_POS) + _positions(launcher, LAUNCHER_POS) if p != NONE], default=-1) + 1
        if tid not in slots and pos >= SLOTS:
            continue
        if tid not in slots:
            struct.pack_into("<Q", s, SLOT0 + 8 * k, tid)
            struct.pack_into("<H", s, SAVE_POS + 2 * k, pos)
            struct.pack_into("<b", s, SAVE_FOLDER_ID + k, -1)
        if tid not in ids:
            struct.pack_into("<QQ", c, 8 + 16 * j, tid, CACHE_KNOWN)
            s[CACHE_USED + j] = 1
        added.append(tid)
    return bytes(s), bytes(c), added


def _s8(d, off):
    return struct.unpack_from("<b", d, off)[0]


def _check_folders(save, launcher):
    _check(save, SAVE_SIZE, SAVE_POS); _check(launcher, LAUNCHER_SIZE, LAUNCHER_POS)
    for d, off in ((save, SAVE_FOLDER_ID), (launcher, L_FOLDER_ID)):
        for i in range(SLOTS):
            if not -1 <= _s8(d, off + i) < FOLDERS:
                raise Unknown("folder id out of range")
    for i in range(FOLDERS):
        p = struct.unpack_from("<h", launcher, L_FOLDER_POS + 2 * i)[0]
        if p < -1:
            raise Unknown("folder position out of range")


def folders(launcher):
    """{folder id: (name, position, number)} for the folders HOME has (position != -1)."""
    out = {}
    for i in range(FOLDERS):
        pos = struct.unpack_from("<h", launcher, L_FOLDER_POS + 2 * i)[0]
        if pos != -1:
            raw = launcher[L_FOLDER_NAME + 0x22 * i:L_FOLDER_NAME + 0x22 * (i + 1)].decode("utf-16-le", "ignore").split("\0")[0]
            out[i] = (raw, pos, struct.unpack_from("<I", launcher, L_FOLDER_NUMBER + 4 * i)[0])
    return out


def fill_folders(save, launcher, tiles, placed):
    """File the titles in `tiles` ({title id: folder name}) into HOME folders, creating a folder that is not there. `placed`: titles filed before (never touched again,
    so a tile the user dragged out stays out). -> (SaveData.dat, Launcher.dat, placed', report) with report {created, moved, waiting, folder_limit, full}.
    A title not in SaveData.dat waits (apply_folders lists it first); a title already in some folder is left there (and counts as filed). Only folder ids, positions and the folder table change."""
    _check_folders(save, launcher)
    s, l = bytearray(save), bytearray(launcher)
    placed = set(placed)
    rep = {"created": [], "moved": [], "waiting": [], "folder_limit": [], "full": []}
    slots = _slots(save)

    def top_positions():
        out = []
        for d, pos_off, fid_off in ((s, SAVE_POS, SAVE_FOLDER_ID), (l, LAUNCHER_POS, L_FOLDER_ID)):
            for i, t in enumerate(_slots(bytes(d))):
                p = struct.unpack_from("<H", d, pos_off + 2 * i)[0]
                if t != EMPTY and p != NONE and _s8(d, fid_off + i) == -1:
                    out.append(p)
        out += [v[1] for v in folders(bytes(l)).values()]
        return out

    def members(fid):
        out = []
        for d, pos_off, fid_off in ((s, SAVE_POS, SAVE_FOLDER_ID), (l, LAUNCHER_POS, L_FOLDER_ID)):
            for i, t in enumerate(_slots(bytes(d))):
                if t != EMPTY and _s8(d, fid_off + i) == fid:
                    out.append(struct.unpack_from("<H", d, pos_off + 2 * i)[0])
        return out

    for tid in sorted(tiles):
        if tid in placed:
            continue
        if tid not in slots:
            rep["waiting"].append(tid)
            continue
        i = slots.index(tid)
        if _s8(s, SAVE_FOLDER_ID + i) != -1:                      # already in a folder (the user's choice)
            placed.add(tid)
            continue
        name = tiles[tid][:FOLDER_NAME_MAX]
        found = [f for f, v in folders(bytes(l)).items() if v[0] == name]
        if found:
            fid = found[0]
        else:
            free = [f for f in range(FOLDERS) if struct.unpack_from("<h", l, L_FOLDER_POS + 2 * f)[0] == -1]
            if not free:
                rep["folder_limit"].append(tid)
                continue
            fid = free[0]
            nums = [v[2] for v in folders(bytes(l)).values()]
            num = max(nums + [struct.unpack_from("<H", l, L_FOLDER_NEXT)[0] - 1, 0]) + 1
            pos = max(top_positions(), default=-1) + 1
            struct.pack_into("<h", l, L_FOLDER_POS + 2 * fid, pos)
            l[L_FOLDER_ROWS + fid] = 2
            struct.pack_into("<H", l, L_FOLDER_CURSOR + 2 * fid, 0)
            struct.pack_into("<H", l, L_FOLDER_SCROLL + 2 * fid, 0)
            l[L_FOLDER_NAME + 0x22 * fid:L_FOLDER_NAME + 0x22 * (fid + 1)] = name.encode("utf-16-le").ljust(0x22, b"\0")
            struct.pack_into("<I", l, L_FOLDER_NUMBER + 4 * fid, num)
            struct.pack_into("<H", l, L_FOLDER_NEXT, num + 1)
            rep["created"].append(name)
        inside = members(fid)
        if len(inside) >= SLOTS // 6:                             # a folder holds 60 icons
            rep["full"].append(tid)
            continue
        struct.pack_into("<b", s, SAVE_FOLDER_ID + i, fid)
        struct.pack_into("<H", s, SAVE_POS + 2 * i, max(inside, default=-1) + 1)
        rep["moved"].append(tid)
        placed.add(tid)
    return bytes(s), bytes(l), placed, rep


def find(user):
    """(SaveData.dat, Launcher.dat) paths under the Azahar user dir, None where HOME has not made them. HOME's extdata id and the id0/id1 dirs vary."""
    s = glob.glob(os.path.join(user, "sdmc", "Nintendo 3DS", "*", "*", "extdata", "00000000", "*", "user", "SaveData.dat"))
    l = glob.glob(os.path.join(user, "nand", "data", "*", "sysdata", "0002008F", "00000000", "Launcher.dat"))
    l = l or glob.glob(os.path.join(user, "nand", "data", "*", "sysdata", "000200*", "00000000", "Launcher.dat"))
    return (sorted(s)[0] if s else None), (sorted(l)[0] if l else None)


def _replace(path, data):
    """Atomic: a power cut never leaves HOME a torn layout file."""
    tmp = path + ".new"
    open(tmp, "wb").write(data)
    os.chmod(tmp, os.stat(path).st_mode & 0o777)
    os.replace(tmp, path)
    st = os.stat(os.path.dirname(path))
    os.chown(path, st.st_uid, st.st_gid)


def _plan(user, tiles):
    """What the folder pass would do under `user` (the Azahar user dir), nothing written. -> (status, writes, stamp, waiting): `writes` the (path, data) in the order to
    write them (a title never points at what is not there: Cache.dat and the icon cache, then the folder table, then SaveData.dat last), `stamp` the new placed map or None
    for none, `waiting` the titles that can not be put in HOME's list yet. status: None (a plan) | "waiting" (HOME has not made its files) | "unknown format"."""
    s, l = find(user)
    if not s or not l:
        return "waiting", [], None, sorted(tiles)
    cp, dp = os.path.join(os.path.dirname(s), "Cache.dat"), os.path.join(os.path.dirname(s), "CacheD.dat")
    try:
        old = json.load(open(os.path.join(user, FOLDER_STAMP)))["placed"]
        placed = {int(k, 16) for k in old}
    except (OSError, ValueError, KeyError, TypeError):
        old, placed = {}, set()
    sd, ld = open(s, "rb").read(), open(l, "rb").read()
    writes, ns = [], sd
    try:
        if os.path.isfile(cp):                    # HOME lists a title only when a tile is launched: put the new ones in its list ourselves
            cd = open(cp, "rb").read()
            ns, nc, added = list_titles(sd, ld, cd, sorted(tiles))
            if added:
                icons = open(dp, "rb").read() if os.path.isfile(dp) else None
                if icons is not None and len(icons) != CACHEDAT_SIZE:
                    raise Unknown("CacheD.dat size %d" % len(icons))
                fresh = set(added) - set(_slots(sd))
                placed -= fresh                    # a title that left HOME's list and came back is filed again
                writes.append((cp, nc))
                if icons is not None:
                    new = bytearray(icons)
                    for j, t in enumerate(_cache_ids(nc)):
                        if t in added and t not in _cache_ids(cd):      # a new entry starts with an empty icon: HOME fills it from the title
                            new[j * SMDH_SIZE:(j + 1) * SMDH_SIZE] = bytes(SMDH_SIZE)
                    if bytes(new) != icons:
                        writes.append((dp, bytes(new)))
        if FILE_INTO_FOLDERS:
            ns, nl, placed2, rep = fill_folders(ns, ld, tiles, placed)
        else:                                  # listed, not filed: no folder is made (an empty one would be on HOME), nothing is stamped
            nl, placed2, rep = ld, placed, {"waiting": [t for t in sorted(tiles) if t not in _slots(ns)]}
    except Unknown:
        return "unknown format", [], None, []
    placed2 = {t for t in placed2 if t in tiles}                   # forget tiles that left: a reinstalled game is filed again
    new = {"%016X" % t: tiles[t] for t in sorted(placed2)}
    if nl != ld:
        writes.append((l, nl))
    if ns != sd:
        writes.append((s, ns))
    return None, writes, (new if new != old else None), rep["waiting"]


def apply_folders(user, tiles):
    """List the tiles' titles in HOME's files (list_titles) and run fill_folders on them, in `user` (the Azahar user dir); the stamp records what was filed. HOME must be stopped.
    -> placed | nothing | waiting | unknown format.
    `waiting`: nothing changed and some wanted title can not be in HOME's list yet (HOME has not written its files)."""
    status, writes, stamp, waiting = _plan(user, tiles)
    if status:
        return status
    for path, data in writes:
        _replace(path, data)
    if stamp is not None:
        stamp_path = os.path.join(user, FOLDER_STAMP)
        write_json(stamp_path, {"placed": stamp})
        _own(stamp_path, user)
    if writes:
        return "placed"
    return "waiting" if waiting else "nothing"


def listed(user, tid):
    """True when HOME's SaveData.dat and Cache.dat both list `tid` (hex string or int)."""
    s, _ = find(user)
    cp = os.path.join(os.path.dirname(s), "Cache.dat") if s else None
    if not cp or not os.path.isfile(cp):
        return False
    t = int(tid, 16) if isinstance(tid, str) else tid
    return t in _slots(open(s, "rb").read()) and t in _cache_ids(open(cp, "rb").read())


def apply(user, tid):
    s, l = find(user)
    if not s or not l:
        return "waiting"
    sd, ld = open(s, "rb").read(), open(l, "rb").read()
    try:
        if is_first(sd, ld, int(tid, 16) if isinstance(tid, str) else tid):
            return "first"
        ns, nl = place_first(sd, ld, int(tid, 16) if isinstance(tid, str) else tid)
    except NotReady:
        return "waiting"
    except Unknown:
        return "unknown format"
    for path, data in ((s, ns), (l, nl)):
        _replace(path, data)
    return "placed"


def refresh_icons(user, tids):
    """An updated applet keeps its old tile: HOME shows the SMDH it cached for the title (CacheD.dat, one SMDH_SIZE slot per slot of Cache.dat) and does not
    look at the installed title again. Empty those slots for `tids` only (HOME refills an empty slot from the title, the state `prime` leaves a new one in);
    every other slot, the title list and the layout files stay as they are. Run with HOME stopped.
    -> refreshed | nothing | waiting (HOME has not written its files yet) | unknown format (a size is not HOME's: nothing written)"""
    s, _ = find(user)
    if not s:
        return "waiting"
    d = os.path.dirname(s)
    cache, cached = os.path.join(d, "Cache.dat"), os.path.join(d, "CacheD.dat")
    if not (os.path.isfile(cache) and os.path.isfile(cached)):
        return "waiting"
    c, data = open(cache, "rb").read(), open(cached, "rb").read()
    if len(c) != CACHE_SIZE or len(data) != CACHEDAT_SIZE:
        return "unknown format"
    want = {int(t, 16) if isinstance(t, str) else t for t in tids} - {EMPTY}
    hit = [i for i in range(SLOTS) if struct.unpack_from("<Q", c, 8 + 16 * i)[0] in want]
    if not hit:
        return "nothing"
    new = bytearray(data)
    for i in hit:
        new[i * SMDH_SIZE:(i + 1) * SMDH_SIZE] = bytes(SMDH_SIZE)
    if bytes(new) != data:
        _replace(cached, bytes(new))
        return "refreshed"
    return "nothing"


def _own(path, ref):
    st = os.stat(ref)
    os.chown(path, st.st_uid, st.st_gid)


def synth(tid):
    """The three files of HOME's SD extdata as HOME itself makes them at its first start, with `tid` known and first: (SaveData.dat, Cache.dat).
    CacheD.dat (the icon cache) is the same size of zeros. Built from the slot/position tables above; no captured HOME bytes."""
    s = bytearray(SAVE_SIZE)
    struct.pack_into("<II", s, 0, 4, 0)
    for i in range(SLOTS):
        struct.pack_into("<Q", s, SLOT0 + 8 * i, EMPTY)
        s[0xB48 + i] = 1
    for i in range(SAVE_POS, 0x12C8):
        s[i] = 0xFF
    struct.pack_into("<Q", s, SLOT0, tid)
    struct.pack_into("<H", s, SAVE_POS, 0)
    c = bytearray(CACHE_SIZE)
    struct.pack_into("<II", c, 0, 1, 0)
    for i in range(SLOTS):
        struct.pack_into("<QQ", c, 8 + 16 * i, EMPTY, 0)
    struct.pack_into("<QQ", c, 8, tid, 0x100000000)
    return bytes(s), bytes(c)


def prime(user, tid):
    """HOME has just started for the first time and written Launcher.dat (system apps) but not yet its SD layout (that waits for the first-run
    dialogs). Shift Launcher.dat's positions up by one and write the SD extdata with `tid` known at position 0. Run with HOME stopped.
    -> primed | has layout (HOME already wrote its own: use apply) | waiting | unknown format"""
    s, l = find(user)
    if s:
        return "has layout"
    lp = glob.glob(os.path.join(user, "nand", "data", "*", "sysdata", "000200??", "00000000", "Launcher.dat"))
    sd = glob.glob(os.path.join(user, "sdmc", "Nintendo 3DS", "*", "*"))
    if not lp or not sd:
        return "waiting"
    lp, sd = sorted(lp)[0], sorted(sd)[0]
    region = lp.split(os.sep)[-3][-2:]
    ld = open(lp, "rb").read()
    try:
        _check(ld, LAUNCHER_SIZE, LAUNCHER_POS)
    except Unknown:
        return "unknown format"
    if tid in _slots(ld):
        return "unknown format"
    nl = bytearray(ld)
    for i in range(SLOTS):
        p = struct.unpack_from("<H", nl, LAUNCHER_POS + 2 * i)[0]
        if p != NONE:
            struct.pack_into("<H", nl, LAUNCHER_POS + 2 * i, p + 1)
    ext = os.path.join(sd, "extdata", "00000000", "000000" + region)
    os.makedirs(os.path.join(ext, "user"), exist_ok=True)
    os.makedirs(os.path.join(ext, "boss"), exist_ok=True)
    save, cache = synth(tid)
    for name, data in (("icon", bytes(4)), ("metadata", struct.pack("<IIII", 0xFFFFFFFF, 0, 3, 0)), ("user/Cache.dat", cache), ("user/SaveData.dat", save)):
        open(os.path.join(ext, name), "wb").write(data)
    with open(os.path.join(ext, "user", "CacheD.dat"), "wb") as f:
        f.truncate(CACHEDAT_SIZE)
    tmp = lp + ".new"  # atomic: a power cut mid-write never leaves HOME a torn Launcher.dat
    open(tmp, "wb").write(bytes(nl))
    os.chmod(tmp, os.stat(lp).st_mode & 0o777)
    os.replace(tmp, lp)
    for root, dirs, files in os.walk(ext):
        for n in dirs + files:
            _own(os.path.join(root, n), user)
    _own(ext, user)
    return "primed"


def write_json(path, obj):
    """tmp file beside `path`, then os.replace: a power cut or a full card never leaves a torn file."""
    tmp = path + ".new"
    try:
        with open(tmp, "w") as f:
            json.dump(obj, f, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _stamp(user):
    try:
        st = json.load(open(os.path.join(user, STAMP)))
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


@contextlib.contextmanager
def _layout_lock(user):
    """One HOME stop/patch/start at a time: the first-boot watcher and the folder watcher both do it."""
    f = open(os.path.join(user, "eternalos-layout.lock"), "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield
    finally:
        f.close()


def _systemctl(*args):
    subprocess.run(list(args), check=False)


def pending(user, tiles):
    """-> (would change HOME's files, [titles that can not be put in HOME's list yet]); reads only."""
    status, writes, _, waiting = _plan(user, tiles)
    return (False, sorted(tiles)) if status == "waiting" else (False, []) if status else (bool(writes), waiting)


def watch_folders(user, tiles, timeout=600, step=3, run=None):
    """Boot: once HOME's files are there and quiet (size and mtime stable), stop HOME, list the new titles in its files and file them into the folders, start HOME
    again (one restart, only when something changes). HOME never lists a title by itself while it runs (only when a tile is launched), so nothing waits for it; the
    wait is for HOME's own files (its first start) and, up to the timeout, for what can not be listed yet. `run` = systemctl, injected by tests."""
    run = run or _systemctl
    end, last = time.time() + timeout, None
    while True:
        change, waiting = pending(user, tiles)
        s, _ = find(user)
        stable = s and last == (s, os.path.getmtime(s))
        last = (s, os.path.getmtime(s)) if s else None
        if change and stable and (not waiting or time.time() >= end):
            with _layout_lock(user):
                run("systemctl", "stop", "kiosk")
                try:
                    r = apply_folders(user, tiles)
                finally:
                    run("systemctl", "start", "kiosk")
            print("folders", r)
            return r
        if not change and not waiting:
            return "nothing"
        if time.time() >= end:
            print("folders: HOME's files not ready for", len(waiting), "titles")
            return "waiting"
        time.sleep(step)


def watch(user, tid, timeout=1800, step=3):
    """First boot: HOME starts and writes Launcher.dat within seconds; stop it, prime/patch the layout, start it again. Once per title.
    A card whose HOME already wrote its SD layout (an update, a restored card) gets the in-place patch instead."""
    st = _stamp(user)
    if st.get(KEY, {}).get(tid):
        print(tid, "layout already applied"); return 0
    end = time.time() + timeout
    seen = None
    while time.time() < end:
        lp = glob.glob(os.path.join(user, "nand", "data", "*", "sysdata", "000200??", "00000000", "Launcher.dat"))
        size = os.path.getsize(lp[0]) if lp else None
        if size == LAUNCHER_SIZE and seen == (lp[0], size):      # same size on two polls: HOME is done writing it
            with _layout_lock(user):
                subprocess.run(["systemctl", "stop", "kiosk"], check=False)
                r = prime(user, int(tid, 16))
                if r == "has layout":
                    r = apply(user, tid)
                print(tid, r)
                if r != "waiting":
                    st.setdefault(KEY, {})[tid] = r
                    write_json(os.path.join(user, STAMP), st)
                    _own(os.path.join(user, STAMP), user)
                subprocess.run(["systemctl", "start", "kiosk"], check=False)
            if r != "waiting":
                return 0
        seen = (lp[0], size) if lp else None
        time.sleep(step)
    print(tid, "HOME never wrote its layout"); return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "apply":
        print(apply(a[1], a[2]))
    elif len(a) == 3 and a[0] == "listed":
        print(listed(a[1], a[2]))
    elif len(a) == 3 and a[0] == "watch":
        sys.exit(watch(a[1], a[2]))
    else:
        sys.exit(__doc__)
