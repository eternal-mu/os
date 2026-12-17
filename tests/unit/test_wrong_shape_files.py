"""Files the image or the card can hold in the wrong shape (valid JSON, wrong type): never an exception, always the safe answer."""
import json, os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge  # noqa: E402
import homes  # noqa: E402

JUNK = ("[]", "null", '"x"', "7", '{"modes": []}', '{"modes": 5}', '{"modes": {"ds": []}}', '{"modes": {"ds": {"files": []}}}',
        '{"modes": {"ds": {"files": {"bios9": 5}}}}', '{"modes": {"ds": {"files": {"bios9": ["a"]}}}}', '{"modes": {"ds": {"files": "x"}}}')


class Licences(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.b = Bridge(FakeWifi({}), licences_dir=self.d)
        open(self.d + "/index.txt", "w").write("t\n")

    def test_index_of_the_wrong_shape_is_an_empty_list(self):
        for junk in ("{}", "null", "7", '"x"', "[1, null, \"a\"]", "[[]]"):
            open(self.d + "/index.json", "w").write(junk)
            r = self.b.licences()
            self.assertEqual(r["licences"], [], junk)

    def test_good_entries_survive_next_to_junk(self):
        open(self.d + "/index.json", "w").write(json.dumps([5, {"id": "a", "name": "A", "version": "1", "licence": "MIT"}]))
        self.assertEqual([e["id"] for e in self.b.licences()["licences"]], ["a"])


class ProbeFiles(unittest.TestCase):
    def test_modes_json_of_the_wrong_shape_is_built_in(self):
        d = tempfile.mkdtemp(); b = Bridge(FakeWifi({})); b._running_mode = lambda: "ds"; b.modes_file = d + "/modes.json"
        for junk in JUNK:
            open(b.modes_file, "w").write(junk)
            self.assertEqual(b._probe_files(), "built-in", junk)


class Homes(unittest.TestCase):
    def test_modes_of_the_wrong_shape_never_raise(self):
        d = tempfile.mkdtemp(); p = d + "/m.json"
        for junk in JUNK:
            open(p, "w").write(junk)
            m = homes.load_modes(p)
            self.assertIsInstance(m, dict, junk)
            homes.summary(m, [d]); homes.first_enabled(m, [d]); homes.missing("ds", m, [d])


class FirstBootFullCard(unittest.TestCase):
    def test_a_failed_state_or_work_copy_write_leaves_no_tmp(self):
        import errno
        from unittest import mock
        import firstboot as fb
        d = tempfile.mkdtemp(); f = fb.FirstBoot(d + "/fb.json", None, roots=[d])
        f._save({"schema": fb.STATE_SCHEMA, "done": True})
        def full(*a, **k): raise OSError(errno.ENOSPC, "full")
        with mock.patch.object(fb.os, "replace", full):
            with self.assertRaises(OSError): f._save({"schema": fb.STATE_SCHEMA, "done": False})
            with self.assertRaises(OSError): f._write_work(d + "/w.bin", b"x", None)
        self.assertEqual(sorted(os.listdir(d)), ["fb.json"])
        self.assertTrue(f._load()["done"])


if __name__ == "__main__":
    unittest.main()
