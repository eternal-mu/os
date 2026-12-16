#!/usr/bin/env python3
"""Put our own title first in HOME's icon grid (docs/image.md "Applets: where HOME shows the tile").
  home_layout.py apply <azahar-emu user dir> <title id>     patch once, print waiting | placed | first | unknown format
  home_layout.py watch <azahar-emu user dir> <title id>     first boot: wait for HOME's first start to write its layout, patch it, restart HOME once
HOME (Nintendo's own code, run by Azahar) appends a title it has not seen before to the end of its grid, behind the system apps, and writes its
layout at its first start. Two files hold it, each 360 title-id slots (u64, from 0x8) and a grid position per slot (u16, 0xFFFF = none):
SaveData.dat (SD extdata 0000008F/009?/00A?, the titles on the card) and Launcher.dat (NAND sysdata/0002008F, the system apps). The positions
are only a sort key (HOME draws the game card slot itself as the second tile), so "first" is: ours = 0, every other position + 1. HOME reads
the files at its start, so it has to be restarted once after the patch; the user's own moves are never touched again (a stamp, see watch)."""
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
STAMP = "eternalos-applets.json"
KEY = "home_layout"


class NotReady(Exception):
    """HOME has not listed the title yet (its first start has not written the layout)."""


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


def find(user):
    """(SaveData.dat, Launcher.dat) paths under the Azahar user dir, None where HOME has not made them. HOME's extdata id and the id0/id1 dirs vary."""
    s = glob.glob(os.path.join(user, "sdmc", "Nintendo 3DS", "*", "*", "extdata", "00000000", "*", "user", "SaveData.dat"))
    l = glob.glob(os.path.join(user, "nand", "data", "*", "sysdata", "0002008F", "00000000", "Launcher.dat"))
    l = l or glob.glob(os.path.join(user, "nand", "data", "*", "sysdata", "000200*", "00000000", "Launcher.dat"))
    return (sorted(s)[0] if s else None), (sorted(l)[0] if l else None)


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
        tmp = path + ".new"
        open(tmp, "wb").write(data)
        os.chmod(tmp, os.stat(path).st_mode & 0o777)
        os.replace(tmp, path)
        st = os.stat(os.path.dirname(path))
        os.chown(path, st.st_uid, st.st_gid)
    return "placed"


def _stamp(user):
    try:
        return json.load(open(os.path.join(user, STAMP)))
    except (OSError, ValueError):
        return {}


def watch(user, tid, timeout=1800, step=5):
    """First boot: HOME starts, lists the new title, writes the layout; patch it with HOME stopped, start HOME again. Once per title."""
    st = _stamp(user)
    if st.get(KEY, {}).get(tid):
        print(tid, "layout already applied"); return 0
    end = time.time() + timeout
    while time.time() < end:
        s, l = find(user)
        if s and l:
            try:
                sd, ld = open(s, "rb").read(), open(l, "rb").read()
                ready = int(tid, 16) in _slots(sd) and len(sd) == SAVE_SIZE
            except OSError:
                ready = False
            if ready:
                subprocess.run(["systemctl", "stop", "kiosk"], check=False)
                r = apply(user, tid)
                print(tid, r)
                if r in ("placed", "first", "unknown format"):
                    st.setdefault(KEY, {})[tid] = r
                    json.dump(st, open(os.path.join(user, STAMP), "w"), indent=1, sort_keys=True)
                    os.chown(os.path.join(user, STAMP), os.stat(user).st_uid, os.stat(user).st_gid)
                    subprocess.run(["systemctl", "start", "kiosk"], check=False)
                    return 0
                subprocess.run(["systemctl", "start", "kiosk"], check=False)
        time.sleep(step)
    print(tid, "HOME never wrote its layout"); return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 3 and a[0] == "apply":
        print(apply(a[1], a[2]))
    elif len(a) == 3 and a[0] == "watch":
        sys.exit(watch(a[1], a[2]))
    else:
        sys.exit(__doc__)
