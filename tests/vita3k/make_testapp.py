#!/usr/bin/env python3
"""Builds EternalOS's own test app for the Vita home spike (docs/spikes/vita-home.md).

The app is a tiny 32-bit ARM executable made here from scratch: it has one import, the call that ends
the process, and calls it at once. Starting it from the home and getting back to the home shows the
launch and return path works. Nothing in the file comes from a console vendor.

    python3 tests/vita3k/make_testapp.py --vpk out.vpk
    python3 tests/vita3k/make_testapp.py --dir ux0/app/ETRN00001
"""
import argparse
import os
import struct
import sys
import zipfile
import zlib

TITLE_ID = "ETRN00001"
TITLE = "EternalOS test app"

BASE = 0x81000000
ET_SCE_EXEC = 0xFE00
EM_ARM = 40
PT_LOAD = 1
PF_RX = 5
LIB_NAME = "SceLibKernel"
LIB_NID = 0xCAE9ACE6
FUNC_NID_EXIT_PROCESS = 0x7595D9AA


def build_sfo(entries):
    """entries: {key: str|int}. Returns the bytes of a parameter file."""
    keys = sorted(entries)
    key_table = b""
    data_table = b""
    index = b""
    for key in keys:
        value = entries[key]
        if isinstance(value, int):
            fmt, data, length, max_len = 0x0404, struct.pack("<I", value), 4, 4
        else:
            raw = value.encode("utf-8") + b"\0"
            max_len = max(len(raw), 8)
            max_len = (max_len + 3) & ~3
            fmt, data, length = 0x0204, raw.ljust(max_len, b"\0"), len(raw)
        index += struct.pack("<HHIII", len(key_table), fmt, length, max_len, len(data_table))
        key_table += key.encode("ascii") + b"\0"
        data_table += data
    key_table = key_table.ljust((len(key_table) + 3) & ~3, b"\0")
    key_off = 20 + len(index)
    data_off = key_off + len(key_table)
    head = struct.pack("<4sIIII", b"\0PSF", 0x101, key_off, data_off, len(keys))
    return head + index + key_table + data_table


def build_elf():
    """One executable segment with the code, one import and the module description."""
    # layout inside the segment (offsets from BASE)
    code_off = 0x04  # a start offset of 0 means no start
    stub_off = 0x10
    nid_off = 0x20
    entry_off = 0x24
    name_off = 0x30
    imp_off = 0x40
    info_off = 0x80
    end_off = info_off + 0x5C

    def abs_(off):
        return BASE + off

    seg = bytearray(end_off)
    # module_start: mov r0, #0 ; b stub (an unconditional branch, 24-bit word offset from pc+8)
    branch = (stub_off - (code_off + 4 + 8)) // 4
    struct.pack_into("<II", seg, code_off, 0xE3A00000, 0xEA000000 | (branch & 0x00FFFFFF))
    # the stub is 16 bytes the loader rewrites
    struct.pack_into("<I", seg, nid_off, FUNC_NID_EXIT_PROCESS)
    struct.pack_into("<I", seg, entry_off, abs_(stub_off))
    seg[name_off:name_off + len(LIB_NAME) + 1] = LIB_NAME.encode() + b"\0"
    # 0x34-byte import record
    struct.pack_into("<HHHHHHIIIIIIIIII", seg, imp_off, 0x34, 1, 0, 1, 0, 0,
                     0, LIB_NID, abs_(name_off), 0, abs_(nid_off), abs_(entry_off), 0, 0, 0, 0)
    # module info, 0x5C bytes
    name = b"etrn_test"
    struct.pack_into("<HH27sB", seg, info_off, 0, 0x0101, name.ljust(27, b"\0"), 0)
    struct.pack_into("<IIIIII", seg, info_off + 0x20, 0, 0, 0, imp_off, imp_off + 0x34, 0x4554524E)
    struct.pack_into("<IIII", seg, info_off + 0x38, 0, 0, 0, code_off)  # tls (3), module_start
    struct.pack_into("<IIIII", seg, info_off + 0x48, 0, 0, 0, 0, 0)  # stop, exidx, extab (all absent)

    ehsize, phsize = 52, 32
    seg_file_off = 0x100
    ehdr = b"\x7fELF" + bytes([1, 1, 1, 0]) + b"\0" * 8
    ehdr += struct.pack("<HHIIIIIHHHHHH", ET_SCE_EXEC, EM_ARM, 1, info_off, ehsize, 0, 0,
                        ehsize, phsize, 1, 0, 0, 0)
    phdr = struct.pack("<IIIIIIII", PT_LOAD, seg_file_off, BASE, BASE, len(seg), len(seg), PF_RX, 0x1000)
    out = bytearray(ehdr + phdr)
    out = out.ljust(seg_file_off, b"\0")
    out += seg
    return bytes(out)


