"""The device gate for the PSP and Other homes: an image for a device that does not list `psp-home` / `other-home` (the RG DS) has neither home, no origin, no
emulator section, no PPSSPP and no Other; a device that lists them gets both.   python3 -m unittest tests.unit.test_homes_gate"""
import json, os, re, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
import home_gate  # noqa: E402
import homes  # noqa: E402
import schema  # noqa: E402

BUILD = os.path.join(ROOT, "image", "build-system.sh")
WORDS = re.compile(r"wii ?u|other|(?<!system/)ppsspp(?!_libretro)|\bxmb\b|psp (home|menu)|psp_home|psphome", re.I)
FULL = json.load(open(os.path.join(ROOT, "modes", "modes.json")))


def stage(device, caps=None, **env_extra):
    """Run the image build's own staging lines (MS=, IMAGE_DEVICE=, GATED=, the case line) against a temp tree: (staged modes.json, files, env after)."""
    lines = open(BUILD).read().splitlines()
    pick = [l for l in lines if l.startswith(("MS=", "IMAGE_DEVICE=", "GATED=", "case \" $GATED"))]
    assert len(pick) == 4, pick
    with tempfile.TemporaryDirectory() as t:
        here = ROOT
        if caps is not None:       # a copy of the tree's modes/ and tools/ with this device file: a device the repo does not have
            here = os.path.join(t, "repo"); os.makedirs(os.path.join(here, "devices", "x"))
            for d in ("modes", "tools"): os.symlink(os.path.join(ROOT, d), os.path.join(here, d))
            json.dump({"capabilities": caps}, open(os.path.join(here, "devices", "x", "device.json"), "w"))
            device = "x"
        env = dict(os.environ, HERE=here, T=t, ARCH="amd64", PPSSPP_DIR="/x/ppsspp", OTHER_DIR="/x/other", **env_extra)
        env.pop("IMAGE_DEVICE", None)
        if device is not None:
            env["IMAGE_DEVICE"] = device
        r = subprocess.run(["bash", "-euc", "\n".join(pick) + '\necho "DIRS=${PPSSPP_DIR:-}|${OTHER_DIR:-}"'], env=env, check=True, capture_output=True, text=True)
        doc = json.load(open(os.path.join(t, "modes-stage", "modes.json")))
        files = sorted(os.listdir(os.path.join(t, "modes-stage")))
    return doc, files, r.stdout.strip().splitlines()[-1]


def no(doc, h, e, msg=""):
    """The home h (on emulator section e) is nowhere in the staged modes.json."""
    assert h not in doc["modes"] and h not in doc["origins"] and e not in doc and not [m for m in doc["modes"].values() if m.get("emulator") == e], msg


class Rgds(unittest.TestCase):
    """The RG DS file as committed: the PSP home is switched on (`capabilities`), the Other home is not offered."""
    def test_the_rgds_switch_is_psp_on_other_off(self):
        self.assertEqual(home_gate.capabilities(os.path.join(ROOT, "devices", "rgds", "device.json")), {"psp-home", "dsperate-dsi"})

    def test_the_rgds_image_has_the_psp_home_and_ppsspp_and_no_other_home_or_other(self):
        for dev in ("rgds", None):    # the default image device is the RG DS
            doc, _, dirs = stage(dev)
            for k in ("psp",): self.assertEqual(doc["modes"][k], FULL["modes"][k]); self.assertEqual(doc["origins"][k], FULL["origins"][k])
            self.assertEqual(doc["ppsspp"], FULL["ppsspp"])
            no(doc, "other", "other", dev)
            self.assertNotRegex(json.dumps(doc), re.compile(r"wii ?u|other", re.I), dev)
            self.assertEqual(dirs, "DIRS=/x/ppsspp|", dev)       # PPSSPP is staged into the image, Other is not

    def test_the_rgds_lists_the_psp_home_and_never_the_other_home(self):
        doc, _, _ = stage("rgds")
        listed = [h["id"] for h in homes.status(doc, [], caps=home_gate.capabilities(os.path.join(ROOT, "devices", "rgds", "device.json")))]
        self.assertIn("psp", listed); self.assertNotIn("other", listed)
        self.assertNotIn("other", [h["id"] for h in homes.status(doc, [], caps={"psp-home", "other-home"})])    # not even with the capability in hand: the staged file has no such home

    def test_everything_else_in_modes_is_untouched(self):
        doc, files, _ = stage("rgds")
        for k in ("3ds", "ds", "dsi", "hb", "twilight", "retro", "psp"):
            self.assertEqual(doc["modes"][k], FULL["modes"][k])
        self.assertEqual({k: v for k, v in FULL["origins"].items() if k != "other"}, doc["origins"])
        self.assertEqual({k: v for k, v in FULL.items() if k not in ("modes", "origins", "other")}, {k: v for k, v in doc.items() if k not in ("modes", "origins")})
        self.assertIn("eternalos-mode", files)


