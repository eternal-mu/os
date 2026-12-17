"""The Other home is not in a default image: Other and the `other` home come in only with ETERNALOS_OTHER=1 (default off).   python3 -m unittest tests.unit.test_other_gate"""
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
import homes  # noqa: E402
import schema  # noqa: E402
import other_gate  # noqa: E402

BUILD = os.path.join(ROOT, "image", "build-system.sh")
WORDS = re.compile(r"wii ?u|other", re.I)


def stage(flag):
    """Run the image build's own staging lines (the `MS=` line and the ETERNALOS_OTHER line of image/build-system.sh) against a temp tree; the staged modes dir."""
    lines = open(BUILD).read().splitlines()
    pick = [l for l in lines if l.startswith("MS=") or l.startswith('[ "${ETERNALOS_OTHER')]
    assert len(pick) == 2, pick
    with tempfile.TemporaryDirectory() as t:
        env = dict(os.environ, HERE=ROOT, T=t)
        env.pop("ETERNALOS_OTHER", None)
        if flag is not None:
            env["ETERNALOS_OTHER"] = flag
        subprocess.run(["bash", "-euc", "\n".join(pick)], env=env, check=True)
        doc = json.load(open(os.path.join(t, "modes-stage", "modes.json")))
        files = sorted(os.listdir(os.path.join(t, "modes-stage")))
    return doc, files


class DefaultImage(unittest.TestCase):
    def test_default_build_has_no_other_and_no_other_home(self):
        for flag in (None, "", "0"):
            doc, _ = stage(flag)
            self.assertNotIn("other", doc["modes"], flag)
            self.assertNotIn("other", doc["origins"], flag)
            self.assertNotIn("other", doc, flag)
            self.assertFalse([m for m in doc["modes"].values() if m.get("emulator") == "other"], flag)
            self.assertNotRegex(json.dumps(doc), WORDS, flag)

    def test_default_build_offers_no_other_home_even_on_a_capable_device(self):
        doc, _ = stage(None)
        listed = [h["id"] for h in homes.status(doc, [], caps={"other-home"})]
        self.assertNotIn("other", listed)
        self.assertIn("ds", listed)

    def test_the_flag_brings_it_back(self):
        doc, _ = stage("1")
        self.assertIn("other", doc["modes"])
        self.assertIn("other", doc["origins"])
        self.assertIn("other", doc)
        self.assertIn("other", [h["id"] for h in homes.status(doc, [], caps={"other-home"})])

    def test_everything_else_in_modes_is_untouched(self):
        full = json.load(open(os.path.join(ROOT, "modes", "modes.json")))
        doc, files = stage(None)
        for k in ("3ds", "ds", "dsi", "hb", "twilight"):
            self.assertEqual(doc["modes"][k], full["modes"][k])
        self.assertEqual({k: v for k, v in full["origins"].items() if k != "other"}, doc["origins"])
        self.assertEqual({k: v for k, v in full.items() if k not in ("modes", "origins", "other")}, {k: v for k, v in doc.items() if k not in ("modes", "origins")})
        self.assertIn("eternalos-mode", files)

    def test_strip_is_idempotent_and_does_not_mutate(self):
        full = json.load(open(os.path.join(ROOT, "modes", "modes.json")))
        snap = json.dumps(full, sort_keys=True)
        once = other_gate.strip(full)
        self.assertEqual(snap, json.dumps(full, sort_keys=True))
        self.assertEqual(once, other_gate.strip(once))

    def test_the_image_build_installs_the_staged_modes_and_no_other(self):
        src = open(BUILD).read()
        self.assertIn("cp -R '$MS'", src)
        self.assertNotIn("cp -R '$HERE/modes'", src)
        self.assertIn('other_gate.py', src)
        self.assertIn("ETERNALOS_OTHER:-0", src)
        code = "\n".join(l for l in src.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotRegex(code, r"\$HERE/other|/opt/other|other/install|device\.json")

    def test_only_the_deck_profile_has_the_capability_and_no_image_script_installs_it(self):
        have = []
        for d in os.listdir(os.path.join(ROOT, "devices")):
            p = os.path.join(ROOT, "devices", d, "device.json")
            if os.path.isfile(p) and "other-home" in (json.load(open(p)).get("capabilities") or []):
                have.append(d)
        self.assertEqual(have, ["deck"])
        for f in os.listdir(os.path.join(ROOT, "image")):
            p = os.path.join(ROOT, "image", f)
            if f.endswith(".sh") and os.path.isfile(p):
                self.assertNotIn("devices/deck", open(p).read(), f)


class DefaultCopy(unittest.TestCase):
    def test_settings_page_model_of_a_default_build_has_no_other_row(self):
        src = open(os.path.join(ROOT, "settings-app", "shared", "pages_gen.c")).read()
        self.assertNotRegex(src, WORDS)
        with tempfile.TemporaryDirectory() as t:
            subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen-pages.py"), "--with-other", os.path.join(t, "p.c")], check=True)
            out = open(os.path.join(t, "p.c")).read()
        self.assertIn('"other"', out)
        self.assertEqual(out.count('"Other"'), 1)

    def test_default_pages_are_current(self):
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen-pages.py"), "--check"], check=True)

    def test_schema_row_is_the_one_the_flag_adds(self):
        vals = [r.get("val") for p in schema.PAGES if p["id"] == "switch" for r in p["rows"]]
        self.assertIn("other", vals)
        self.assertEqual([v for v in vals if v in schema.MODE_REQUIRES], ["other"])

    def test_no_user_docs_or_site_name_wii_u(self):
        for d in ("docs/user", "site", "README.md"):
            p = os.path.join(ROOT, d)
            paths = [p] if os.path.isfile(p) else [os.path.join(r, f) for r, _, fs in os.walk(p) for f in fs] if os.path.isdir(p) else []
            for q in paths:
                try:
                    text = open(q, encoding="utf-8").read()
                except (UnicodeDecodeError, OSError):
                    continue
                self.assertNotRegex(text, WORDS, q)


if __name__ == "__main__":
    unittest.main()
