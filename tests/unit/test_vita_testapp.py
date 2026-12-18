"""The Vita home spike's own test app (tests/vita3k/make_testapp.py): the files it builds are well formed."""
import contextlib
import importlib.util
import io
import os
import struct
import sys
import tempfile
import unittest
import zipfile
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()

_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "vita3k", "make_testapp.py")
_spec = importlib.util.spec_from_file_location("make_testapp", _PATH)
mk = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mk)


def read_sfo(data):
    magic, version, key_off, data_off, count = struct.unpack_from("<4sIIII", data, 0)
    assert magic == b"\0PSF" and version == 0x101
    out = {}
    for i in range(count):
        k, fmt, length, max_len, d = struct.unpack_from("<HHIII", data, 20 + 16 * i)
        key = data[key_off + k:data.index(b"\0", key_off + k)].decode()
        raw = data[data_off + d:data_off + d + max_len]
        out[key] = struct.unpack("<I", raw[:4])[0] if fmt == 0x0404 else raw[:length - 1].decode()
    return out


class SfoTests(unittest.TestCase):
    def test_round_trip(self):
        sfo = mk.build_sfo({"TITLE": "A title", "ATTRIBUTE": 5, "CATEGORY": "gd"})
        self.assertEqual(read_sfo(sfo), {"TITLE": "A title", "ATTRIBUTE": 5, "CATEGORY": "gd"})

    def test_keys_are_sorted(self):
        sfo = mk.build_sfo({"ZZ": 1, "AA": 2})
        key_off = struct.unpack_from("<I", sfo, 8)[0]
        self.assertEqual(sfo[key_off:key_off + 8], b"AA\0ZZ\0\0\0")

    def test_title_id_is_in_the_app_file(self):
        sfo = read_sfo(mk.files()["sce_sys/param.sfo"])
        self.assertEqual(sfo["TITLE_ID"], mk.TITLE_ID)
        self.assertEqual(sfo["CATEGORY"], "gd")
        self.assertIn(mk.TITLE_ID, sfo["CONTENT_ID"])


class ElfTests(unittest.TestCase):
    def setUp(self):
        self.elf = mk.build_elf()

    def test_header_is_a_fixed_arm_executable(self):
        self.assertEqual(self.elf[:4], b"\x7fELF")
        etype, machine = struct.unpack_from("<HH", self.elf, 16)
        self.assertEqual((etype, machine), (mk.ET_SCE_EXEC, mk.EM_ARM))

    def test_module_info_start_is_set_and_inside_the_segment(self):
        entry = struct.unpack_from("<I", self.elf, 24)[0]
        phoff = struct.unpack_from("<I", self.elf, 28)[0]
        _, off, vaddr, _, filesz, memsz, flags, _ = struct.unpack_from("<IIIIIIII", self.elf, phoff)
        self.assertEqual(vaddr, mk.BASE)
        self.assertEqual(flags & 7, 5)
        self.assertEqual(entry >> 30, 0)
        info = off + (entry & 0x3FFFFFFF)
        start = struct.unpack_from("<I", self.elf, info + 0x44)[0]
        self.assertNotEqual(start, 0)
        self.assertLess(start, filesz)

    def test_import_names_the_exit_call(self):
        phoff = struct.unpack_from("<I", self.elf, 28)[0]
        off = struct.unpack_from("<I", self.elf, phoff + 4)[0]
        entry = struct.unpack_from("<I", self.elf, 24)[0]
        info = off + (entry & 0x3FFFFFFF)
        top, end = struct.unpack_from("<II", self.elf, info + 0x2C)
        self.assertEqual(end - top, 0x34)
        rec = off + top
        size, _, _, funcs = struct.unpack_from("<HHHH", self.elf, rec)
        self.assertEqual((size, funcs), (0x34, 1))
        nid_table = struct.unpack_from("<I", self.elf, rec + 0x1C)[0] - mk.BASE
        self.assertEqual(struct.unpack_from("<I", self.elf, off + nid_table)[0], mk.FUNC_NID_EXIT_PROCESS)

    def test_start_code_branches_to_the_stub(self):
        phoff = struct.unpack_from("<I", self.elf, 28)[0]
        off = struct.unpack_from("<I", self.elf, phoff + 4)[0]
        entry = struct.unpack_from("<I", self.elf, 24)[0]
        info = off + (entry & 0x3FFFFFFF)
        start = struct.unpack_from("<I", self.elf, info + 0x44)[0]
        mov, branch = struct.unpack_from("<II", self.elf, off + start)
        self.assertEqual(mov, 0xE3A00000)
        self.assertEqual(branch >> 24, 0xEA)
        rel = branch & 0xFFFFFF
        target = start + 4 + 8 + rel * 4
        rec = off + struct.unpack_from("<I", self.elf, info + 0x2C)[0]
        table = struct.unpack_from("<I", self.elf, rec + 0x20)[0] - mk.BASE
        entry_table = struct.unpack_from("<I", self.elf, off + table)[0]
        self.assertEqual(target, entry_table - mk.BASE)


