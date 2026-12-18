"""The pieces of the install-flow e2e (tests/install-flow-e2e.sh) that run without a browser or a VM: the games folder layout, the step table, the doc splice."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "e2e", "vh"))
import run  # noqa: E402
import vh_fakefiles as fakefiles  # noqa: E402
import vh_report as rp  # noqa: E402


class GamesFolder(unittest.TestCase):
    def test_folder_layout_is_one_rom_folder_per_system_plus_a_file_that_is_not_a_game(self):
        d = tempfile.mkdtemp()
        m = fakefiles.generate(d, ("ds",), folders=True)
        paths = sorted(g["path"] for g in m["games"])
        self.assertEqual(paths, ["games/Roms/3DS/fake-test-app.3dsx", "games/Roms/DS/fake-test-game.nds", "games/Roms/NES/fake-test-game.nes"])
        self.assertTrue(os.path.isfile(os.path.join(d, "games", "Roms", "readme.txt")))
        self.assertNotIn("games/Roms/readme.txt", paths)

    def test_flat_layout_is_unchanged(self):
        m = fakefiles.generate(tempfile.mkdtemp(), ("ds",))
        self.assertEqual(sorted(g["path"] for g in m["games"]), ["games/fake-test-app.3dsx", "games/fake-test-game.nds", "games/fake-test-game.nes"])


class StepTable(unittest.TestCase):
    def test_blocked_rows_are_not_red_and_a_fail_is(self):
        R = rp.Report()
        R.add("x86 vm", "a thing that cannot run here", rp.SKIP, "no emulator")
        self.assertEqual(R.exit_code, 0)
        self.assertIn("| blocked |", R.steps_table())
        R.add("x86 vm", "a thing that failed", rp.FAIL, "boom | with a pipe")
        self.assertEqual(R.exit_code, 1)
        t = R.steps_table()
        self.assertIn("| FAIL |", t)
        self.assertIn("boom / with a pipe", t)
        self.assertTrue(t.startswith("1 pass, 1 fail, 1 blocked") or t.startswith("0 pass, 1 fail, 1 blocked"))

    def test_doc_splice_keeps_the_text_around_the_markers_and_refuses_a_doc_without_them(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "doc.md")
        open(p, "w").write(f"before\n{run.START}\nold\n{run.END}\nafter\n")
        R = rp.Report()
        R.add("x", "step one", rp.PASS, "seen it")
        run.write_doc(R, p)
        s = open(p).read()
        self.assertTrue(s.startswith("before\n") and s.endswith("\nafter\n"))
        self.assertIn("step one", s)
        self.assertNotIn("old\n", s)
        open(p, "w").write("no markers\n")
        with self.assertRaises(SystemExit):
            run.write_doc(R, p)
        self.assertEqual(open(p).read(), "no markers\n")


if __name__ == "__main__":
    unittest.main()
