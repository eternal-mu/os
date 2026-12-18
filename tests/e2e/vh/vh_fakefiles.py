"""Stand-in system files, BIOS and games for the virtual handheld (docs/testing-virtual-handheld.md).

Everything here is invented: the bytes come from a keyed hash stream, so no file is derived from (or equal to) a real console file, and each
file says so in plain ASCII ("FAKE ... NOT A REAL") right after the few bytes a structural check looks at. They have the right names, sizes
and headers, which is all Connect (installer/site/lib/checkfiles.mjs, the Connect site's homes.ts) and the OS
(sysbridge/firstboot.py, modes/common/homes.py, usbbridge/gamecheck.py) ever look at: both check plausibility (name, size, header word, key-line shape), never a hash or a
signature. So no test key or allowlist exists anywhere, and none is needed; `tests/unit/test_vh_guard.py` keeps it that way.

A fake home cannot boot: the 3DS packages are not encrypted packages and the DS and DSi BIOS are noise. That is the point of the test:
EternalOS must say so in its own words and never crash.

    python3 tests/e2e/vh/fakefiles.py OUT_DIR [--homes ds,dsi,3ds]      writes OUT_DIR/{ds,dsi,3ds}/ (the folders a user picks in Connect) and OUT_DIR/games/
"""
import hashlib
import json
import os
import struct
import sys

MARK = b"ETERNALOS-VIRTUAL-HANDHELD FAKE FILE - NOT A REAL SYSTEM FILE, NOT A REAL DUMP, GENERATED FOR TESTS. "
MIB = 1024 * 1024
HOMES = ("ds", "dsi", "3ds")
OPTIONAL = ("psp",)   # picked in Connect like a home, but not a home the OS counts: the PSP system update (EBOOT.PBP) is optional


