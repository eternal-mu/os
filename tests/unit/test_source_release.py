"""tools/source-release.py: the per-version GPL source bundle. The manifest must cover every GPL/LGPL component of the licence table."""
import hashlib, importlib.machinery, importlib.util, json, os, re, subprocess, sys, tempfile, tomllib, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOL = os.path.join(REPO, "tools", "source-release.py")


def load():
    spec = importlib.util.spec_from_loader("source_release", importlib.machinery.SourceFileLoader("source_release", TOOL))
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def sha(b): return hashlib.sha256(b).hexdigest()


TARBALL = b"fake upstream tarball"
COMPS = '''[[component]]
id = "gplthing"
name = "G"
version = "1"
licence = "GPL-2.0-only"
source = "x"
texts = ["gpl-2.0.txt"]
pins = ["gplpin"]
[[component]]
id = "deb"
name = "D"
version = "Debian 13 (trixie)"
licence = "LGPL-2.1+, MIT per package"
source = "x"
debian = true
packages = ["libbar*"]
[[component]]
id = "mit"
name = "M"
version = "1"
licence = "MIT"
source = "x"
texts = ["mit.txt"]
'''


def mini(repo, comps=COMPS, srcs="", extra_files=()):
    """A tiny repo layout the tool can read; returns the cache dir holding the one fake tarball."""
    def w(rel, data, mode="w"):
        p = os.path.join(repo, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, mode + ("b" if isinstance(data, bytes) else "")).write(data)
    w("licences/components.toml", comps)
    w("licences/source-pins.toml", srcs)
    w("devices/rgds/card/pins.txt", "gplpin|g.tar|%s|https://example.org/g.tar|GPL-2.0-only|k\n" % sha(TARBALL))
    w("devices/rgds/card/rocknix-files.txt", "")
    w("image/packages.txt", "libbarfoo libbaz\n")
    w("licences/runtime-packages.txt", "libbarx\n")
    for f, d in extra_files: w(f, d)
    cache = os.path.join(repo, "..", "cache-" + os.path.basename(repo)); os.makedirs(cache, exist_ok=True)
    open(os.path.join(cache, "g.tar"), "wb").write(TARBALL)
    return cache


