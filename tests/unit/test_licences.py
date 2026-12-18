"""tools/gen-licences: one table, fails when a shipped component has no entry; the real table covers the image's package list and the card pins."""
import json, os, subprocess, sys, tempfile, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
GEN = os.path.join(REPO, "tools", "gen-licences")
TABLE = os.path.join(REPO, "licences", "components.toml")
PKGS = os.path.join(REPO, "image", "packages.txt")
PINS = os.path.join(REPO, "devices", "rgds", "card", "pins.txt")
RT = os.path.join(REPO, "licences", "runtime-packages.txt")
MINI = '''[[component]]
id = "dropbear"
name = "Dropbear"
version = "2025.88"
licence = "MIT"
source = "https://matt.ucc.asn.au/dropbear/"
debian = true
packages = ["dropbear-bin"]
[[component]]
id = "inter"
name = "Inter"
version = "4.0"
licence = "OFL-1.1"
source = "https://rsms.me/inter/"
texts = ["ofl.txt"]
pins = ["interpin"]
'''


def run(*a):
    return subprocess.run([sys.executable, GEN, *a], capture_output=True, text=True)


class GenLicences(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(self.d + "/texts")
        open(self.d + "/texts/ofl.txt", "w").write("OFL TEXT")
        open(self.d + "/t.toml", "w").write(MINI)
        open(self.d + "/pk.txt", "w").write("# c\ndropbear-bin busybox-static\n")
        open(self.d + "/pins.txt", "w").write("# c\ninterpin|x|y|z|l|u\n")

    def test_missing_package_fails(self):
        r = run("--table", self.d + "/t.toml", "--packages", self.d + "/pk.txt", "--out", self.d + "/o")
        self.assertEqual(r.returncode, 1)
        self.assertIn("busybox-static", r.stderr)
        self.assertNotIn("dropbear-bin", r.stderr)

    def test_missing_pin_fails(self):
        open(self.d + "/pins.txt", "a").write("other|x|y|z|l|u\n")
        r = run("--table", self.d + "/t.toml", "--pins", self.d + "/pins.txt", "--out", self.d + "/o")
        self.assertEqual(r.returncode, 1)
        self.assertIn("other", r.stderr)

    def test_output_layout(self):
        open(self.d + "/pk.txt", "w").write("dropbear-bin\n")
        r = run("--table", self.d + "/t.toml", "--packages", self.d + "/pk.txt", "--pins", self.d + "/pins.txt", "--out", self.d + "/o")
        self.assertEqual(r.returncode, 0, r.stderr)
        o = self.d + "/o"
        self.assertEqual(open(o + "/inter/ofl.txt").read(), "OFL TEXT")
        self.assertIn("/usr/share/doc/dropbear-bin/copyright", open(o + "/dropbear/INFO.txt").read())
        self.assertEqual([e["id"] for e in json.load(open(o + "/index.json"))], ["dropbear", "inter"])
        self.assertIn("Inter 4.0 - OFL-1.1", open(o + "/index.txt").read())    # default line: name version - licence

    def test_double_claim_fails(self):
        open(self.d + "/t.toml", "a").write('[[component]]\nid="x"\nname="x"\nversion="1"\nlicence="MIT"\nsource="s"\ndebian=true\npackages=["drop*"]\n')
        r = run("--table", self.d + "/t.toml", "--packages", self.d + "/pk.txt", "--out", self.d + "/o")
        self.assertEqual(r.returncode, 1); self.assertIn("claimed by", r.stderr)

    def test_missing_text_file_fails(self):
        os.remove(self.d + "/texts/ofl.txt")
        r = run("--table", self.d + "/t.toml", "--out", self.d + "/o")
        self.assertNotEqual(r.returncode, 0)


class RealTable(unittest.TestCase):
    EXTRA = ["azahar", "melonds", "busybox", "dropbear", "ewdb", "inter", "lucide", "kernel", "uboot", "libmali", "rockchip-ddr"]

    def test_covers_image_packages_and_card_pins(self):
        with tempfile.TemporaryDirectory() as d:
            r = run("--packages", PKGS, "--packages", RT, "--pins", PINS, "--out", d + "/o")
            self.assertEqual(r.returncode, 0, r.stderr)
            ids = [e["id"] for e in json.load(open(d + "/o/index.json"))]
            for i in self.EXTRA: self.assertIn(i, ids)
            for e in json.load(open(d + "/o/index.json")):
                self.assertTrue(os.path.isfile(os.path.join(d, "o", e["dir"], "INFO.txt")))

    def test_list_fits_the_applet_reply_and_lines_are_short(self):
        with tempfile.TemporaryDirectory() as d:
            run("--packages", PKGS, "--packages", RT, "--pins", PINS, "--out", d + "/o")
            lines = open(d + "/o/index.txt").read().splitlines()
            self.assertLess(max(map(len, lines)), 64, max(lines, key=len))
            self.assertLess(len(open(d + "/o/index.txt").read()) + len(json.dumps([{k: e[k] for k in ("id", "name", "version", "licence")}
                                                                                    for e in json.load(open(d + "/o/index.json"))])), 6600)   # the mailbox reply holds 8192 bytes (ETERNALOS_MBX_REP_CAP); 6000 -> 6600 when DSperate was added (about 100 bytes of JSON quoting and newlines ride on top)

    def test_shipped_licence_texts_are_complete(self):
        with tempfile.TemporaryDirectory() as d:
            run("--packages", PKGS, "--packages", RT, "--pins", PINS, "--out", d + "/o")
            for c, f, needle in (("libmali", "arm-mali-eula.txt", "LES-PRE-20769"), ("rockchip-ddr", "rockchip-ddr-notice.txt", "Rockchip"),
                                 ("kernel", "gpl-2.0.txt", "GNU GENERAL PUBLIC LICENSE"), ("inter", "ofl-inter.txt", "SIL OPEN FONT LICENSE")):
                self.assertIn(needle, open(os.path.join(d, "o", c, f)).read(), c)


if __name__ == "__main__":
    unittest.main()
