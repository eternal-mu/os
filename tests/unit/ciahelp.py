"""Synthetic, unencrypted CIAs for the tests: only what tools/install_cias.py reads (header, ticket, TMD with one content). No Nintendo data."""
import hashlib, os, struct, tarfile, io

al = lambda x: (x + 0x3f) & ~0x3f


def make_cia(title_id, payload=b"payload", ticket_id=b"\x00\x04\xde\xad\xbe\xef\x00\x01"):
    """title_id: 16 hex digits. Returns the CIA bytes (a decrypted one, as makerom writes homebrew)."""
    tid = bytes.fromhex(title_id)
    tik = bytearray(0x140 + 0x210); struct.pack_into(">I", tik, 0, 0x10004)
    tik[0x140 + 0x90:0x140 + 0x98] = ticket_id; tik[0x140 + 0x9C:0x140 + 0xA4] = tid
    tmd = bytearray(0x140 + 0xC4 + 64 * 0x24 + 0x30); struct.pack_into(">I", tmd, 0, 0x10004)
    tmd[0x140 + 0x4C:0x140 + 0x54] = tid; struct.pack_into(">H", tmd, 0x140 + 0x9E, 1)
    struct.pack_into(">IHHQ", tmd, 0x140 + 0xC4 + 64 * 0x24, 0, 0, 0, len(payload))
    hs, certs = 0x2020, b"\x00" * 0x100
    head = struct.pack("<IHHIIIIQ", hs, 0, 0, len(certs), len(tik), len(tmd), 0, len(payload)).ljust(hs, b"\x00")
    out = bytearray(head); out += certs; out += b"\x00" * (al(len(out)) - len(out))
    out += tik; out += b"\x00" * (al(len(out)) - len(out)); out += tmd; out += b"\x00" * (al(len(out)) - len(out)); out += payload
    return bytes(out)


def tar_of(path, files):
    """files: {name: bytes | None}; None = a directory entry."""
    with tarfile.open(path, "w") as t:
        for n, data in files.items():
            ti = tarfile.TarInfo(n)
            if data is None:
                ti.type = tarfile.DIRTYPE; ti.mode = 0o755; t.addfile(ti)
            else:
                ti.size = len(data); t.addfile(ti, io.BytesIO(data))
    return path


def sha(b): return hashlib.sha256(b).hexdigest()