class RealRepo(unittest.TestCase):
    def test_every_gpl_component_has_a_source_entry(self):
        sr = load()
        comps = tomllib.load(open(os.path.join(REPO, "licences/components.toml"), "rb"))["component"]
        gpl = {c["id"] for c in comps if "GPL" in c["licence"]}
        self.assertTrue({"kernel", "uboot", "azahar", "melonds", "busybox"} <= gpl)
        man, problems = sr.manifest(REPO)
        self.assertEqual(problems, [])
        self.assertTrue(gpl <= set(man), gpl - set(man))

    def test_proprietary_components_are_never_bundled(self):
        man, _ = load().manifest(REPO)
        for cid in ("libmali", "rockchip-ddr", "realtek-firmware"): self.assertNotIn(cid, man)

    def test_entries_are_pinned_or_repo_paths(self):
        man, _ = load().manifest(REPO)
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] == "tarball":
                    self.assertRegex(s["sha256"], r"^[0-9a-f]{64}$", cid); self.assertTrue(s["url"].startswith("https://"), cid)
                elif s["kind"] == "git":
                    self.assertRegex(s["commit"], r"^[0-9a-f]{40}$", cid); self.assertTrue(s["url"].startswith("https://"), cid)
                elif s["kind"] == "repo":
                    for p in s["paths"]: self.assertTrue(os.path.exists(os.path.join(REPO, p)), p)
                else:
                    self.assertEqual(s["kind"], "debian", cid)

    def test_every_shipped_package_is_in_a_debian_entry(self):
        man, _ = load().manifest(REPO)
        listed = {p for srcs in man.values() for s in srcs if s["kind"] == "debian" for p in s["packages"]}
        names = set()
        for f in ("licences/runtime-packages.txt", "image/packages.txt"):
            for ln in open(os.path.join(REPO, f)):
                if not ln.lstrip().startswith("#"): names |= set(ln.split())
        gen = importlib.machinery.SourceFileLoader("gl", os.path.join(REPO, "tools", "gen-licences")).load_module()
        comps = gen.load(os.path.join(REPO, "licences/components.toml"))
        per, _ = gen.claim(comps, sorted(names), [])
        want = {p for c in comps if "GPL" in c["licence"] and c.get("debian") for p in per[c["id"]]}
        self.assertTrue(want and want <= listed, want - listed)

    def test_dry_run_on_the_real_repo_lists_and_fetches_nothing(self):
        p = subprocess.run([sys.executable, TOOL, "build", "--version", "t", "--dry-run", "--out", "/nonexistent/never"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        for w in ("kernel", "uboot", "azahar", "melonds", "busybox"): self.assertIn(w, p.stdout)
        self.assertFalse(os.path.exists("/nonexistent"))


class Mini(unittest.TestCase):
    def setUp(self):
        self.sr = load(); self.t = tempfile.mkdtemp(); self.repo = os.path.join(self.t, "r"); os.makedirs(self.repo)

    def test_missing_gpl_component_source_fails_and_non_gpl_is_not_required(self):
        comps = COMPS.replace('pins = ["gplpin"]\n', "")           # gplthing now has no source
        mini(self.repo, comps)
        man, problems = self.sr.manifest(self.repo)
        self.assertTrue(any("gplthing" in p for p in problems), problems)
        self.assertFalse(any("mit" in p.split(":")[0] for p in problems), problems)
        self.assertIn("deb", man)

    def test_unpinned_tarball_and_missing_repo_path_are_problems(self):
        srcs = '[[source]]\ncomponent="gplthing"\nkind="tarball"\nurl="http://x/y.tgz"\nsha256="abc"\nname="y.tgz"\n' \
               '[[source]]\ncomponent="gplthing"\nkind="repo"\npaths=["nope/here"]\n'
        mini(self.repo, srcs=srcs)
        _, problems = self.sr.manifest(self.repo)
        self.assertTrue(any("sha256" in p for p in problems), problems)
        self.assertTrue(any("nope/here" in p for p in problems), problems)

    def test_source_entry_for_unknown_component_is_a_problem(self):
        mini(self.repo, srcs='[[source]]\ncomponent="ghost"\nkind="repo"\npaths=["licences"]\n')
        self.assertTrue(any("ghost" in p for p in self.sr.manifest(self.repo)[1]))

    def run_build(self, *a):
        return subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)

    def test_offline_build_from_cache_writes_bundle_and_sums(self):
        srcs = '[[source]]\ncomponent="gplthing"\nkind="repo"\npaths=["licences/components.toml"]\n'
        cache = mini(self.repo, srcs=srcs); out = os.path.join(self.t, "out")
        p = self.run_build("build", "--repo", self.repo, "--version", "1.2", "--out", out, "--cache", cache, "--offline")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        b = os.path.join(out, "eternalos-source-1.2")
        self.assertEqual(open(os.path.join(b, "upstream", "g.tar"), "rb").read(), TARBALL)
        self.assertTrue(os.path.isfile(os.path.join(b, "ours", "licences", "components.toml")))
        md = open(os.path.join(b, "SOURCES.md")).read()
        self.assertIn("gplthing", md); self.assertIn(sha(TARBALL), md); self.assertIn("deb", md)
        sums = dict(l.split("  ", 1)[::-1] for l in open(os.path.join(b, "sha256sums")).read().splitlines())
        self.assertEqual(sums["upstream/g.tar"], sha(TARBALL))
        self.assertNotIn("sha256sums", sums)
        for rel, h in sums.items(): self.assertEqual(sha(open(os.path.join(b, rel), "rb").read()), h, rel)
        self.assertIn("libbarfoo", open(os.path.join(b, "debian", "deb.packages")).read())

    def test_cache_with_wrong_sha_offline_fails_and_writes_no_bundle(self):
        cache = mini(self.repo); open(os.path.join(cache, "g.tar"), "wb").write(b"tampered"); out = os.path.join(self.t, "out")
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--cache", cache, "--offline")
        self.assertNotEqual(p.returncode, 0); self.assertIn("sha256", p.stdout + p.stderr)
        self.assertFalse(os.path.exists(os.path.join(out, "eternalos-source-1")))

    def test_dry_run_does_not_touch_cache_or_out(self):
        cache = mini(self.repo); os.remove(os.path.join(cache, "g.tar")); out = os.path.join(self.t, "out")
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--cache", cache, "--dry-run")
        self.assertEqual(p.returncode, 0, p.stderr); self.assertIn("g.tar", p.stdout)
        self.assertFalse(os.path.exists(out)); self.assertEqual(os.listdir(cache), [])

    def test_nintendo_file_or_private_key_in_our_files_refused(self):
        for rel, data in (("pay/boot9.bin", "x"), ("pay/game.cia", "x"), ("pay/k.pem", "-----BEGIN OPENSSH PRIVATE KEY-----\nAA\n")):
            with self.subTest(rel):
                repo = os.path.join(self.t, "r-" + os.path.basename(rel)); os.makedirs(repo)
                cache = mini(repo, srcs='[[source]]\ncomponent="gplthing"\nkind="repo"\npaths=["pay"]\n', extra_files=[(rel, data)])
                out = os.path.join(self.t, "o-" + os.path.basename(rel))
                p = self.run_build("build", "--repo", repo, "--version", "1", "--out", out, "--cache", cache, "--offline")
                self.assertNotEqual(p.returncode, 0); self.assertFalse(os.path.exists(os.path.join(out, "eternalos-source-1")))

    def test_existing_bundle_dir_is_never_overwritten(self):
        cache = mini(self.repo); out = os.path.join(self.t, "out"); os.makedirs(os.path.join(out, "eternalos-source-1"))
        open(os.path.join(out, "eternalos-source-1", "keep"), "w").write("x")
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--cache", cache, "--offline")
        self.assertNotEqual(p.returncode, 0); self.assertTrue(os.path.exists(os.path.join(out, "eternalos-source-1", "keep")))

    def test_strict_fails_on_unpinned_debian_sources(self):
        cache = mini(self.repo); out = os.path.join(self.t, "out")
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--cache", cache, "--offline", "--strict")
        self.assertNotEqual(p.returncode, 0); self.assertIn("deb", p.stdout + p.stderr)

    def test_bad_version_refused(self):
        cache = mini(self.repo)
        p = self.run_build("build", "--repo", self.repo, "--version", "../x", "--out", os.path.join(self.t, "o"), "--cache", cache, "--offline")
        self.assertNotEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
