#!/usr/bin/env python3
"""Write a tiny homebrew-style .nds of our own: a 512-byte header + an ARM9 payload that spins forever and an ARM7 stub.
Enough for melonDS's direct boot to start it; it contains nothing from any commercial title. usage: mkhomebrew.py OUT.nds [counter] [dsi]
"counter": the ARM9 payload counts to 1.2e7 (a few seconds), then sets the 32-bit word at main RAM +0x100 to 1 and spins (RetroAchievements headless test).
"dsi": a DSi-mode title instead: unit code 3, a 4 KiB header (TWL part zeroed), and a banner (a plain two-colour icon, the name "EternalOS Test"),
so tools/dsi-import can turn it into a DSi Menu tile (docs/ds-dsi-applets.md section 1, headless case b). Game code DTST; dsi-import sets the tile's own."""
import struct, sys


def crc16(b, v=0xFFFF):
    for x in b:
        v ^= x
        for _ in range(8): v = (v >> 1) ^ (0xA001 if v & 1 else 0)
    return v


def banner(name="EternalOS Test"):
    """A version-1 banner (0x840 bytes): 32x32 4-bit icon, 16-colour palette, the title in six languages (UTF-16, 0x100 bytes each)."""
    b = bytearray(0x840)
    struct.pack_into("<H", b, 0, 1)
    b[0x20:0x220] = bytes([0x11] * 0x100 + [0x22] * 0x100)                 # top half colour 1, bottom half colour 2
    struct.pack_into("<HH", b, 0x222, 0x7C00, 0x001F)                      # palette entry 0 is transparent (left 0): entries 1, 2 = blue, red (BGR555)
    for i in range(6): b[0x240 + i * 0x100: 0x240 + i * 0x100 + 2 * len(name)] = name.encode("utf-16-le")
    struct.pack_into("<H", b, 2, crc16(b[0x20:0x840]))
    return bytes(b)


def build(counter=False, dsi=False):
    arm9 = struct.pack("<I", 0xEAFFFFFE)            # b .
    if counter:
        arm9 = struct.pack("<11I", 0xE3A00000, 0xE59F1018, 0xE59F2018, 0xE2800001, 0xE1500002, 0x1AFFFFFC, 0xE3A03001, 0xE5813000, 0xEAFFFFFE, 0x02000100, 12000000)
        # mov r0,#0; ldr r1,=0x02000100; ldr r2,=1.2e7; loop: add r0,r0,#1; cmp r0,r2; bne loop; mov r3,#1; str r3,[r1]; b .
    arm7 = struct.pack("<I", 0xEAFFFFFE)
    hsize = 0x1000 if dsi else 0x200                # the DSi header (NTR 0x200 + TWL part) is 4 KiB; the first payload starts after it
    a9, a7, bn = hsize, hsize + 0x200, hsize + 0x400
    total = bn + 0x840 if dsi else 0x800
    h = bytearray(hsize)
    h[0:12] = b"ETERNLTEST\0\0"; h[12:16] = b"DTST"; h[16:18] = b"01"
    if dsi: h[0x12] = 3                              # unit code: DSi only
    struct.pack_into("<IIII", h, 0x20, a9 if dsi else 0x200, 0x02000000, 0x02000000, len(arm9))     # arm9 rom off, entry, ram addr, size
    struct.pack_into("<IIII", h, 0x30, a7 if dsi else 0x400, 0x02380000, 0x02380000, len(arm7))     # arm7
    if dsi: struct.pack_into("<I", h, 0x68, bn)      # banner offset
    struct.pack_into("<I", h, 0x80, total)           # total size
    struct.pack_into("<I", h, 0x84, hsize)           # header size
    struct.pack_into("<H", h, 0x15E, crc16(h[:0x15E]))
    if dsi:
        rom = bytes(h) + arm9 + bytes(a7 - a9 - len(arm9)) + arm7 + bytes(bn - a7 - len(arm7)) + banner()
    else:
        rom = bytes(h) + arm9 + bytes(0x400 - 0x204) + arm7 + bytes(0x800 - 0x404)
    if counter: rom += bytes(0x10000 - len(rom))     # melonDS refuses a cart under 8 KiB
    elif dsi: rom += bytes(0x2000 - len(rom))
    else: rom += bytes(0x10000 - len(rom))           # melonDS refuses a cart under 4 KiB (NDSCart::ParseROM): the plain 2 KiB homebrew never drew
    return rom


if __name__ == "__main__":
    open(sys.argv[1], "wb").write(build("counter" in sys.argv[2:], "dsi" in sys.argv[2:]))
