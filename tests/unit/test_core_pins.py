"""Core pins come from our pin-list.json (docs/classic-consoles.md, "Cores"): tools/sync-core-pins.py copies repo, commit and licence of every pin file
that names an core id (`upstream=<id>`) and records the lock entries it used in retroarch/upstream-lock.json. These tests fail when a pin drifts from that
record, when the record drifts from the real lock (if a CE checkout is next to this one), and check the sync tool itself on a fake lock."""
import glob, importlib.util, json, os, re, subprocess, tempfile, unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
SPEC = importlib.util.spec_from_file_location("sync_core_pins", os.path.join(ROOT, "tools", "sync-core-pins.py"))
S = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(S)

CE = os.environ.get("CE_REPO") or os.path.expanduser("~/Documents/GitHub/pin-source")


def lock(**over):
    c = lambda i, repo, commit, lic="GPL-2.0-or-later": {"id": i, "repo": repo, "commit": commit, "describe": "d-" + commit[:7], "license": lic, "systems": [i]}
    d = {"cores": [c("aaa", "https://example.org/a.git", "a" * 40), c("bbb", "https://example.org/b.git", "b" * 40, "MPL-2.0"), c("ccc", "https://example.org/c.git", "c" * 40)]}
    d.update(over)
    return d


PIN = "# header comment\nupstream=%s\nrepo=%s\ncommit=%s\nlicence=%s\nsubmodules=0\nbuild=make\nargs=\"x=1 y=2\"\nout=%s_libretro.so\n"


class SyncTool(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.d, "retroarch", "cores"))
        os.makedirs(os.path.join(self.d, "mupen64plus"))
        self.w("retroarch/cores/a.pin", PIN % ("aaa", "https://old.example/a", "0" * 40, "GPL-2.0-only", "a"))
        self.w("retroarch/cores/b.pin", PIN % ("bbb", "https://old.example/b", "1" * 40, "GPL-2.0-only", "b"))
        self.w("retroarch/cores/own.pin", "not_upstream=a tool of our own, not a core\nrepo=https://example.org/own\ncommit=" + "9" * 40 + "\nbuild=make\nout=own.so\n")   # no upstream= : left alone
        self.w("mupen64plus/core.pin", "upstream=ccc\nrepo=https://old.example/c\ncommit=" + "2" * 40 + "\nlicence=GPL-2.0-only\n")

    def tearDown(self):
        subprocess.run(["rm", "-rf", self.d])

    def w(self, rel, text):
        with open(os.path.join(self.d, rel), "w") as f:
            f.write(text)

    def r(self, rel):
        with open(os.path.join(self.d, rel)) as f:
            return f.read()

    def test_sync_rewrites_repo_commit_and_licence_and_keeps_the_rest(self):
        S.sync(self.d, lock(), "refs/x", "f" * 40)
        t = self.r("retroarch/cores/a.pin")
        self.assertIn("repo=https://example.org/a\n", t)
        self.assertIn("commit=" + "a" * 40 + "\n", t)
        self.assertIn("licence=GPL-2.0-or-later\n", t)
        self.assertIn('args="x=1 y=2"\n', t)
        self.assertTrue(t.startswith("# header comment\n"))
        self.assertIn("licence=MPL-2.0\n", self.r("retroarch/cores/b.pin"))
        self.assertIn("commit=" + "c" * 40, self.r("mupen64plus/core.pin"))

    def test_pins_without_an_upstream_id_are_untouched(self):
        before = self.r("retroarch/cores/own.pin")
        S.sync(self.d, lock(), "refs/x", "f" * 40)
        self.assertEqual(self.r("retroarch/cores/own.pin"), before)

    def test_sync_records_the_ce_commit_and_only_the_used_entries(self):
        S.sync(self.d, lock(), "refs/x", "f" * 40)
        rec = json.loads(self.r("retroarch/upstream-lock.json"))
        self.assertEqual((rec["ce_commit"], rec["ce_ref"]), ("f" * 40, "refs/x"))
        self.assertEqual(set(rec["cores"]), {"aaa", "bbb", "ccc"})
        self.assertEqual(rec["cores"]["bbb"]["commit"], "b" * 40)

    def test_check_is_clean_after_a_sync_and_names_each_drifted_pin(self):
        S.sync(self.d, lock(), "refs/x", "f" * 40)
        self.assertEqual(S.check(self.d), [])
        self.w("retroarch/cores/a.pin", self.r("retroarch/cores/a.pin").replace("a" * 40, "d" * 40))
        probs = S.check(self.d)
        self.assertEqual(len(probs), 1)
        self.assertIn("a.pin", probs[0])

    def test_check_flags_an_unknown_id_and_a_missing_record(self):
        self.assertTrue(S.check(self.d))   # no record yet
        S.sync(self.d, lock(), "refs/x", "f" * 40)
        self.w("retroarch/cores/z.pin", PIN % ("zzz", "https://x/z", "3" * 40, "MIT", "z"))
        self.assertTrue(any("zzz" in p for p in S.check(self.d)))

    def test_sync_refuses_an_id_the_lock_does_not_have_and_writes_nothing(self):
        self.w("retroarch/cores/z.pin", PIN % ("zzz", "https://x/z", "3" * 40, "MIT", "z"))
        before = self.r("retroarch/cores/a.pin")
        with self.assertRaises(SystemExit):
            S.sync(self.d, lock(), "refs/x", "f" * 40)
        self.assertEqual(self.r("retroarch/cores/a.pin"), before)
        self.assertFalse(os.path.exists(os.path.join(self.d, "retroarch", "upstream-lock.json")))

    def test_sync_refuses_an_empty_or_malformed_lock(self):
        for bad in ({}, {"cores": []}, {"cores": [{"id": "aaa"}]}):
            with self.assertRaises(SystemExit):
                S.sync(self.d, bad, "refs/x", "f" * 40)

    def test_non_gpl_compatible_licence_is_refused(self):
        l = lock()
        l["cores"][0]["license"] = "CC-BY-NC-4.0"
        with self.assertRaises(SystemExit):
            S.sync(self.d, l, "refs/x", "f" * 40)


