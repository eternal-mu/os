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
        self.assertTrue({"kernel", "uboot", "azahar", "melonds", "ppsspp", "busybox"} <= gpl)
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

    def test_prefetch_only_checks_the_cache_and_writes_no_bundle_and_needs_no_image_list(self):
        cache = mini(self.repo); out = os.path.join(self.t, "out")
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--cache", cache, "--offline", "--prefetch", "--strict")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr); self.assertIn("prefetched 1 upstream", p.stdout)   # --strict without --image-packages would fail a real build
        self.assertFalse(os.path.exists(out))
        os.remove(os.path.join(cache, "g.tar"))
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--cache", cache, "--offline", "--prefetch")
        self.assertNotEqual(p.returncode, 0); self.assertIn("not in the cache", p.stdout + p.stderr)
        p = self.run_build("build", "--repo", self.repo, "--version", "1", "--out", out, "--prefetch")
        self.assertNotEqual(p.returncode, 0); self.assertIn("--cache", p.stdout + p.stderr)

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


# ---- Debian sources pinned to a snapshot.debian.org timestamp (image/debian-snapshot) -------------------------------------------------
TS = "20261215T000000Z"
SRC_FILES = {"barsrc_1.0-1.dsc": b"dsc of barsrc", "barsrc_1.0.orig.tar.gz": b"barsrc tarball",
             "libbaz_2-1.dsc": b"dsc of libbaz", "libbaz_2.orig.tar.xz": b"libbaz tarball",
             "extra_9-1.dsc": b"dsc of a source no image binary comes from", "extra_9.orig.tar.xz": b"extra tarball"}
STATUS = """Package: libbarfoo
Status: install ok installed
Architecture: arm64
Source: barsrc (1.0-1)
Version: 1.0-1+b1
Description: foo

Package: libbarx
Status: install ok installed
Architecture: all
Source: barsrc
Version: 1.0-1
Description: x

Package: libbaz
Status: install ok installed
Architecture: arm64
Version: 2-1
Description: baz

Package: leftover
Status: deinstall ok config-files
Architecture: arm64
Version: 9-1
Source: extra
Description: removed, config only
"""


def sources_index(files=SRC_FILES):
    def stanza(pkg, ver, dirn, names):
        return "Package: %s\nVersion: %s\nDirectory: %s\nChecksums-Sha256:\n%s\n" % (pkg, ver, dirn, "".join(" %s %d %s\n" % (sha(files[n]), len(files[n]), n) for n in names))
    return "\n".join([stanza("barsrc", "1.0-1", "pool/main/b/barsrc", ["barsrc_1.0-1.dsc", "barsrc_1.0.orig.tar.gz"]),
                      stanza("libbaz", "2-1", "pool/main/libb/libbaz", ["libbaz_2-1.dsc", "libbaz_2.orig.tar.xz"]),
                      stanza("extra", "9-1", "pool/main/e/extra", ["extra_9-1.dsc", "extra_9.orig.tar.xz"])]).encode()


