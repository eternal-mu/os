"""extras.read_version: ota.json's "release" is the PATH of the release file on a device (RG DS 2026-12-17: About said "Error: internal"
because the path string reached `.get`), or the release dict itself in older configs."""
import json, os, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
import extras  # noqa: E402


class ReadVersion(unittest.TestCase):
    def cfg(self, release, files=None):
        d = tempfile.mkdtemp(); self.addCleanup(lambda: __import__("shutil").rmtree(d, True))
        for n, text in (files or {}).items(): open(os.path.join(d, n), "w").write(text)
        p = os.path.join(d, "ota.json")
        open(p, "w").write(json.dumps({"release": release} if release is not None else {}))
        return p, d

    def test_release_is_a_path_to_the_release_file(self):
        p, d = self.cfg(None)
        rel = os.path.join(d, "rel.json"); open(rel, "w").write('{"version": "0.1.0", "build": 1}')
        json.dump({"release": rel}, open(p, "w"))
        self.assertEqual(extras.read_version(p), {"version": "0.1.0", "build": 1})

    def test_release_inline_dict(self):
        p, _ = self.cfg({"version": "2", "build": 7})
        self.assertEqual(extras.read_version(p), {"version": "2", "build": 7})

    def test_unreadable_gives_an_empty_dict_never_a_string(self):
        p, d = self.cfg(None)
        self.assertEqual(extras.read_version(p), {})
        json.dump({"release": os.path.join(d, "missing.json")}, open(p, "w"))
        self.assertEqual(extras.read_version(p), {})
        open(os.path.join(d, "bad.json"), "w").write("not json")
        json.dump({"release": os.path.join(d, "bad.json")}, open(p, "w"))
        self.assertEqual(extras.read_version(p), {})
        json.dump({"release": 5}, open(p, "w"))
        self.assertEqual(extras.read_version(p), {})
        self.assertEqual(extras.read_version(os.path.join(d, "nope.json")), {})


if __name__ == "__main__":
    unittest.main()
