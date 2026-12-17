"""Game checks on put into the `games` root. Written before usbbridge/gamecheck.py (TDD). Every header is built byte by
byte here from the public format docs (3dbrew NCSD / NCCH / CIA / Title Metadata); no real game data is used."""
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from usbbridge.files import FileService  # noqa: E402
from usbbridge.gamecheck import GAME_CHECKS  # noqa: E402
from usbbridge.wire import ERR, ProtocolError, crc32  # noqa: E402
import json  # noqa: E402

NOCRYPTO, FIXEDKEY = 0x04, 0x01


def ncch(flag7, size=0x400):
    b = bytearray(size)
    b[0x100:0x104] = b"NCCH"
    b[0x188 + 7] = flag7
    return bytes(b)


def ncsd(flag7, parts_at=1):
    """NCSD header (0x200) + partition 0 at `parts_at` media units (0x200 bytes each)."""
    h = bytearray(0x200)
    h[0x100:0x104] = b"NCSD"
    struct.pack_into("<II", h, 0x120, parts_at, 4)
    return bytes(h) + ncch(flag7)


def align(n, a=0x40):
    return (n + a - 1) // a * a


def cia(types, flag7=NOCRYPTO, sig=0x00010004):
    """CIA: header, cert chain, ticket, TMD (big endian, `types` = chunk type flags), content 0 = NCCH."""
    sigsz = {0x00010003: 0x200, 0x00010004: 0x100, 0x00010005: 0x3C}[sig]
    tmd_hdr = 4 + sigsz + 0x3C if sig != 0x00010005 else 4 + sigsz + 0x40
    tmd = bytearray(tmd_hdr + 0xC4 + 0x900 + 0x30 * len(types))
    struct.pack_into(">I", tmd, 0, sig)
    struct.pack_into(">H", tmd, tmd_hdr + 0x9E, len(types))
    for i, t in enumerate(types):
        struct.pack_into(">IHHQ", tmd, tmd_hdr + 0xC4 + 0x900 + 0x30 * i, i, i, t, 0x400)
    cert, ticket = b"\1" * 0x100, b"\2" * 0x150
    content = ncch(flag7)
    h = bytearray(0x2020)
    struct.pack_into("<IHHIIIIQ", h, 0, 0x2020, 0, 0, len(cert), len(ticket), len(tmd), 0, len(content))
    out = bytes(h) + b"\0" * (align(len(h)) - len(h))
    for part in (cert, ticket, bytes(tmd)):
        out += part + b"\0" * (align(len(part)) - len(part))
    return out + content


def nds(unit=0, arm9=(0x4000, 0x100), arm7=(0x4200, 0x80), size=0x4400):
    """A DS/DSi header (0x200) padded to `size`: unit code at 0x12, ARM9 rom offset/size at 0x20/0x2C, ARM7 at 0x30/0x3C (ndstool/GBATEK layout)."""
    h = bytearray(size)
    h[0x12] = unit
    struct.pack_into("<I", h, 0x20, arm9[0]); struct.pack_into("<I", h, 0x2C, arm9[1])
    struct.pack_into("<I", h, 0x30, arm7[0]); struct.pack_into("<I", h, 0x3C, arm7[1])
    return bytes(h)


def hb():
    return b"3DSX" + struct.pack("<HHI", 32, 32, 0) + b"\0" * 32


def elf():
    return b"\x7fELF" + b"\0" * 60


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.games = os.path.join(os.path.realpath(self.tmp.name), "games")
        os.mkdir(self.games)
        self.svc = FileService({"games": {"path": self.games}}, checks=GAME_CHECKS)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, data, chunk=0x300, free=None, **kw):
        """-> None when stored, else the (reason, message) of the refusal; always leaves no staging file behind."""
        if free is not None:
            self.svc.free_fn = lambda p: (free, free)
        try:
            h, c = self.svc.put_begin("games", name, len(data), crc32(data), **kw)
            off = 0
            while off < len(data):
                off = self.svc.put_chunk(h, off, data[off:off + chunk])
            self.svc.put_end(h)
            return None
        except ProtocolError as e:
            self.assertEqual(e.code, ERR["GAME_REFUSED"], e.message)
            self.assertEqual([n for n in os.listdir(self.games) if n.startswith(".eternalos-upload-")], [])
            o = json.loads(e.message)
            return o["reason"], o["message"]

    def stored(self, name):
        return os.path.exists(os.path.join(self.games, name))