def snapshot_cache(cache, files=SRC_FILES, index=None):
    """Lay out the snapshot files a --offline run reads: dists/trixie/Release, main/source/Sources.xz, the pool files."""
    import lzma
    root = os.path.join(cache, "debian", TS); xz = lzma.compress(index if index is not None else sources_index(files))
    def w(rel, data):
        p = os.path.join(root, rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(data)
    w("dists/trixie/Release", ("Suite: stable\nSHA256:\n %s %d main/source/Sources.xz\n" % (sha(xz), len(xz))).encode())
    w("dists/trixie/main/source/Sources.xz", xz)
    dirs = {"barsrc": "pool/main/b/barsrc", "libbaz": "pool/main/libb/libbaz", "extra": "pool/main/e/extra"}
    for n, d in files.items(): w(dirs[n.split("_")[0]] + "/" + n, d)


class DebianPins(unittest.TestCase):
    def setUp(self):
        self.sr = load(); self.t = tempfile.mkdtemp(); self.repo = os.path.join(self.t, "r"); os.makedirs(self.repo)
        self.cache = mini(self.repo, extra_files=[("image/debian-snapshot", "# pin\n" + TS + "\n")])
        snapshot_cache(self.cache); self.status = os.path.join(self.t, "status"); open(self.status, "w").write(STATUS)
        self.out = os.path.join(self.t, "out")

    def build(self, *extra, status=True):
        a = ["build", "--repo", self.repo, "--version", "1", "--out", self.out, "--cache", self.cache, "--offline", *extra]
        if status: a += ["--image-packages", self.status]
        return subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True)

    def test_parse_status_keeps_installed_only_and_resolves_source_names(self):
        got = {p["package"]: (p["source"], p["source_version"]) for p in self.sr.parse_status(STATUS)}
        self.assertEqual(got, {"libbarfoo": ("barsrc", "1.0-1"), "libbarx": ("barsrc", "1.0-1"), "libbaz": ("libbaz", "2-1")})

    def test_snapshot_timestamp_is_read_and_validated(self):
        self.assertEqual(self.sr.snapshot_ts(self.repo), TS)
        open(os.path.join(self.repo, "image/debian-snapshot"), "w").write("yesterday\n")
        with self.assertRaises(SystemExit): self.sr.snapshot_ts(self.repo)

    def test_strict_passes_when_every_source_is_pinned_and_bundles_exactly_the_image_sources(self):
        p = self.build("--strict"); self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        b = os.path.join(self.out, "eternalos-source-1"); got = sorted(os.listdir(os.path.join(b, "debian", "sources")))
        self.assertEqual(got, ["barsrc_1.0-1.dsc", "barsrc_1.0.orig.tar.gz", "libbaz_2-1.dsc", "libbaz_2.orig.tar.xz"])   # no 'extra'
        m = json.load(open(os.path.join(b, "manifest.json")))
        self.assertEqual(m["unpinned"], []); self.assertEqual(m["debian"]["snapshot"], TS)
        src = {s["source"]: s for s in m["debian"]["sources"]}
        self.assertEqual(src["barsrc"]["dsc_sha256"], sha(SRC_FILES["barsrc_1.0-1.dsc"])); self.assertEqual(src["barsrc"]["binaries"], ["libbarfoo", "libbarx"])
        sums = dict(l.split("  ", 1)[::-1] for l in open(os.path.join(b, "sha256sums")).read().splitlines())
        self.assertEqual(sums["debian/sources/libbaz_2.orig.tar.xz"], sha(SRC_FILES["libbaz_2.orig.tar.xz"]))
        self.assertIn(TS, open(os.path.join(b, "SOURCES.md")).read()); self.assertNotIn("Not pinned by hash", open(os.path.join(b, "SOURCES.md")).read())
        self.assertFalse(os.path.exists(os.path.join(b, "debian", "fetch.sh")))

    def test_strict_still_fails_without_the_image_package_list(self):
        p = self.build("--strict", status=False); self.assertNotEqual(p.returncode, 0); self.assertIn("deb", p.stdout + p.stderr)

    def test_binary_whose_source_is_not_in_the_snapshot_fails_and_writes_no_bundle(self):
        open(self.status, "a").write("\nPackage: ghostlib\nStatus: install ok installed\nVersion: 3-1\nArchitecture: arm64\n")
        p = self.build("--strict"); self.assertNotEqual(p.returncode, 0); self.assertIn("ghostlib", p.stdout + p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "eternalos-source-1")))

    def test_cached_source_file_with_wrong_sha_fails(self):
        d = os.path.join(self.cache, "debian", TS, "pool/main/b/barsrc/barsrc_1.0.orig.tar.gz"); open(d, "wb").write(b"tampered")
        p = self.build("--strict"); self.assertNotEqual(p.returncode, 0); self.assertIn("sha256", p.stdout + p.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "eternalos-source-1")))

    def test_sources_index_not_matching_the_release_file_fails(self):
        snapshot_cache(self.cache, index=b"Package: barsrc\nVersion: 1.0-1\n"); r = os.path.join(self.cache, "debian", TS, "dists/trixie/Release")
        import lzma; open(r, "w").write("SHA256:\n %s 1 main/source/Sources.xz\n" % sha(b"other"))
        p = self.build("--strict"); self.assertNotEqual(p.returncode, 0); self.assertIn("Sources.xz", p.stdout + p.stderr)

    def test_a_claimed_package_missing_from_the_image_fails(self):
        open(self.status, "w").write(STATUS.replace("Package: libbarx", "Package: libbarother"))   # libbarx is in runtime-packages.txt, so claimed by 'deb'
        p = self.build("--strict"); self.assertNotEqual(p.returncode, 0); self.assertIn("libbarx", p.stdout + p.stderr)

    def test_strict_needs_the_card_kernel_config_when_there_is_a_kernel_component(self):
        comps = COMPS + '[[component]]\nid = "kernel"\nname = "K"\nversion = "7"\nlicence = "GPL-2.0-only"\nsource = "x"\ntexts = ["gpl-2.0.txt"]\npins = ["gplpin"]\n'
        mini(self.repo, comps, extra_files=[("image/debian-snapshot", TS + "\n")])
        p = self.build("--strict"); self.assertNotEqual(p.returncode, 0); self.assertIn("kernel.config.card", p.stdout + p.stderr)
        kc = os.path.join(self.t, "kernel.config.card"); open(kc, "w").write("CONFIG_RD_ZSTD=y\n")
        p = self.build("--strict", "--kernel-config", kc); self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        b = os.path.join(self.out, "eternalos-source-1")
        self.assertEqual(open(os.path.join(b, "ours/devices/rgds/card/kernel.config.card")).read(), "CONFIG_RD_ZSTD=y\n")
        self.assertIn("kernel.config.card", open(os.path.join(b, "SOURCES.md")).read())

    def test_dry_run_with_the_image_list_fetches_nothing(self):
        os.remove(os.path.join(self.cache, "g.tar")); import shutil; shutil.rmtree(os.path.join(self.cache, "debian"))
        p = self.build("--dry-run", "--strict"); self.assertEqual(p.returncode, 0, p.stdout + p.stderr); self.assertIn("3 installed", p.stdout)
        self.assertFalse(os.path.exists(self.out))


