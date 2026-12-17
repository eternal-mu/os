"""The PSP home is not in a default image: PPSSPP and the `psp` home come in only with ETERNALOS_PSP=1 (default off).   python3 -m unittest tests.unit.test_psp_gate"""
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
import psp_gate  # noqa: E402
import homes  # noqa: E402

BUILD = os.path.join(ROOT, "image", "build-system.sh")
HOME_WORDS = re.compile(r"(?<!system/)ppsspp(?!_libretro)|\bxmb\b|psp (home|menu)|psp_home|psphome", re.I)


def stage(flag):
    """Run the image build's own staging lines (the `MS=` line and the ETERNALOS_PSP line of image/build-system.sh) against a temp tree; the staged modes dir."""
    lines = open(BUILD).read().splitlines()
    pick = [l for l in lines if l.startswith("MS=") or l.startswith('[ "${ETERNALOS_PSP')]
    assert len(pick) == 2, pick
    with tempfile.TemporaryDirectory() as t:
        env = dict(os.environ, HERE=ROOT, T=t, ARCH="amd64")
        env.pop("ETERNALOS_PSP", None)
        if flag is not None:
            env["ETERNALOS_PSP"] = flag
        subprocess.run(["bash", "-euc", "\n".join(pick)], env=env, check=True)
        doc = json.load(open(os.path.join(t, "modes-stage", "modes.json")))
        files = sorted(os.listdir(os.path.join(t, "modes-stage")))
    return doc, files


class DefaultImage(unittest.TestCase):
    def test_default_build_has_no_psp_home(self):
        for flag in (None, "", "0", "yes", "true"):
            doc, _ = stage(flag)
            self.assertNotIn("psp", doc["modes"], flag)
            self.assertNotIn("psp", doc["origins"], flag)
            self.assertNotIn("ppsspp", doc, flag)
            self.assertFalse([m for m in doc["modes"].values() if m.get("emulator") == "ppsspp"], flag)
            self.assertNotRegex(json.dumps(doc), HOME_WORDS, flag)

    def test_default_build_lists_no_psp_home_in_the_homes_status(self):
        doc, _ = stage(None)
        listed = [h["id"] for h in homes.status(doc, [])]
        self.assertNotIn("psp", listed)
        self.assertIn("ds", listed)

    def test_the_flag_brings_it_back(self):
        doc, _ = stage("1")
        self.assertIn("psp", doc["modes"])
        self.assertIn("psp", doc["origins"])
        self.assertIn("ppsspp", doc)
        self.assertIn("psp", [h["id"] for h in homes.status(doc, [])])

    def test_everything_else_in_modes_is_untouched(self):
        full = json.load(open(os.path.join(ROOT, "modes", "modes.json")))
        doc, files = stage(None)
        for k in ("3ds", "ds", "dsi", "hb", "twilight", "retro"):
            self.assertEqual(doc["modes"][k], full["modes"][k])
        self.assertEqual({k: v for k, v in full["origins"].items() if k != "psp"}, doc["origins"])
        self.assertEqual({k: v for k, v in full.items() if k not in ("modes", "origins", "ppsspp")}, {k: v for k, v in doc.items() if k not in ("modes", "origins")})
        self.assertIn("eternalos-mode", files)

    def test_strip_is_idempotent_and_does_not_mutate(self):
        full = json.load(open(os.path.join(ROOT, "modes", "modes.json")))
        snap = json.dumps(full, sort_keys=True)
        once = psp_gate.strip(full)
        self.assertEqual(snap, json.dumps(full, sort_keys=True))
        self.assertEqual(once, psp_gate.strip(once))

    def test_the_image_build_installs_the_staged_modes_and_ppsspp_only_with_the_flag(self):
        src = open(BUILD).read()
        self.assertIn("cp -R '$MS'", src)
        self.assertNotIn("cp -R '$HERE/modes'", src)
        self.assertIn("psp_gate.py", src)
        self.assertIn("ETERNALOS_PSP:-0", src)
        self.assertTrue(re.search(r'\[ "\$\{ETERNALOS_PSP:-0\}" = 1 \] \|\| \{ PPSSPP_DIR=; python3 .*psp_gate\.py', src))
        for l in src.splitlines():          # every place the build touches PPSSPP is behind the dir variable, which the flag line empties
            if "ppsspp" in l.lower() and not l.lstrip().startswith("#") and "PPSSPP_DIR" not in l and "psp_gate" not in l:
                self.fail(l[:120])


class DefaultCopy(unittest.TestCase):
    def test_no_user_docs_or_site_name_the_psp_home(self):
        for d in ("docs/user", "site", "README.md"):
            p = os.path.join(ROOT, d)
            paths = [p] if os.path.isfile(p) else [os.path.join(r, f) for r, _, fs in os.walk(p) for f in fs] if os.path.isdir(p) else []
            for q in paths:
                try:
                    text = open(q, encoding="utf-8").read()
                except (UnicodeDecodeError, OSError):
                    continue
                self.assertNotRegex(text, HOME_WORDS, q)

    def test_sysbridge_and_the_settings_app_do_not_list_it(self):
        for d in ("sysbridge", "settings-app", "connect"):
            for r, _, fs in os.walk(os.path.join(ROOT, d)):
                for f in fs:
                    if f.endswith((".py", ".c", ".h", ".js", ".html", ".json")) and "tests" not in r:
                        try:
                            text = open(os.path.join(r, f), encoding="utf-8").read()
                        except (UnicodeDecodeError, OSError):
                            continue
                        self.assertNotRegex(text, HOME_WORDS, os.path.join(r, f))


if __name__ == "__main__":
    unittest.main()


class SysbridgeAccepts(unittest.TestCase):
    def test_extend_homes_adds_only_a_ppsspp_home_and_only_once(self):
        sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
        import schema
        before = list(schema.MODES)
        try:
            self.assertEqual(schema.extend_homes(psp_gate.strip(json.load(open(os.path.join(ROOT, "modes", "modes.json"))))), before)    # a default image: unchanged
            self.assertEqual(schema.MODES, before)
            schema.extend_homes({"modes": {"psp": {"emulator": "ppsspp"}, "x": {"emulator": "melonds"}, "../y": {"emulator": "ppsspp"}, "z": "no"}})
            schema.extend_homes({"modes": {"psp": {"emulator": "ppsspp"}}})
            self.assertEqual(schema.MODES, before + ["psp"])
            self.assertIn("psp", schema.KEYS["session.mode"]["choices"])    # the stored last system takes it too
        finally:
            schema.MODES[:] = before