class Allowed(Base):
    def test_decrypted_each_format(self):
        for name, data in (("a.3ds", ncsd(NOCRYPTO)), ("a.cci", ncsd(NOCRYPTO)), ("a.cxi", ncch(NOCRYPTO)),
                           ("a.app", ncch(NOCRYPTO)), ("a.cia", cia([0, 0x4000])), ("a.3dsx", hb()), ("a.elf", elf()),
                           ("a.axf", elf())):
            self.assertIsNone(self.put(name, data), name)
            self.assertTrue(self.stored(name), name)

    def test_cia_with_each_signature_type(self):
        for sig in (0x00010003, 0x00010004, 0x00010005):
            self.assertIsNone(self.put("s%x.cia" % sig, cia([0], sig=sig)), hex(sig))

    def test_ds_and_dsi_files_into_their_folders(self):
        for name in ("ds/a.nds", "dsi/a.dsi", "ds/a.srl", "DS/C.NDS", "ds/sub/b.nds"):
            self.assertIsNone(self.put(name, nds()), name)
            self.assertTrue(self.stored(name), name)
        for unit in (0, 2, 3):
            self.assertIsNone(self.put("dsi/u%d.nds" % unit, nds(unit=unit)), unit)

    def test_extension_case_and_subdir(self):
        self.assertIsNone(self.put("Sub/dir/A.3DSX", hb()))

    def test_header_check_works_with_tiny_chunks(self):
        self.assertIsNone(self.put("a.cia", cia([0]), chunk=100))
        self.assertEqual(self.put("b.cia", cia([1]), chunk=100)[0], "encrypted")


class Encrypted(Base):
    def reason(self, name, data, **kw):
        r = self.put(name, data, **kw)
        self.assertIsNotNone(r, name)
        self.assertFalse(self.stored(name))
        return r

    def test_ncsd_ncch_encrypted(self):
        for name, data in (("a.3ds", ncsd(0)), ("a.cci", ncsd(0)), ("a.cxi", ncch(0)), ("a.app", ncch(0))):
            r = self.reason(name, data)
            self.assertEqual(r[0], "encrypted", name)
            self.assertEqual(r[1], "This game is encrypted. Decrypt it on your own console first.")

    def test_fixed_key_counts_as_encrypted(self):
        self.assertEqual(self.reason("a.3ds", ncsd(FIXEDKEY))[0], "encrypted")
        self.assertEqual(self.reason("a.cxi", ncch(FIXEDKEY))[0], "encrypted")

    def test_other_flag_bits_do_not_matter_when_nocrypto_is_set(self):
        self.assertIsNone(self.put("a.cxi", ncch(NOCRYPTO | 0x01 | 0x20)))

    def test_cia_one_encrypted_content(self):
        self.assertEqual(self.reason("a.cia", cia([0, 1, 0]))[0], "encrypted")
        self.assertEqual(self.reason("b.cia", cia([0x4001]))[0], "encrypted")

    def test_cia_with_encrypted_ncch(self):
        self.assertEqual(self.reason("a.cia", cia([0], flag7=0))[0], "encrypted")

    def test_refused_on_first_chunk_before_the_rest_is_sent(self):
        data = ncsd(0) + b"\0" * 100000
        h, _ = self.svc.put_begin("games", "big.3ds", len(data), crc32(data))
        with self.assertRaises(ProtocolError) as cm:
            self.svc.put_chunk(h, 0, data[:0x800])
        self.assertEqual(json.loads(cm.exception.message)["reason"], "encrypted")
        self.assertEqual(os.listdir(self.games), [])

    def test_existing_file_survives_a_refused_overwrite(self):
        self.assertIsNone(self.put("a.3ds", ncsd(NOCRYPTO)))
        self.assertEqual(self.put("a.3ds", ncsd(0), overwrite=True)[0], "encrypted")
        self.assertTrue(self.stored("a.3ds"))