def stream(name, size, head=b""):
    """size bytes: head, then MARK repeated for the first 512 bytes after it, then a SHA-256 counter stream keyed with the file name."""
    out = bytearray(head)
    out += (MARK * (512 // len(MARK) + 1))[:512]
    n = 0
    while len(out) < size:
        out += hashlib.sha256(b"vh-fake|" + name.encode() + b"|" + str(n).encode()).digest()
        n += 1
    return bytes(out[:size])


def _write(root, rel, data):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return {"path": rel.replace(os.sep, "/"), "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def _write_big(root, rel, size, head=b""):
    """A big file without holding it in memory: the marker block, then the keyed stream in 1 MiB pieces."""
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    h = hashlib.sha256()
    first = stream(rel, min(size, MIB), head)
    with open(p, "wb") as f:
        f.write(first)
        h.update(first)
        done = len(first)
        while done < size:
            piece = stream(rel + "#%d" % done, min(MIB, size - done))
            f.write(piece)
            h.update(piece)
            done += len(piece)
    return {"path": rel.replace(os.sep, "/"), "size": size, "sha256": h.hexdigest()}


def ds_files(root, base="ds"):
    """The DS home's picker folder: ARM9 and ARM7 BIOS and the firmware (sizes the home accepts: 4096, 16384, 131072/262144/524288)."""
    return [_write(root, base + "/bios9.bin", stream("bios9", 4096)),
            _write(root, base + "/bios7.bin", stream("bios7", 16384)),
            _write(root, base + "/firmware.bin", stream("firmware", 262144))]


def dsi_files(root, base="dsi", nand_mib=128):
    """The DSi home's picker folder: the shared DS pair is reused from the DS folder when that is picked too; the 128 MiB minimum NAND is the one big fake."""
    return [_write(root, base + "/bios9.bin", stream("bios9", 4096)),
            _write(root, base + "/bios7.bin", stream("bios7", 16384)),
            _write(root, base + "/bios9i.bin", stream("bios9i", 65536)),
            _write(root, base + "/bios7i.bin", stream("bios7i", 65536)),
            _write(root, base + "/firmware.bin", stream("dsi-firmware", 262144)),
            _write_big(root, base + "/nand.bin", nand_mib * MIB)]


def n3ds_files(root, base="3ds"):
    """The 3DS home's picker folder: sysdata/aes_keys.txt (name=hex lines) and firmware/*.cia (first word 0x2020, at least 64 KiB)."""
    keys = "".join("fake_key_%d=%s\n" % (i, hashlib.sha256(b"vh-fake-key|%d" % i).hexdigest()[:32]) for i in range(6))
    keys = "# FAKE: not real keys, generated for tests\n" + keys
    return [_write(root, base + "/sysdata/aes_keys.txt", keys.encode()),
            _write(root, base + "/firmware/fake-home-menu.cia", stream("cia-home", 96 * 1024, struct.pack("<I", 0x2020))),
            _write(root, base + "/firmware/fake-system-settings.cia", stream("cia-settings", 80 * 1024, struct.pack("<I", 0x2020)))]


def psp_files(root, base="psp"):
    """The PSP step's picker folder: psp/EBOOT.PBP, 1 MiB to 256 MiB, a PBP header with ascending section offsets and "PSAR" at DATA.PSAR (site psp.ts, homes.py RANGES)."""
    data = bytearray(stream("psp-eboot", 3 * MIB // 2))
    data[0:4] = b"\0PBP"
    struct.pack_into("<I", data, 4, 0x00010000)
    for i, off in enumerate((0x28, 0x40, 0x60, 0x80, 0xa0, 0xc0, 0xe0, 0x100)):
        struct.pack_into("<I", data, 8 + i * 4, off)
    data[0x100:0x104] = b"PSAR"
    return [_write(root, base + "/EBOOT.PBP", bytes(data))]


def games(root, base="games", left_over_mib=0, folders=False):
    """Stand-in homebrew-style games, headers the device's own game check accepts (usbbridge/gamecheck.py): a DS file, a 3DS homebrew and a NES-style file.
    left_over_mib > 0 adds one sparse file of that size so the Connect page has something that does not fit before the first start (900 MiB limit).
    folders=True lays them out the way a user's ROM folder looks (<base>/Roms/<SYSTEM>/file, plus a text file that is not a game), for Connect's
    "Choose a games folder": gamemeta sorts the files by system from their headers and folder names."""
    nds = bytearray(stream("fake-nds", 0x4000))
    nds[0:12] = b"FAKE TEST NDS"[:12]
    nds[0x12] = 0
    struct.pack_into("<IIII", nds, 0x20, 0x200, 0x2000000, 0, 0x1000)       # ARM9 offset, entry, load, size
    struct.pack_into("<IIII", nds, 0x30, 0x1200, 0x2380000, 0, 0x1000)      # ARM7
    nes = b"NES\x1a" + bytes([1, 1, 0, 0]) + bytes(8) + stream("fake-nes", 16384 + 8192)[: 16384 + 8192]
    d = (lambda sysname: f"{base}/Roms/{sysname}") if folders else (lambda sysname: base)
    out = [_write(root, d("DS") + "/fake-test-game.nds", bytes(nds)),
           _write(root, d("3DS") + "/fake-test-app.3dsx", b"3DSX" + stream("fake-3dsx", 8192 - 4)),
           _write(root, d("NES") + "/fake-test-game.nes", nes)]
    if folders:
        _write(root, f"{base}/Roms/readme.txt", b"not a game, Connect leaves it out\n")
    if left_over_mib:
        p = os.path.join(root, d("DS"), "fake-big-game.nds")
        with open(p, "wb") as f:
            f.write(bytes(nds))
            f.truncate(left_over_mib * MIB)
        out.append({"path": d("DS") + "/fake-big-game.nds", "size": left_over_mib * MIB, "sha256": None})
    return out


def generate(out, homes=HOMES, left_over_mib=0, folders=False):
    """Write the fakes under out/ and return the manifest {home: [files], games: [files], marker}."""
    m = {"marker": MARK.decode().strip(), "homes": {}}
    if "ds" in homes:
        m["homes"]["ds"] = ds_files(out)
    if "dsi" in homes:
        m["homes"]["dsi"] = dsi_files(out)
    if "3ds" in homes:
        m["homes"]["3ds"] = n3ds_files(out)
    if "psp" in homes:
        m["homes"]["psp"] = psp_files(out)
    m["games"] = games(out, left_over_mib=left_over_mib, folders=folders)
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(m, f, indent=1)
    return m


def _entry(src, root, name):
    p = os.path.join(root, name)
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return {"path": os.path.relpath(p, src), "size": os.path.getsize(p), "sha256": h.hexdigest()}


def real_files(src, out):
    """--real-files: the user's own files, read from a private folder with the same layout (ds/ dsi/ 3ds/ games/). Nothing is copied; the manifest just lists
    the folder with each file's size and SHA-256 (what the read-back compares against). `out` is where the manifest goes: a private results dir, never a repo."""
    m = {"marker": None, "homes": {}, "games": [], "source": os.path.abspath(src)}
    for h in HOMES + OPTIONAL:
        d = os.path.join(src, h)
        if os.path.isdir(d):
            m["homes"][h] = [_entry(src, r, f) for r, _, fs in os.walk(d) for f in sorted(fs)]
    g = os.path.join(src, "games")
    if os.path.isdir(g):
        m["games"] = [_entry(src, r, f) for r, _, fs in os.walk(g) for f in sorted(fs)]
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump(m, f, indent=1)
    return m


if __name__ == "__main__":
    args = sys.argv[1:]
    homes = HOMES
    if "--homes" in args:
        i = args.index("--homes")
        homes = tuple(args[i + 1].split(","))
        del args[i:i + 2]
    print(json.dumps(generate(args[0], homes), indent=1)[:400])
