#!/usr/bin/env python3
"""Write a tiny homebrew-style .nds of our own: a 512-byte header + an ARM9 payload that spins forever and an ARM7 stub.
Enough for melonDS's direct boot to start it; it contains nothing from any commercial title. usage: mkhomebrew.py OUT.nds"""
import struct, sys


def crc16(b, v=0xFFFF):
    for x in b:
        v ^= x
        for _ in range(8): v = (v >> 1) ^ (0xA001 if v & 1 else 0)
    return v


arm9 = struct.pack("<I", 0xEAFFFFFE)            # b .
arm7 = struct.pack("<I", 0xEAFFFFFE)
h = bytearray(0x200)
h[0:12] = b"ETERNLTEST\0\0"; h[12:16] = b"DTST"; h[16:18] = b"01"
struct.pack_into("<IIII", h, 0x20, 0x200, 0x02000000, 0x02000000, len(arm9))     # arm9 rom off, entry, ram addr, size
struct.pack_into("<IIII", h, 0x30, 0x400, 0x02380000, 0x02380000, len(arm7))     # arm7
struct.pack_into("<I", h, 0x80, 0x800)                                            # total size
struct.pack_into("<I", h, 0x84, 0x200)                                            # header size
struct.pack_into("<H", h, 0x15E, crc16(h[:0x15E]))
rom = bytes(h) + arm9 + bytes(0x400 - 0x204) + arm7 + bytes(0x800 - 0x404)
open(sys.argv[1], "wb").write(rom)
