"""One fact in one place: the Azahar tag/commit and the melonDS commit live in azahar/PIN and melonds/PIN; no script may carry its own copy."""
import os, re, unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
DIRS = ("azahar", "host", "melonds", "image")
SKIP_EXT = (".patch", ".png", ".gif", ".img", ".cia", ".bin")


def pin(name):
    d = {}
    with open(os.path.join(ROOT, name, "PIN")) as f:
        for line in f:
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                d[k] = v
    return d


def files():
    for top in DIRS:
        for dp, dn, fn in os.walk(os.path.join(ROOT, top)):
            dn[:] = [x for x in dn if x not in ("patches", "azahar-src", "build", ".git")]
            for n in fn:
                if n != "PIN" and not n.endswith(SKIP_EXT):
                    yield os.path.join(dp, n)


class PinsTest(unittest.TestCase):
    def test_pins_are_well_formed(self):
        a, m = pin("azahar"), pin("melonds")
        self.assertRegex(a["tag"], r"^\d+(\.\d+)+$")
        self.assertRegex(a["commit"], r"^[0-9a-f]{40}$")
        self.assertRegex(m["commit"], r"^[0-9a-f]{40}$")

    def test_no_script_hardcodes_a_pinned_value(self):
        a, m = pin("azahar"), pin("melonds")
        needles = {"azahar tag": re.compile(r"(?<![\d.])" + re.escape(a["tag"]) + r"(?![\d.])"), "azahar commit": re.compile(a["commit"][:12]),
                   "melonds commit": re.compile(m["commit"][:12]), "azahar repo": re.compile(re.escape(a["repo"]), re.I)}
        hits = []
        for p in files():
            try:
                text = open(p, errors="replace").read()
            except OSError:
                continue
            for what, rx in needles.items():
                if rx.search(text):
                    hits.append("%s: %s" % (os.path.relpath(p, ROOT), what))
        self.assertEqual(hits, [], "read these from the PIN file instead")

    def test_the_mac_build_reads_the_pin(self):
        text = open(os.path.join(ROOT, "host/mac/build.sh")).read()
        self.assertIn("azahar/PIN", text)


if __name__ == "__main__":
    unittest.main()
