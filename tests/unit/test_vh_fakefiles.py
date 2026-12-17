"""The invented system files and games of the virtual handheld (tests/e2e/vh/fakefiles.py): the OS accepts them by its own plausibility checks (no test key or allowlist),
they are obviously fake, and they are the same every run."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "e2e", "vh"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
import tempfile  # noqa: E402

import vh_fakefiles as fakefiles  # noqa: E402
import firstboot  # noqa: E402
from usbbridge import gamecheck  # noqa: E402


class Fakes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp()
        cls.m = fakefiles.generate(cls.dir)

    def test_the_os_finds_every_home_complete_with_no_test_key(self):
        scan = firstboot.scan([self.dir])
        self.assertEqual({k: v["ok"] for k, v in scan["modes"].items() if k in ("3ds", "ds", "dsi")}, {"3ds": True, "ds": True, "dsi": True})

    def test_games_pass_the_header_checks_the_device_applies(self):
        for g in self.m["games"]:
            ext = g["path"].rsplit(".", 1)[1]
            with open(os.path.join(self.dir, g["path"]), "rb") as f:
                data = f.read()
            gamecheck.check_header(ext, lambda o, n: data[o:o + n], len(data))

    def test_every_file_carries_the_fake_marker_and_the_manifest_hash(self):
        import hashlib
        for home in self.m["homes"].values():
            for f in home:
                data = open(os.path.join(self.dir, f["path"]), "rb").read()
                self.assertEqual(hashlib.sha256(data).hexdigest(), f["sha256"])
                self.assertIn(b"FAKE", data[:2048], f["path"])  # the key list is text, so its marker is a comment line

    def test_the_psp_update_stand_in_passes_the_check_connect_applies(self):
        """Connect's isPspUpdater (site psp.ts): 1 MiB to 256 MiB, a PBP header, ascending section offsets, "PSAR" at DATA.PSAR. It is an optional extra, not a home."""
        import struct
        d = tempfile.mkdtemp()
        m = fakefiles.generate(d, ("ds", "psp"))
        (f,) = m["homes"]["psp"]
        self.assertEqual(f["path"], "psp/EBOOT.PBP")
        data = open(os.path.join(d, f["path"]), "rb").read()
        self.assertTrue(2**20 <= len(data) <= 256 * 2**20)
        self.assertEqual(data[:4], b"\0PBP")
        offs = struct.unpack("<8I", data[8:40])
        self.assertEqual(list(offs), sorted(offs))
        self.assertEqual(data[offs[-1]:offs[-1] + 4], b"PSAR")
        self.assertIn(b"FAKE", data[:2048])
        self.assertNotIn("psp", fakefiles.HOMES)   # an optional extra, so the VM's "every home enabled" check never counts it

    def test_same_bytes_every_run(self):
        self.assertEqual(fakefiles.stream("a", 3000), fakefiles.stream("a", 3000))
        self.assertNotEqual(fakefiles.stream("a", 3000), fakefiles.stream("b", 3000))

    def test_a_game_too_big_for_before_the_first_start_is_sparse(self):
        d = tempfile.mkdtemp()
        m = fakefiles.generate(d, ("ds",), left_over_mib=950)
        big = next(g for g in m["games"] if g["path"].endswith("fake-big-game.nds"))
        self.assertEqual(os.path.getsize(os.path.join(d, big["path"])), 950 * 2**20)
        self.assertLess(os.stat(os.path.join(d, big["path"])).st_blocks * 512, 2**20)

    def test_real_files_are_listed_with_hashes_and_never_copied(self):
        src, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        os.makedirs(os.path.join(src, "ds"))
        with open(os.path.join(src, "ds", "bios9.bin"), "wb") as f:
            f.write(b"x" * 4096)
        m = fakefiles.real_files(src, out)
        self.assertEqual(m["homes"]["ds"][0]["size"], 4096)
        self.assertEqual(len(m["homes"]["ds"][0]["sha256"]), 64)
        self.assertEqual(os.listdir(out), ["manifest.json"])


if __name__ == "__main__":
    unittest.main()