class Rp5(unittest.TestCase):
    """The Retroid Pocket 5 file (prepared before its first device run): same gate as the RG DS, the image builder accepts it as IMAGE_DEVICE."""
    def test_the_image_for_the_rp5_has_the_psp_home_and_ppsspp_and_no_wii_u_home_or_other(self):
        doc, _, dirs = stage("rp5")
        self.assertEqual(doc["modes"]["psp"], FULL["modes"]["psp"])
        no(doc, "other", "other", "rp5")
        self.assertEqual(dirs, "DIRS=/x/ppsspp|")

    def test_the_gate_script_takes_the_rp5_file(self):
        with tempfile.TemporaryDirectory() as t:
            m = os.path.join(t, "modes.json"); json.dump(FULL, open(m, "w"))
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "home_gate.py"), m, os.path.join(ROOT, "devices", "rp5", "device.json")], capture_output=True, text=True, check=True)
            self.assertEqual(r.stdout.split(), ["ppsspp"])

    def test_the_settings_pages_generator_takes_the_rp5_file(self):
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen-pages.py"), "--device-json", os.path.join(ROOT, "devices", "rp5", "device.json"), os.path.join(tempfile.gettempdir(), "rp5-pages.c")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


class PspSwitchedOff(unittest.TestCase):
    """The RG DS file with the switch off (`capabilities` empty), or a device with no profile: no PSP home, no PPSSPP, no Other."""
    def test_off_has_no_home_and_no_binary(self):
        for doc, dirs, msg in (*[(lambda r: (r[0], r[2], str(c)))(stage(None, caps=c)) for c in ([], ["x86_64"])], (lambda r: (r[0], r[2], "nope"))(stage("nope"))):
            for h, e in (("psp", "ppsspp"), ("other", "other")): no(doc, h, e, msg)
            self.assertNotRegex(json.dumps(doc), WORDS, msg)
            self.assertEqual(dirs, "DIRS=|", msg)

    def test_off_lists_no_home_even_with_the_capabilities_in_hand(self):
        doc, _, _ = stage(None, caps=[])
        listed = [h["id"] for h in homes.status(doc, [], caps={"psp-home", "other-home"})]
        self.assertEqual(sorted({"psp", "other"} & set(listed)), [])
        self.assertIn("ds", listed)

    def test_off_leaves_the_other_homes_alone(self):
        doc, _, _ = stage(None, caps=[])
        for k in ("3ds", "ds", "dsi", "hb", "twilight", "retro"):
            self.assertEqual(doc["modes"][k], FULL["modes"][k])


class NotOffered(unittest.TestCase):
    def test_a_device_without_the_capability_cannot_list_or_start_the_home(self):
        import modelib
        modes = FULL
        for h, cap in (("psp", "psp-home"), ("other", "other-home")):
            self.assertNotIn(h, [x["id"] for x in homes.status(modes, [], caps=set())])
            with self.assertRaises(modelib.SwitchError): modelib.validate(h, modes, caps=set())
            self.assertIn(h, [x["id"] for x in homes.status(modes, [], caps={cap})])