def build_self(elf):
    """Wraps the executable in a plain (unencrypted, uncompressed) SELF header, the form the emulator loads."""
    phoff, = struct.unpack_from("<I", elf, 28)
    phnum, = struct.unpack_from("<H", elf, 44)
    phdrs = elf[phoff:phoff + 32 * phnum]
    segs = []
    for i in range(phnum):
        _, p_off, _, _, filesz, _, _, _ = struct.unpack_from("<IIIIIIII", phdrs, 32 * i)
        segs.append(elf[p_off:p_off + filesz])
    appinfo_off, elf_off, phdr_off, info_off, ver_off = 0x80, 0xA0, 0xE0, 0x100, 0x100 + 32 * phnum
    header_len = 0x200
    data = bytearray()
    infos = b""
    for seg in segs:
        infos += struct.pack("<QQQQ", header_len + len(data), len(seg), 1, 2)
        data += seg.ljust((len(seg) + 15) & ~15, b"\0")
    total = header_len + len(data)
    head = struct.pack("<IIHHI", 0x00454353, 3, 0, 1, 0x80 + 0x20)
    head += struct.pack("<14Q", header_len, len(elf), total, 0, 0, appinfo_off, elf_off, phdr_off, 0,
                        info_off, ver_off, 0, 0, 0)
    appinfo = struct.pack("<QIIQQ", 0x2F00000000000001, 0, 4, 0, 0)  # an app of no particular authority
    out = bytearray(head + appinfo)
    out = out.ljust(elf_off, b"\0") + elf[:52]
    out = out.ljust(phdr_off, b"\0") + phdrs
    out = out.ljust(info_off, b"\0") + infos
    out = out.ljust(header_len, b"\0")
    return bytes(out + data)


def build_png(size=128, rgb=(0x1E, 0x6F, 0xD9), height=None):
    """A plain picture with a lighter inner rectangle; square unless a height is given."""
    height = height or size
    light = bytes(min(255, c + 90) for c in rgb)
    plain = bytes(rgb)
    x0, x1 = size // 4, size - size // 4
    edge = b"\0" + plain * size
    mid = b"\0" + plain * x0 + light * (x1 - x0) + plain * (size - x1)
    rows = [mid if height // 4 <= y < height - height // 4 else edge for y in range(height)]
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", raw) + chunk(b"IEND", b""))


TEMPLATE = """<?xml version="1.0" encoding="utf-8"?>
<livearea style="a1" format-ver="01.00" content-rev="1">
  <livearea-background>
    <image>bg0.png</image>
  </livearea-background>
  <gate>
    <startup-image>gate.png</startup-image>
  </gate>
  <frame id="frame1">
    <liveitem default="on">
      <text valign="top" width="800">
        <str size="22" color="#c0c0c0">%s</str>
      </text>
    </liveitem>
  </frame>
</livearea>
""" % TITLE


def files():
    """The app's files as {path: bytes}."""
    sfo = build_sfo({
        "APP_VER": "01.00", "ATTRIBUTE": 0, "CATEGORY": "gd",
        "CONTENT_ID": "IV0000-%s_00-0000000000000000" % TITLE_ID,
        "PSP2_SYSTEM_VER": 0x03600000, "STITLE": TITLE, "TITLE": TITLE, "TITLE_ID": TITLE_ID,
    })
    return {"eboot.bin": build_self(build_elf()), "sce_sys/param.sfo": sfo, "sce_sys/icon0.png": build_png(),
            "sce_sys/livearea/contents/template.xml": TEMPLATE.encode("utf-8"),
            "sce_sys/livearea/contents/bg0.png": build_png(840, (0x0B, 0x2A, 0x5C), 500),
            "sce_sys/livearea/contents/gate.png": build_png(280, (0x1E, 0x6F, 0xD9), 158)}


def write_dir(dest):
    for rel, data in files().items():
        path = os.path.join(dest, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(data)


def write_vpk(dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
        for rel, data in files().items():
            z.writestr(rel, data)


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--vpk", help="write an installable package here")
    ap.add_argument("--dir", help="write the app's files into this folder")
    args = ap.parse_args(argv)
    if not (args.vpk or args.dir):
        ap.error("give --vpk or --dir")
    if args.vpk:
        write_vpk(args.vpk)
    if args.dir:
        write_dir(args.dir)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
