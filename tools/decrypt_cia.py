#!/usr/bin/env python3
"""Decrypt a retail CIA (CIA layer + NCCH layer) so Azahar >= 2120 will install it.
usage: decrypt_cia.py aes_keys.txt in.cia out.cia
Keys come from aes_keys.txt (common keys + NCCH keyX slots + generator); nothing is embedded here."""
import struct, sys
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

M128 = (1 << 128) - 1
def rol(v, n): return ((v << n) | (v >> (128 - n))) & M128
def scramble(x, y, c): return rol(((rol(x, 2) ^ y) + c) & M128, 87)
def i2b(v): return v.to_bytes(16, 'big')
def al(x, a=0x40): return (x + a - 1) & ~(a - 1)

def load_keys(path):
    k = {}
    for ln in open(path):
        ln = ln.strip()
        if ln and not ln.startswith('#') and '=' in ln:
            a, b = ln.split('=', 1); k[a.strip()] = int(b.strip(), 16)
    return k

def cbc_dec(key, iv, data):
    d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    return d.update(data[:len(data) & ~15]) + data[len(data) & ~15:]

def ctr_xor(key, iv16, data, byte_off=0):
    ctr = (int.from_bytes(iv16, 'big') + byte_off // 16) & M128
    c = Cipher(algorithms.AES(key), modes.CTR(i2b(ctr))).decryptor()
    return c.update(data)

def ncch_decrypt(buf, K):
    b = bytearray(buf)
    if b[0x100:0x104] != b'NCCH': return bytes(b)
    flags = b[0x188:0x190]
    if flags[7] & 4: return bytes(b)
    keyy = int.from_bytes(b[0:16], 'big')
    pid = bytes(b[0x108:0x110])[::-1]
    ver = struct.unpack_from('<H', b, 0x112)[0]
    assert ver in (0, 2), f'ncch version {ver}'
    gen = K['generator']
    if flags[7] & 1:  # fixed key
        tid_hi = struct.unpack_from('<I', b, 0x118 + 4)[0]
        k0 = k1 = i2b(0x527CE630A9CA305F3696F3CDE954194B) if tid_hi & 0x10 else bytes(16)
    else:
        k0 = i2b(scramble(K['slot0x2CKeyX'], keyy, gen))
        slot = {0: 0x2C, 1: 0x25, 0xA: 0x18, 0xB: 0x1B}[flags[3]]
        k1 = i2b(scramble(K[f'slot0x{slot:X}KeyX'], keyy, gen))
        assert not flags[7] & 0x20, 'seed crypto not supported'
    iv = lambda t: pid + bytes([t]) + bytes(7)
    exh = struct.unpack_from('<I', b, 0x180)[0]
    if exh: b[0x200:0x200 + 0x800] = ctr_xor(k0, iv(1), bytes(b[0x200:0x200 + 0x800]))
    eo, es = struct.unpack_from('<II', b, 0x1A0)
    if es:
        o, n = eo * 0x200, es * 0x200
        reg = bytearray(b[o:o + n])
        hdr = ctr_xor(k0, iv(2), bytes(reg[:0x200]))
        out = bytearray(reg)
        out[:0x200] = hdr
        for i in range(10):
            name, fo, fs = struct.unpack_from('<8sII', hdr, i * 16)
            if not fs: continue
            name = name.rstrip(b'\0')
            key = k0 if name in (b'icon', b'banner') else k1
            s, e = 0x200 + fo, 0x200 + fo + al(fs, 16)
            out[s:e] = ctr_xor(key, iv(2), bytes(reg[s:e]), s)
        b[o:o + n] = out
    ro, rs = struct.unpack_from('<II', b, 0x1B0)
    if rs:
        o, n = ro * 0x200, rs * 0x200
        b[o:o + n] = ctr_xor(k1, iv(3), bytes(b[o:o + n]))
    b[0x188 + 3] = 0
    b[0x188 + 7] = (flags[7] & ~0x21) | 4
    return bytes(b)

def main(kp, src, dst):
    K = load_keys(kp)
    d = open(src, 'rb').read()
    hs, t, v, cc, tk, tmdsz, ms, cs = struct.unpack_from('<IHHIIIIQ', d, 0)
    oc = al(hs); ot = al(oc + cc); om = al(ot + tk); od = al(om + tmdsz); oe = al(od + cs)
    tik = d[ot:ot + tk]
    sigsz = {0x10000: 0x240, 0x10001: 0x140, 0x10002: 0x80, 0x10003: 0x240, 0x10004: 0x140, 0x10005: 0x80}[struct.unpack_from('>I', tik, 0)[0]]
    enc_tk = tik[sigsz + 0x7F:sigsz + 0x8F]
    tid = tik[sigsz + 0x9C:sigsz + 0xA4]
    ci = tik[sigsz + 0xB1]
    ck = K.get(f'common{ci}N') or K[f'common{ci}']
    tkey = cbc_dec(i2b(ck), tid + bytes(8), enc_tk)
    tmd = bytearray(d[om:om + tmdsz])
    ts = {0x10000: 0x240, 0x10001: 0x140, 0x10002: 0x80, 0x10003: 0x240, 0x10004: 0x140, 0x10005: 0x80}[struct.unpack_from('>I', tmd, 0)[0]]
    nc = struct.unpack_from('>H', tmd, ts + 0x9E)[0]
    rec = ts + 0xC4 + 0x24 * 64
    out = bytearray(d[:od])
    pos = od; chunks = []
    for i in range(nc):
        cid, idx, typ, size = struct.unpack_from('>IHHQ', tmd, rec + i * 0x30)
        blob = d[pos:pos + size]; pos += size
        if typ & 1:
            blob = cbc_dec(tkey, struct.pack('>H', idx) + bytes(14), blob)
            struct.pack_into('>H', tmd, rec + i * 0x30 + 6, typ & ~1)
        blob = ncch_decrypt(blob, K)
        chunks.append(blob)
    out[om:om + tmdsz] = tmd
    for c in chunks: out += c
    out += d[od + cs:]  # meta (and any padding)
    open(dst, 'wb').write(out)
    print(f'{src}: {nc} contents decrypted -> {dst}')

if __name__ == '__main__':
    main(*sys.argv[1:4])
