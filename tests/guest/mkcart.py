#!/usr/bin/env python3
"""A tiny synthetic decrypted 3DS cart image (NCSD wrapping one NoCrypto NCCH with an ExeFS `icon` file) and a homebrew-style .nds with a banner.
Our own bytes: nothing from any commercial title. Used by the unit tests and the VM check.
  mkcart.py OUT.3ds [PROGRAM_ID_HEX16] [TITLE]      write a cart (default id 0004000000dd0001)
  mkcart.py --nds OUT.nds [TITLE]                   write a .nds whose banner carries TITLE"""
import struct, sys

MU = 0x200


def smdh(title, color=0xF800):
    """SMDH with `title` as the English short/long description and a flat 48x48 RGB565 large icon."""
    d = bytearray(0x36C0)
    d[0:4] = b"SMDH"
    for lang in range(16):
        base = 8 + lang * 0x200
        d[base:base + 0x80] = title.encode("utf-16-le")[:0x7E].ljust(0x80, b"\0")
        d[base + 0x80:base + 0x180] = title.encode("utf-16-le")[:0xFE].ljust(0x100, b"\0")
        d[base + 0x180:base + 0x200] = "EternalOS test".encode("utf-16-le").ljust(0x80, b"\0")
    struct.pack_into("<2304H", d, 0x24C0, *([color] * 2304))
    return bytes(d)


def ncch(program_id, title, payload=b"\x00" * 0x200):
    """Decrypted NCCH: header, ExeFS holding `icon` (SMDH) and `.code`, no RomFS."""
    icon = smdh(title)
    pad = lambda b, n=MU: b + b"\0" * (-len(b) % n)
    exefs = bytearray(MU)
    exefs[0:8] = b"icon\0\0\0\0"; struct.pack_into("<II", exefs, 8, 0, len(icon))
    code_off = (len(icon) + 0x1FF) // 0x200 * 0x200
    exefs[16:24] = b".code\0\0\0"; struct.pack_into("<II", exefs, 24, code_off, len(payload))
    body = pad(bytes(exefs) + pad(icon) + payload)
    ex_units = len(body) // MU
    h = bytearray(MU)
    h[0x100:0x104] = b"NCCH"
    struct.pack_into("<I", h, 0x104, (MU + len(body)) // MU)
    h[0x108:0x110] = program_id.to_bytes(8, "little")
    h[0x118:0x120] = program_id.to_bytes(8, "little")
    h[0x150:0x160] = b"CTR-P-ETERNALOS".ljust(16, b"\0")
    h[0x188 + 7] = 0x04                        # NoCrypto
    struct.pack_into("<II", h, 0x1A0, 1, ex_units)
    return bytes(h) + body


def cart(program_id=0x0004000000DD0001, title="Eternalos Test", payload=b"\x00" * 0x200):
    app = ncch(program_id, title, payload)
    h = bytearray(MU)
    h[0x100:0x104] = b"NCSD"
    struct.pack_into("<I", h, 0x104, (0x200 + len(app)) // MU)
    struct.pack_into("<II", h, 0x120, 1, len(app) // MU)
    return bytes(h) + app


def nds(title="Eternalos Test"):
    """Homebrew .nds with a version-1 banner (English title, flat blue 32x32 icon)."""
    def crc16(b, v=0xFFFF):
        for x in b:
            v ^= x
            for _ in range(8): v = (v >> 1) ^ (0xA001 if v & 1 else 0)
        return v
    ban = bytearray(0xA00)
    struct.pack_into("<H", ban, 0, 1)
    ban[0x20:0x220] = b"\x11" * 0x200
    struct.pack_into("<16H", ban, 0x220, 0, 0x7C00, *([0] * 14))
    for lang in range(6):
        ban[0x240 + lang * 0x100:0x240 + (lang + 1) * 0x100] = (title + "\nEternalOS test\nnobody").encode("utf-16-le")[:0xFE].ljust(0x100, b"\0")
    struct.pack_into("<H", ban, 2, crc16(bytes(ban[0x20:0x840])))
    arm9 = struct.pack("<I", 0xEAFFFFFE)
    h = bytearray(0x200)
    h[0:12] = b"ETERNLTEST\0\0"; h[12:16] = b"DTST"; h[16:18] = b"00"
    struct.pack_into("<IIII", h, 0x20, 0x200, 0x02000000, 0x02000000, len(arm9))
    struct.pack_into("<IIII", h, 0x30, 0x400, 0x02380000, 0x02380000, 4)
    struct.pack_into("<I", h, 0x68, 0x600)
    struct.pack_into("<I", h, 0x80, 0x600 + len(ban)); struct.pack_into("<I", h, 0x84, 0x200)
    struct.pack_into("<H", h, 0x15E, crc16(h[:0x15E]))
    rom = bytes(h) + arm9 + bytes(0x600 - 0x204) + bytes(ban)
    return rom


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "--nds":
        open(a[1], "wb").write(nds(*a[2:3]))
    else:
        open(a[0], "wb").write(cart(*([int(a[1], 16)] if len(a) > 1 else []), *a[2:3]))
