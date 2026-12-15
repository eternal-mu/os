#!/usr/bin/env python3
"""Install a decrypted .3ds (NCSD, partition 0) as an SD title so the HOME Menu lists it.
Writes sdmc/Nintendo 3DS/<id0>/<id1>/title/<hi>/<lo>/content/{00000000.tmd,00000000.app} with a synthetic TMD (Azahar does not check signatures/hashes).
usage: make_title.py game.3ds <azahar user dir>"""
import struct, sys, os
src, user = sys.argv[1:3]
f = open(src, 'rb')
hdr = f.read(0x200)
assert hdr[0x100:0x104] == b'NCSD'
off, size = struct.unpack_from('<II', hdr, 0x120)
f.seek(off * 0x200); app = f.read(size * 0x200)
assert app[0x100:0x104] == b'NCCH' and app[0x188 + 7] & 4, 'not a decrypted NCCH'
tid = app[0x118:0x120][::-1]  # program id, LE in header -> BE
hi, lo = tid[:4].hex(), tid[4:].hex()
tmd = bytearray(0x140 + 0xC4 + 64 * 0x24 + 0x30)
struct.pack_into('>I', tmd, 0, 0x10004)
h = 0x140
tmd[h:h + 6] = b'Root-C'
tmd[h + 0x40] = 1
tmd[h + 0x4C:h + 0x54] = tid
struct.pack_into('>I', tmd, h + 0x54, 0x40)
struct.pack_into('>H', tmd, h + 0x9E, 1)  # content count
rec = h + 0xC4 + 64 * 0x24
struct.pack_into('>IHHQ', tmd, rec, 0, 0, 0, len(app))
base = os.path.join(user, 'sdmc', 'Nintendo 3DS', '0' * 32, '0' * 32, 'title', hi, lo, 'content')
os.makedirs(base, exist_ok=True)
open(os.path.join(base, '00000000.tmd'), 'wb').write(tmd)
open(os.path.join(base, '00000000.app'), 'wb').write(app)
print('installed title', tid.hex(), 'to', base, len(app))

# HOME only lists titles that have a ticket: clone an installed system ticket and re-point it at this title
nand = os.path.join(user, 'nand', 'dbs', 'ticket.db')
tpl = open(os.path.join(nand, sorted(os.listdir(nand))[0]), 'rb').read()
tik = bytearray(tpl); sg = 0x140
tik[sg + 0x9C:sg + 0xA4] = tid
tik[sg + 0x90:sg + 0x98] = b'\x00\x04\xde\xad\xbe\xef\x00\x01'
open(os.path.join(nand, tid.hex().upper() + '.0004DEADBEEF0001.tik'), 'wb').write(tik)