class Other(Base):
    def test_unknown_extension(self):
        for n in ("a.exe", "a.txt", "noext", "a.3ds.txt", "a.part"):
            r = self.put(n, hb())
            self.assertEqual(r[0], "unknown_format", n)

    def test_magic_mismatch(self):
        for name, data in (("a.3ds", ncch(NOCRYPTO)), ("a.cxi", ncsd(NOCRYPTO)), ("a.3dsx", ncch(NOCRYPTO)),
                           ("a.cia", hb() + b"\0" * 0x2100), ("a.3ds", b"\0" * 0x400), ("a.elf", hb())):
            self.assertEqual(self.put(name, data)[0], "mismatch", name)

    def test_too_short_for_its_header(self):
        self.assertEqual(self.put("a.3ds", b"NCSD")[0], "mismatch")
        self.assertEqual(self.put("a.cia", b"\0" * 10)[0], "mismatch")

    def test_cia_whose_tables_run_past_the_end(self):
        data = cia([0])[:0x2020 + 0x100]
        self.assertEqual(self.put("a.cia", data)[0], "mismatch")

    def test_no_space_refused_before_any_transfer(self):
        data = ncsd(NOCRYPTO) + b"\0" * 5000
        with self.assertRaises(ProtocolError) as cm:
            self.svc.free_fn = lambda p: (1000, 1000)
            self.svc.put_begin("games", "a.3ds", len(data), 0)
        self.assertEqual(cm.exception.code, ERR["GAME_REFUSED"])
        self.assertEqual(json.loads(cm.exception.message)["reason"], "no_space")
        self.assertEqual(os.listdir(self.games), [])

    def test_ds_header_table(self):
        """The accept/refuse table for DS/DSi headers (offsets only: no content is read beyond the first 0x200 bytes)."""
        bad = {
            "shorter than a header": nds()[:0x1FF],
            "empty": b"",
            "unit code not DS/DSi": nds(unit=5),
            "arm9 inside the header": nds(arm9=(0x100, 0x100)),
            "arm9 past the end": nds(arm9=(0x4000, 0x10000)),
            "arm7 past the end": nds(arm7=(0x4200, 0x10000)),
            "arm7 inside the header": nds(arm7=(0x10, 0x20)),
            "offset overflow": nds(arm9=(0xFFFFFF00, 0x1000)),
        }
        for why, data in bad.items():
            r = self.put("ds/a.nds", data)
            self.assertIsNotNone(r, why)
            self.assertEqual(r[0], "mismatch", why)
            self.assertFalse(self.stored("ds/a.nds"), why)

    def test_ds_header_check_works_with_tiny_chunks(self):
        self.assertIsNone(self.put("ds/a.nds", nds(), chunk=64))
        self.assertEqual(self.put("ds/b.nds", nds(arm9=(0x4000, 0x10000)), chunk=64)[0], "mismatch")

    def test_final_check_catches_a_resumed_part_that_changed(self):
        good, bad = ncsd(NOCRYPTO) + b"\0" * 2000, ncsd(0) + b"\0" * 2000
        h, _ = self.svc.put_begin("games", "a.3ds", len(good), crc32(good))
        self.svc.put_chunk(h, 0, good[:0x800])
        self.svc.abandon_all()
        h, c = self.svc.put_begin("games", "a.3ds", len(bad), crc32(bad), resume=True)
        self.assertEqual(c, 0x800)
        self.svc.put_chunk(h, c, bad[c:])
        with open(self.svc.uploads[h].fd, "r+b", closefd=False) as f:  # modify the staged header after it passed the first check
            f.write(bad[:0x800])
        with self.assertRaises(ProtocolError) as cm:
            self.svc.put_end(h)
        self.assertEqual(json.loads(cm.exception.message)["reason"], "encrypted")
        self.assertFalse(self.stored("a.3ds"))

    def test_other_roots_are_not_checked(self):
        s = FileService({"games": {"path": self.games}, "saves": {"path": self.games}}, checks=GAME_CHECKS)
        h, _ = s.put_begin("saves", "x.sav", 3, crc32(b"abc"))
        s.put_chunk(h, 0, b"abc"); s.put_end(h)


if __name__ == "__main__":
    unittest.main()