class SinglePlaceAndOutputs(unittest.TestCase):
    def test_real_snapshot_pin_is_a_valid_timestamp(self):
        self.assertRegex(load().snapshot_ts(REPO), r"^\d{8}T\d{6}Z$")

    def test_image_build_uses_the_pinned_snapshot_and_keeps_the_dpkg_status(self):
        s = open(os.path.join(REPO, "image/build-system.sh")).read()
        self.assertIn("snapshot.debian.org/archive/debian/", s); self.assertIn("image/debian-snapshot", s)
        self.assertNotIn("http://deb.debian.org/debian", s); self.assertIn("var/lib/dpkg/status", s)

    def test_card_build_writes_kernel_config_to_the_release_outputs(self):
        s = open(os.path.join(REPO, "devices/rgds/card/sources.sh")).read()
        self.assertRegex(s, r'cp "\$KCFG" "\$OUT/kernel\.config\.card"')

    def test_azahar_version_is_written_only_in_azahar_pin(self):
        pin = open(os.path.join(REPO, "azahar/PIN")).read(); tag = re.search(r"^tag=(\S+)", pin, re.M).group(1)
        build = open(os.path.join(REPO, "host/mac/build.sh")).read()
        self.assertNotIn(tag, build); self.assertIn("azahar/PIN", build); self.assertIn('--branch "$tag"', build)
        self.assertNotIn(tag, open(os.path.join(REPO, "docs/source-release.md")).read().replace("`azahar/PIN`", ""))   # the doc names the file, not a second copy


class FetchGit(unittest.TestCase):
    def test_remote_origin_is_set_before_submodules_so_relative_submodule_urls_resolve(self):
        """A pinned repo whose .gitmodules uses `../Name.git` needs remote.origin.url: without it `submodule update` fails (found by the release CI)."""
        from unittest import mock
        m = load(); calls = []
        with tempfile.TemporaryDirectory() as cache, mock.patch.object(m, "git", side_effect=lambda *a, **k: calls.append(a)), \
             mock.patch.object(m.subprocess, "run", side_effect=lambda *a, **k: mock.Mock(stdout="c0ffee\n", returncode=0)), mock.patch.object(m.os, "replace"):
            m.fetch_git({"name": "core.tar.gz", "url": "https://example.org/o/core.git", "commit": "c0ffee", "submodules": True}, cache, False)
        names = [c[0] if c[0] != "-c" else c[2] for c in calls]
        self.assertIn("remote", names)
        self.assertLess(names.index("remote"), names.index("submodule"))
        self.assertEqual([c for c in calls if c[0] == "remote"][0][1:], ("add", "origin", "https://example.org/o/core.git"))


