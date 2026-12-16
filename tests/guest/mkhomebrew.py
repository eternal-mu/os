#!/usr/bin/env python3
"""Write a tiny homebrew-style .nds of our own: a 512-byte header + an ARM9 payload that spins forever and an ARM7 stub.
Enough for melonDS's direct boot to start it; it contains nothing from any commercial title. usage: mkhomebrew.py OUT.nds [counter]
"counter": the ARM9 payload counts to 1.2e7 (a few seconds), then sets the 32-bit word at main RAM +0x100 to 1 and spins (RetroAchievements headless test)."""
import struct, sys


def crc16(b, v=0xFFFF):
    for x in b:
        v ^= x
        for _ in range(8): v = (v >> 1) ^ (0xA001 if v & 1 else 0)
    return v


arm9 = struct.pack("<I", 0xEAFFFFFE)            # b .
if len(sys.argv) > 2 and sys.argv[2] == "counter":
    arm9 = struct.pack("<11I", 0xE3A00000, 0xE59F1018, 0xE59F2018, 0xE2800001, 0xE1500002, 0x1AFFFFFC, 0xE3A03001, 0xE5813000, 0xEAFFFFFE, 0x02000100, 12000000)
    # mov r0,#0; ldr r1,=0x02000100; ldr r2,=1.2e7; loop: add r0,r0,#1; cmp r0,r2; bne loop; mov r3,#1; str r3,[r1]; b .
arm7 = struct.pack("<I", 0xEAFFFFFE)
h = bytearray(0x200)
h[0:12] = b"ETERNLTEST\0\0"; h[12:16] = b"DTST"; h[16:18] = b"01"
struct.pack_into("<IIII", h, 0x20, 0x200, 0x02000000, 0x02000000, len(arm9))     # arm9 rom off, entry, ram addr, size
struct.pack_into("<IIII", h, 0x30, 0x400, 0x02380000, 0x02380000, len(arm7))     # arm7
struct.pack_into("<I", h, 0x80, 0x800)                                            # total size
struct.pack_into("<I", h, 0x84, 0x200)                                            # header size
struct.pack_into("<H", h, 0x15E, crc16(h[:0x15E]))
rom = bytes(h) + arm9 + bytes(0x400 - 0x204) + arm7 + bytes(0x800 - 0x404)
rom += bytes(0x10000 - len(rom))   # melonDS refuses a cart under 4 KiB (NDSCart::ParseROM); padding keeps the header untouched
open(sys.argv[1], "wb").write(rom)