class CapableDevice(unittest.TestCase):
    def test_a_device_that_lists_them_gets_both_homes_and_both_binaries(self):
        doc, _, dirs = stage("deck")
        self.assertEqual(doc, {k: v for k, v in FULL.items() if k != "dsperate"})      # the Deck does not list dsperate-dsi: no DSperate section (tests/unit/test_dsperate_package.py)
        self.assertEqual(dirs, "DIRS=/x/ppsspp|/x/other")
        self.assertEqual({"psp", "other"} & {h["id"] for h in homes.status(doc, [], caps={"psp-home", "other-home"})}, {"psp", "other"})

    def test_each_home_follows_its_own_capability(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "device.json")
            for caps, want in ((["psp-home"], ("psp", "ppsspp")), (["other-home"], ("other", "other"))):
                json.dump({"capabilities": caps}, open(p, "w"))
                doc = home_gate.strip(FULL, home_gate.capabilities(p))
                self.assertEqual(sorted(set(("psp", "other")) & set(doc["modes"])), [want[0]])
                self.assertEqual(home_gate.gated_sections(doc), [want[1]])

    def test_a_missing_or_malformed_profile_offers_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            self.assertEqual(home_gate.capabilities(os.path.join(t, "none.json")), set())
            for body in ("{", "[]", '{"capabilities": "psp-home"}', '{"capabilities": [1, null]}'):
                open(os.path.join(t, "d.json"), "w").write(body)
                self.assertEqual(home_gate.capabilities(os.path.join(t, "d.json")), set(), body)

    def test_strip_is_idempotent_and_does_not_mutate(self):
        snap = json.dumps(FULL, sort_keys=True)
        once = home_gate.strip(FULL, set())
        self.assertEqual(snap, json.dumps(FULL, sort_keys=True))
        self.assertEqual(once, home_gate.strip(once, set()))


class Profiles(unittest.TestCase):
    def test_only_the_deck_lists_other_and_the_rgds_lists_only_psp(self):
        have = {}
        for d in os.listdir(os.path.join(ROOT, "devices")):
            p = os.path.join(ROOT, "devices", d, "device.json")
            if os.path.isfile(p):
                have[d] = sorted(json.load(open(p)).get("capabilities") or [])
        self.assertEqual(have["deck"], ["psp-home", "other-home"])
        self.assertEqual(have["rgds"], ["dsperate-dsi", "psp-home"])
        self.assertEqual(have["rp5"], ["3ds-home", "ds-home", "dsi-home", "psp-home"])   # the Retroid Pocket 5: the PSP home plus the DS family homes, no Other home
        self.assertEqual(sorted(d for d, c in have.items() if c), ["deck", "rgds", "rp5"])
        self.assertEqual([d for d, c in have.items() if "other-home" in c], ["deck"])

    def test_the_modes_requires_agree_with_the_schema(self):
        self.assertEqual(schema.MODE_REQUIRES, {k: v["requires"] for k, v in FULL["modes"].items() if v.get("requires")})
        self.assertEqual(schema.MODE_REQUIRES, {"psp": ["psp-home"], "other": ["other-home"]})

    def test_the_build_installs_each_binary_only_behind_its_dir_variable(self):
        src = open(BUILD).read()
        self.assertIn("cp -R '$MS'", src)
        self.assertNotIn("cp -R '$HERE/modes'", src)
        for l in src.splitlines():
            if l.lstrip().startswith("#"):
                continue
            if re.search(r"ppsspp|other", l, re.I) and not re.search(r"PPSSPP_DIR|OTHER_DIR|GATED|home_gate", l):
                self.fail(l[:120])


def psp_block(text):
    m = re.search(r"<!-- home:psp -->\n(.*?)<!-- /home:psp -->\n", text, re.S)
    return m.group(1) if m else None


