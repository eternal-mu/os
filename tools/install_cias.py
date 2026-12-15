#!/usr/bin/env python3
"""Install decrypted CIAs into an Azahar nand dir without starting Azahar (azahar -i boots the whole Qt GUI per file, minutes under load).
Mirrors what Azahar's CIAFile writes: title/<hi>/<lo>/content/00000000.tmd + <cid>.app, dbs/ticket.db/<tid>.<ticketid>.tik
usage: install_cias.py <nand dir> <cia>..."""
import struct, sys, os
# Azahar auto-loads these as LLE sysmodules when installed (act/boss/cecd/frd/nim); LLE act dies with ERR:f on first boot, HLE works. Skip them.
SKIP = set() if os.environ.get('ETERNALOS_LLE') else {'0004013000003802','0004013000003402','0004013000002602','0004013000003202','0004013000002C02'}
al = lambda x: (x + 0x3f) & ~0x3f
SIG = {0x10000: 0x240, 0x10001: 0x140, 0x10002: 0x80, 0x10003: 0x240, 0x10004: 0x140, 0x10005: 0x80}
def install(nand, path):
    d = open(path, 'rb').read()
    hs, t, v, cc, tk, tmdsz, ms, cs = struct.unpack_from('<IHHIIIIQ', d, 0)
    ot = al(al(hs) + cc); om = al(ot + tk); od = al(om + tmdsz)
    tik = d[ot:ot + tk]; tmd = d[om:om + tmdsz]
    s = SIG[struct.unpack_from('>I', tik, 0)[0]]
    ticket_id = tik[s + 0x90:s + 0x98]; tid = tik[s + 0x9C:s + 0xA4]
    ts = SIG[struct.unpack_from('>I', tmd, 0)[0]]
    nc = struct.unpack_from('>H', tmd, ts + 0x9E)[0]
    rec = ts + 0xC4 + 0x24 * 64
    if tid.hex().upper() in SKIP: return None
    hi, lo = tid[:4].hex(), tid[4:].hex()
    cdir = os.path.join(nand, '00000000000000000000000000000000', 'title', hi, lo, 'content')
    os.makedirs(cdir, exist_ok=True)
    os.makedirs(os.path.join(nand, 'dbs', 'ticket.db'), exist_ok=True)
    open(os.path.join(cdir, '00000000.tmd'), 'wb').write(tmd)
    pos = od
    for i in range(nc):
        cid, idx, typ, size = struct.unpack_from('>IHHQ', tmd, rec + i * 0x30)
        assert not typ & 1, 'content still encrypted'
        open(os.path.join(cdir, f'{cid:08x}.app'), 'wb').write(d[pos:pos + size]); pos += size
    open(os.path.join(nand, 'dbs', 'ticket.db', f'{tid.hex().upper()}.{ticket_id.hex().upper()}.tik'), 'wb').write(tik)
    return tid.hex().upper()
if __name__ == '__main__':
    for p in sys.argv[2:]: install(sys.argv[1], p)
    print('installed', len(sys.argv) - 2)
