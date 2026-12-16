#!/usr/bin/env python3
"""Write a tiny homebrew .nds of our own for the mailbox test: the ARM9 image holds a finished mailbox block (melonds/eternalos/mailbox.h layout)
with the request line {"id":7,"cmd":"ping"} already in it, and three instructions that bump req_seq and spin. Nothing from any commercial
title. usage: mkmbx.py OUT.nds"""
import struct, sys

def crc16(b, v=0xFFFF):
    for x in b:
        v ^= x
        for _ in range(8): v = (v >> 1) ^ (0xA001 if v & 1 else 0)
    return v

BLK = 0x100; REQ = b'{"id":7,"cmd":"ping"}'; REQCAP, REPCAP = 256, 1024
arm9 = bytearray(BLK + 64 + REQCAP + REPCAP)
arm9[0:20] = struct.pack("<5I", 0xE59F0008,   # ldr r0, [pc, #8]   -> literal at +0x10
                          0xE3A01001,         # mov r1, #1
                          0xE5801014,         # str r1, [r0, #20]  (req_seq)
                          0xEAFFFFFE,         # b .
                          0x02000000 + BLK)   # the block's address
arm9[BLK:BLK + 8] = b"ETOSMBX1"
struct.pack_into("<IIII", arm9, BLK + 8, 1, REQCAP, REPCAP, 0)      # version, caps, req_seq = 0
struct.pack_into("<I", arm9, BLK + 24, len(REQ))                   # req_len
arm9[BLK + 64:BLK + 64 + len(REQ)] = REQ
arm9 = bytes(arm9); arm7 = struct.pack("<I", 0xEAFFFFFE)
h = bytearray(0x200)
h[0:12] = b"ETERNLMBX\0\0\0"; h[12:16] = b"DMBX"; h[16:18] = b"01"
struct.pack_into("<IIII", h, 0x20, 0x200, 0x02000000, 0x02000000, len(arm9))
a7off = (0x200 + len(arm9) + 0x1FF) & ~0x1FF
struct.pack_into("<IIII", h, 0x30, a7off, 0x02380000, 0x02380000, len(arm7))
total = max(a7off + 0x200, 0x2000)  # melonDS refuses ROMs under 4 KiB
struct.pack_into("<I", h, 0x80, total); struct.pack_into("<I", h, 0x84, 0x200)
struct.pack_into("<H", h, 0x15E, crc16(h[:0x15E]))
rom = bytes(h) + arm9 + bytes(a7off - 0x200 - len(arm9)) + arm7 + bytes(total - a7off - len(arm7))
open(sys.argv[1], "wb").write(rom)
