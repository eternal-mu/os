"""DSperate's package gate (docs/dsperate-home.md): the pinned build, the `dsperate-dsi` capability, and that an image for any device without it has no DSperate: no section, no binary,
no Settings row.   python3 -m unittest tests.unit.test_dsperate_package"""
import json, os, re, subprocess, sys, tempfile, tomllib, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, os.path.join(ROOT, "modes", "common")); sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
import home_gate  # noqa: E402
import schema  # noqa: E402

BUILD = os.path.join(ROOT, "image", "build-system.sh")
FULL = json.load(open(os.path.join(ROOT, "modes", "modes.json")))


def stage(device=None, caps=None):
    """The image build's own gate lines against a temp tree (as test_homes_gate.stage): (staged modes.json, DSPERATE_DIR after the gate)."""
    lines = open(BUILD).read().splitlines()
    pick = [l for l in lines if l.startswith(("MS=", "IMAGE_DEVICE=", "GATED=", "case \" $GATED"))]
    assert len(pick) == 4, pick
    with tempfile.TemporaryDirectory() as t:
        here = ROOT
        if caps is not None:
            here = os.path.join(t, "repo"); os.makedirs(os.path.join(here, "devices", "x"))
            for d in ("modes", "tools"): os.symlink(os.path.join(ROOT, d), os.path.join(here, d))
            json.dump({"capabilities": caps}, open(os.path.join(here, "devices", "x", "device.json"), "w")); device = "x"
        env = dict(os.environ, HERE=here, T=t, ARCH="amd64", PPSSPP_DIR="/x/ppsspp", OTHER_DIR="/x/other", DSPERATE_DIR="/x/dsperate")
        env.pop("IMAGE_DEVICE", None)
        if device is not None: env["IMAGE_DEVICE"] = device
        r = subprocess.run(["bash", "-euc", "\n".join(pick) + '\necho "DSP=${DSPERATE_DIR:-}"'], env=env, check=True, capture_output=True, text=True)
        return json.load(open(os.path.join(t, "modes-stage", "modes.json"))), r.stdout.strip().splitlines()[-1]


class Gate(unittest.TestCase):
    def test_the_rgds_lists_it_and_its_image_has_the_section_and_the_binary(self):
        self.assertIn("dsperate-dsi", home_gate.capabilities(os.path.join(ROOT, "devices", "rgds", "device.json")))
        doc, dsp = stage("rgds")
        self.assertEqual(doc["dsperate"], FULL["dsperate"]); self.assertEqual(dsp, "DSP=/x/dsperate")

    def test_a_device_without_the_capability_has_no_dsperate_at_all(self):
        for caps in ([], ["psp-home"], ["psp-home", "other-home"], ["dsperate"]):
            doc, dsp = stage(caps=caps)
            self.assertNotIn("dsperate", doc, caps); self.assertEqual(dsp, "DSP=", caps)
            self.assertNotRegex(json.dumps(doc), re.compile(r"/opt/dsperate|dsperate-dsi"), caps)
        doc, dsp = stage("nope")      # no profile at all
        self.assertNotIn("dsperate", doc); self.assertEqual(dsp, "DSP=")
        for d in ("deck", "rp5"):
            doc, dsp = stage(d)
            self.assertNotIn("dsperate", doc, d); self.assertEqual(dsp, "DSP=", d)

    def test_the_default_modes_json_still_picks_melonds(self):
        self.assertEqual(FULL["modes"]["dsi"]["home_backend"], "melonds")
        self.assertEqual(schema.KEYS["dsi.home_backend"][3], "melonds")

    def test_the_build_installs_the_binary_only_behind_its_dir_variable(self):
        for l in open(BUILD).read().splitlines():
            if l.lstrip().startswith("#"): continue
            if re.search(r"dsperate", l, re.I) and not re.search(r"DSPERATE_DIR|GATED|home_gate|dsperate-dsi", l): self.fail(l[:120])

    def test_gated_sections_name_it_only_when_the_section_is_there(self):
        self.assertEqual(home_gate.gated_sections(home_gate.strip(FULL, {"dsperate-dsi"})), ["dsperate"])
        self.assertEqual(home_gate.gated_sections(home_gate.strip(FULL, set())), [])
        self.assertEqual(home_gate.gated_sections(home_gate.strip(FULL, {"dsperate-dsi", "psp-home"})), ["dsperate", "ppsspp"])


class Pin(unittest.TestCase):
    def test_the_pin_is_one_commit_and_the_build_refuses_any_other(self):
        pin = dict(l.strip().split("=", 1) for l in open(os.path.join(ROOT, "dsperate", "PIN")) if "=" in l and not l.startswith("#"))
        self.assertRegex(pin["commit"], r"^[0-9a-f]{40}$"); self.assertTrue(pin["commit"].startswith("6e87946"))
        self.assertEqual(pin["repo"], "https://github.com/beebono/DSperate")
        b = open(os.path.join(ROOT, "dsperate", "build.sh")).read()
        self.assertIn('rev-parse HEAD)" = "$commit"', b); self.assertIn("is not at the pinned commit", b)

    def test_the_licence_and_source_tables_name_it_gpl3_with_the_same_pin(self):
        comp = {c["id"]: c for c in tomllib.load(open(os.path.join(ROOT, "licences", "components.toml"), "rb"))["component"]}
        self.assertIn("GPL-3.0", comp["dsperate"]["licence"]); self.assertTrue(open(os.path.join(ROOT, "dsperate", "PIN")).read().count(comp["dsperate"]["version"]) == 1)
        src = [s for s in tomllib.load(open(os.path.join(ROOT, "licences", "source-pins.toml"), "rb"))["source"] if s["component"] == "dsperate"]
        self.assertEqual(sorted(s["kind"] for s in src), ["git", "repo"]); self.assertIn("dsperate/PIN", [s.get("pinfile") for s in src])

    def test_it_is_not_a_default_release_step(self):
        t = open(os.path.join(ROOT, "tools", "rc-build.sh")).read()
        self.assertNotIn("dsperate", re.search(r'STEPS_ALL="([^"]*)"', t).group(1))
        self.assertNotRegex(t, r"release image: missing[^\n]*dsperate")


class Row(unittest.TestCase):
    def gen(self, *args):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "p.c")
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen-pages.py"), *args, p], check=True)
            return open(p).read()

    def test_the_row_is_in_the_rgds_pages_and_nowhere_else(self):
        self.assertIn("dsi.home_backend", open(os.path.join(ROOT, "settings-app", "nds", "source", "pages_ds_gen.c")).read())
        self.assertNotIn("dsi.home_backend", open(os.path.join(ROOT, "settings-app", "shared", "pages_gen.c")).read())      # the 3DS pages have no Developer row for it
        with tempfile.TemporaryDirectory() as t:
            j = os.path.join(t, "d.json"); json.dump({"capabilities": ["psp-home"]}, open(j, "w"))
            self.assertNotIn("dsi.home_backend", self.gen("--device-json", j))
        self.assertEqual(schema.SETTING_REQUIRES["dsi.home_backend"], ["dsperate-dsi"])

    def test_the_row_is_on_the_developer_page_only(self):
        pages = [p["id"] for p in schema.DS_PAGES if any(r.get("key") == "dsi.home_backend" for r in p["rows"])]
        self.assertEqual(pages, ["developer"])
        self.assertEqual([p["id"] for p in schema.PAGES if any(r.get("key") == "dsi.home_backend" for r in p["rows"])], [])


if __name__ == "__main__":
    unittest.main()