class RealPins(unittest.TestCase):
    """The checked-in pins against the checked-in record, and the record against the real lock when a CE checkout is available."""

    def pins(self):
        return sorted(glob.glob(os.path.join(ROOT, "retroarch", "cores", "*.pin")) + glob.glob(os.path.join(ROOT, "mupen64plus", "*.pin")))

    def test_every_pin_matches_the_record_it_was_synced_from(self):
        self.assertEqual(S.check(ROOT), [])

    def test_the_record_names_a_ce_commit(self):
        rec = json.load(open(os.path.join(ROOT, "retroarch", "upstream-lock.json")))
        self.assertRegex(rec["ce_commit"], r"^[0-9a-f]{40}$")
        self.assertTrue(rec["cores"])

    def test_every_pin_is_an_upstream_core_or_says_why_not(self):
        for p in self.pins():
            t = open(p).read()
            self.assertTrue(re.search(r"^upstream=\S+$", t, re.M) or re.search(r"^not_upstream=.{10,}$", t, re.M), os.path.relpath(p, ROOT))

    def test_pins_hold_full_commits(self):
        for p in self.pins():
            self.assertRegex(open(p).read(), r"(?m)^commit=[0-9a-f]{40}$", p)

    def test_the_record_matches_the_real_lock_at_the_recorded_commit(self):
        rec = json.load(open(os.path.join(ROOT, "retroarch", "upstream-lock.json")))
        if not os.path.isdir(os.path.join(CE, ".git")):
            self.skipTest("no CE checkout")
        r = subprocess.run(["git", "-C", CE, "show", rec["ce_commit"] + ":pin-list.json"], capture_output=True, text=True)
        if r.returncode:
            self.skipTest("recorded CE commit not in this checkout")
        real = {c["id"]: c for c in json.loads(r.stdout)["cores"]}
        for i, c in rec["cores"].items():
            self.assertEqual((c["repo"], c["commit"]), (real[i]["repo"], real[i]["commit"]), i)

    def test_every_pin_is_in_the_source_bundle_and_submodules_are_fetched(self):
        # tools/source-release.py bundles a git pin as a tarball; a pin that builds submodules needs `submodules = true` or the bundle lacks their source
        try:
            import tomllib
        except ImportError:                                                        # pragma: no cover
            self.skipTest("no tomllib")
        entries = {e["pinfile"]: e for e in tomllib.load(open(os.path.join(ROOT, "licences", "source-pins.toml"), "rb"))["source"] if e.get("pinfile")}
        for p in self.pins():
            rel = os.path.relpath(p, ROOT)
            self.assertIn(rel, entries, rel + " is not in licences/source-pins.toml")
            wants = bool(re.search(r"(?m)^submodules=1$", open(p).read()))
            self.assertEqual(bool(entries[rel].get("submodules")), wants, rel)
        for rel in entries:
            if rel.startswith(("retroarch/cores/", "mupen64plus/")):
                self.assertTrue(os.path.isfile(os.path.join(ROOT, rel)), rel + " is listed but missing")

    def test_modes_json_cores_are_files_the_pins_build(self):
        modes = json.load(open(os.path.join(ROOT, "modes", "modes.json")))
        outs = set()
        for p in glob.glob(os.path.join(ROOT, "retroarch", "cores", "*.pin")):
            m = re.search(r"(?m)^out=(\S+)$", open(p).read())
            outs.add(os.path.basename(m.group(1)))
            # the build output name may differ from the installed name; a pin says so with install=
            m2 = re.search(r"(?m)^install=(\S+)$", open(p).read())
            if m2:
                outs.add(m2.group(1))
        for system, core in modes["retroarch"]["cores"].items():
            self.assertIn(core, outs, "%s: no pin builds %s" % (system, core))

    def test_the_ds_hardcore_core_is_pinned_unmodified_with_every_dependency_pinned(self):
        # docs/ra-hardcore.md option a: the RA-approved melonDS DS core at a release tag, no patches, nothing fetched at build time beyond the pins
        core = open(os.path.join(ROOT, "retroarch", "cores", "melondsds.pin")).read()
        self.assertRegex(core, r"(?m)^tag=v1\.4\.0$")
        self.assertRegex(core, r"(?m)^commit=f394adbacb5722ee97c1b37c8064da9a25818310$")
        self.assertRegex(core, r"(?m)^licence=GPL-3\.0-or-later$")
        self.assertRegex(core, r"(?m)^deps=melondsds$")
        self.assertFalse(glob.glob(os.path.join(ROOT, "retroarch", "patches", "melondsds*")), "the RA-approved core must stay unmodified")
        modes = json.load(open(os.path.join(ROOT, "modes", "modes.json")))
        self.assertEqual(modes["retroarch"]["ds_core"], "melondsds_libretro.so")
        self.assertIn("melondsds_libretro.so", core)
        deps = sorted(glob.glob(os.path.join(ROOT, "retroarch", "deps", "melondsds", "*.pin")))
        self.assertGreaterEqual(len(deps), 11)
        try:
            import tomllib
            entries = {e["pinfile"] for e in tomllib.load(open(os.path.join(ROOT, "licences", "source-pins.toml"), "rb"))["source"] if e.get("pinfile")}
        except ImportError:                                                        # pragma: no cover
            entries = None
        for d in deps:
            rel, t = os.path.relpath(d, ROOT), open(d).read()
            self.assertRegex(t, r"(?m)^commit=[0-9a-f]{40}$", rel)
            self.assertRegex(t, r"(?m)^repo=https://\S+$", rel)
            self.assertRegex(t, r"(?m)^licence=\S+", rel)
            if entries is not None:
                self.assertIn(rel, entries, rel + " is not in licences/source-pins.toml")


if __name__ == "__main__":
    unittest.main()