# ---- the bundle as numbered parts under GitHub's per-asset limit ------------------------------------------------------------------------
class Parts(unittest.TestCase):
    def setUp(self):
        import io, lzma, shutil, tarfile
        self.t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.t)
        self.sr = load(); self.out = os.path.join(self.t, "out")
        self.archive = os.path.join(self.t, "eternalos-source-9.tar.xz")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for n in ("a", "b", "c"):
                d = os.urandom(3000); ti = tarfile.TarInfo("eternalos-source-9/upstream/" + n); ti.size = len(d); tf.addfile(ti, io.BytesIO(d))
        open(self.archive, "wb").write(lzma.compress(buf.getvalue()))
        self.size = os.path.getsize(self.archive)

    def split(self, cap, *extra):
        return subprocess.run([sys.executable, TOOL, "split", "--archive", self.archive, "--version", "9", "--out", self.out, "--max-part-bytes", str(cap), *extra], capture_output=True, text=True)

    def verify(self, *extra):
        return subprocess.run([sys.executable, TOOL, "verify", self.out, *extra], capture_output=True, text=True)

    def parts(self): return sorted(f for f in os.listdir(self.out) if ".tar.xz." in f)

    def test_over_the_cap_it_splits_into_numbered_parts_that_cat_back_to_the_archive(self):
        cap = self.size // 3 + 1
        p = self.split(cap); self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.parts(), ["eternalos-source-9.tar.xz.00%d" % i for i in (1, 2, 3)])
        sizes = [os.path.getsize(os.path.join(self.out, f)) for f in self.parts()]
        self.assertTrue(all(s <= cap for s in sizes)); self.assertEqual(sum(sizes), self.size)
        joined = b"".join(open(os.path.join(self.out, f), "rb").read() for f in self.parts())
        self.assertEqual(joined, open(self.archive, "rb").read())
        self.assertTrue(os.path.isfile(os.path.join(self.out, "eternalos-source-9.README.txt")))
        v = self.verify("--deep"); self.assertEqual(v.returncode, 0, v.stdout + v.stderr)

    def test_one_checksum_file_covers_every_part_in_sha256sum_format(self):
        self.split(self.size // 2 + 1)
        lines = open(os.path.join(self.out, "SOURCES.sha256")).read().splitlines()
        self.assertEqual([l.split("  ")[1] for l in lines], self.parts())
        for l in lines:
            h, n = l.split("  "); self.assertEqual(h, sha(open(os.path.join(self.out, n), "rb").read()))
        c = subprocess.run(["sha256sum", "-c", "--quiet", "SOURCES.sha256"], cwd=self.out, capture_output=True, text=True)
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)

    def test_under_the_cap_it_is_one_part(self):
        p = self.split(self.size + 10); self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(self.parts(), ["eternalos-source-9.tar.xz.001"])
        self.assertEqual(self.verify().returncode, 0)

    def test_default_cap_is_under_the_github_limit_and_a_cap_over_it_is_refused(self):
        self.assertLess(self.sr.DEFAULT_PART_BYTES, 2 * 1024 ** 3 - 1)
        for bad in ("0", str(2 * 1024 ** 3)):
            p = self.split(bad); self.assertNotEqual(p.returncode, 0, bad)
            self.assertFalse(os.path.exists(os.path.join(self.out, "SOURCES.sha256")))

    def test_missing_corrupted_extra_or_renumbered_part_fails_verify(self):
        self.split(self.size // 3 + 1); names = self.parts()
        self.assertEqual(self.verify().returncode, 0)
        mid = os.path.join(self.out, names[1]); keep = open(mid, "rb").read()
        os.remove(mid); p = self.verify(); self.assertNotEqual(p.returncode, 0); self.assertIn(names[1], p.stdout + p.stderr)
        open(mid, "wb").write(keep[:-1] + bytes([keep[-1] ^ 1])); p = self.verify()
        self.assertNotEqual(p.returncode, 0); self.assertIn(names[1], p.stdout + p.stderr)
        open(mid, "wb").write(keep)
        last = os.path.join(self.out, names[-1]); keep2 = open(last, "rb").read(); open(last, "wb").write(keep2[:-5])   # truncated
        self.assertNotEqual(self.verify().returncode, 0); open(last, "wb").write(keep2)
        open(os.path.join(self.out, "eternalos-source-9.tar.xz.004"), "wb").write(b"stray")                                  # unlisted part
        p = self.verify(); self.assertNotEqual(p.returncode, 0); self.assertIn("004", p.stdout + p.stderr)
        os.remove(os.path.join(self.out, "eternalos-source-9.tar.xz.004")); self.assertEqual(self.verify().returncode, 0)
        os.remove(os.path.join(self.out, "SOURCES.sha256")); self.assertNotEqual(self.verify().returncode, 0)

    def test_deep_verify_catches_parts_that_are_not_one_xz_tar(self):
        open(self.archive, "wb").write(b"not an xz stream at all" * 50); self.size = os.path.getsize(self.archive)
        self.split(400); self.assertEqual(self.verify().returncode, 0)   # checksums alone pass
        self.assertNotEqual(self.verify("--deep").returncode, 0)

    def test_refuses_to_overwrite_existing_parts(self):
        self.split(self.size // 2 + 1); p = self.split(self.size // 2 + 1)
        self.assertNotEqual(p.returncode, 0); self.assertIn("exists", p.stdout + p.stderr)

    def test_bad_version_refused(self):
        p = subprocess.run([sys.executable, TOOL, "split", "--archive", self.archive, "--version", "../x", "--out", self.out], capture_output=True, text=True)
        self.assertNotEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