class Copy(unittest.TestCase):
    RGDS = os.path.join(ROOT, "devices", "rgds", "device.json")

    def test_the_committed_pages_follow_the_rgds_switch(self):
        src = open(os.path.join(ROOT, "settings-app", "shared", "pages_gen.c")).read()
        self.assertNotRegex(src, re.compile(r"wii ?u", re.I))
        want = '"PSP"' in src
        self.assertEqual(want, "psp-home" in home_gate.capabilities(self.RGDS))
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen-pages.py"), "--check"], check=True)     # a flipped switch: run tools/gen-pages.py

    def test_pages_per_device_file_and_for_all_homes(self):
        def gen(*args):
            with tempfile.TemporaryDirectory() as t:
                subprocess.run([sys.executable, os.path.join(ROOT, "tools", "gen-pages.py"), *args, os.path.join(t, "p.c")], check=True)
                return open(os.path.join(t, "p.c")).read()
            
        with tempfile.TemporaryDirectory() as t:
            def dev(caps):
                p = os.path.join(t, "d%d.json" % len(caps)); json.dump({"capabilities": caps}, open(p, "w")); return p
            on, off, both = gen("--device-json", dev(["psp-home"])), gen("--device-json", dev([])), gen("--with-gated")
        self.assertEqual((on.count('"PSP"'), on.count('"Other"')), (1, 0))                  # on: the Settings row is there
        self.assertEqual((off.count('"PSP"'), off.count('"Other"')), (0, 0))                # off: no row
        self.assertEqual((both.count('"PSP"'), both.count('"Other"')), (1, 1))

    def test_the_settings_schema_has_one_gated_row_per_gated_home(self):
        vals = [r.get("val") for p in schema.PAGES if p["id"] == "switch" for r in p["rows"]]
        self.assertEqual([v for v in vals if v in schema.MODE_REQUIRES], ["psp", "other"])

    def test_the_faq_psp_line_is_there_exactly_when_the_switch_is_on(self):
        faq = open(os.path.join(ROOT, "docs", "user", "faq.md"), encoding="utf-8").read()
        block, on = psp_block(faq), "psp-home" in home_gate.capabilities(self.RGDS)
        self.assertEqual(block is not None, on, "devices/rgds/device.json and the <!-- home:psp --> block in docs/user/faq.md disagree: add or delete the block with the switch")
        if on: self.assertIn("system/psp/EBOOT.PBP", block); self.assertIn("own PSP system update", block)

    def test_no_user_docs_or_site_name_the_other_home_and_the_psp_home_only_in_its_faq_block(self):
        other = re.compile(r"wii ?u|other", re.I)
        for d in ("docs/user", "site", "README.md"):
            p = os.path.join(ROOT, d)
            paths = [p] if os.path.isfile(p) else [os.path.join(r, f) for r, _, fs in os.walk(p) for f in fs] if os.path.isdir(p) else []
            for q in paths:
                try:
                    text = open(q, encoding="utf-8").read()
                except (UnicodeDecodeError, OSError):
                    continue
                self.assertNotRegex(text, other, q)
                text = re.sub(r"<!-- home:psp -->\n.*?<!-- /home:psp -->\n", "", text, flags=re.S)   # every user page may name the PSP home, inside its block
                self.assertNotRegex(text, WORDS, q)


class OneAdapter(unittest.TestCase):
    """The PSP home reads and writes the shared fields under the store keys homesync's `apply` and the schema use: no second copy of the names."""
    def test_the_psp_store_keys_are_the_shared_ones(self):
        import homesync, psphome
        self.assertEqual(sorted(psphome.STORE.values()), sorted(["user.nickname", "user.language", "time.zone", "time.format", "time.dateformat"]))
        for k in psphome.STORE.values():
            self.assertIn(k, schema.KEYS)
            self.assertIn(k, homesync.SHARED.values())

    def test_a_psp_date_order_goes_through_homesync_and_comes_back(self):
        import psphome
        self.assertEqual(psphome.system_param({"time.dateformat": "dmy"}).get("ParamDateFormat"), "2")
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "ppsspp.ini")
            open(p, "w").write("[SystemParam]\nParamDateFormat = 2\nParamTimeFormat = 0\n")
            self.assertEqual(psphome.ini_fields(p), {"time.dateformat": "dmy", "time.format": "24h"})