class SelfTests(unittest.TestCase):
    def setUp(self):
        self.elf = mk.build_elf()
        self.self = mk.build_self(self.elf)

    def field(self, name):
        names = ["header_len", "elf_filesize", "self_filesize", "unknown", "self_offset", "appinfo_offset",
                 "elf_offset", "phdr_offset", "shdr_offset", "section_info_offset"]
        return struct.unpack_from("<Q", self.self, 16 + 8 * names.index(name))[0]

    def test_header_is_the_plain_form(self):
        magic, version, _, header_type = struct.unpack_from("<IIHH", self.self, 0)
        self.assertEqual((magic, version, header_type), (0x00454353, 3, 1))
        self.assertEqual(self.field("self_filesize"), len(self.self))

    def test_embedded_executable_and_segment(self):
        off = self.field("elf_offset")
        self.assertEqual(self.self[off:off + 52], self.elf[:52])
        phoff = struct.unpack_from("<I", self.elf, 28)[0]
        _, p_off, _, _, filesz, _, _, _ = struct.unpack_from("<IIIIIIII", self.elf, phoff)
        info = self.field("section_info_offset")
        seg_off, seg_len, compression, encryption = struct.unpack_from("<QQQQ", self.self, info)
        self.assertEqual((seg_len, compression, encryption), (filesz, 1, 2))
        self.assertEqual(self.self[seg_off:seg_off + seg_len], self.elf[p_off:p_off + filesz])
        poff = self.field("phdr_offset")
        self.assertEqual(self.self[poff:poff + 32], self.elf[phoff:phoff + 32])

    def test_boot_file_is_the_wrapped_form(self):
        self.assertEqual(mk.files()["eboot.bin"], self.self)


class PackageTests(unittest.TestCase):
    def test_icon_is_a_square_png(self):
        png = mk.files()["sce_sys/icon0.png"]
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        w, h = struct.unpack(">II", png[16:24])
        self.assertEqual((w, h), (128, 128))
        idat = png.index(b"IDAT")
        n = struct.unpack(">I", png[idat - 4:idat])[0]
        self.assertEqual(len(zlib.decompress(png[idat + 4:idat + 4 + n])), 128 * (1 + 128 * 3))

    def test_live_area_pictures_have_the_sizes_the_template_needs(self):
        f = mk.files()
        for name, size in (("bg0.png", (840, 500)), ("gate.png", (280, 158))):
            png = f["sce_sys/livearea/contents/" + name]
            self.assertEqual(struct.unpack(">II", png[16:24]), size)
            self.assertIn(name, f["sce_sys/livearea/contents/template.xml"].decode())

    def test_vpk_has_the_files(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.vpk")
            mk.write_vpk(path)
            with zipfile.ZipFile(path) as z:
                self.assertEqual(sorted(z.namelist()), sorted(mk.files()))

    def test_dir_output_matches_files(self):
        with tempfile.TemporaryDirectory() as d:
            mk.write_dir(d)
            for rel, data in mk.files().items():
                with open(os.path.join(d, rel), "rb") as f:
                    self.assertEqual(f.read(), data)

    def test_cli_needs_an_output(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            mk.main([])

    def test_build_is_repeatable(self):
        self.assertEqual(mk.files(), mk.files())


if __name__ == "__main__":
    unittest.main()
