"""CI release pipeline pieces (docs/ci.md): tag -> plan, the approval-gated signing step and its key/kind guards, and the prepare -> sign ->
publish chain through a fake `gh`. No network, no real key: the keys here are the public TEST seed and a throwaway one."""
import json, os, re, shutil, subprocess, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__)))
from ota import ci, ed25519, github, manifest as mf  # noqa: E402
from ota.ci import CiError  # noqa: E402
from ota.testkey import OTHER_SEED, TEST_PUBLIC, TEST_SEED  # noqa: E402

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOL = os.path.join(REPO, "tools", "ci-release")


class ReleaseFileTest(unittest.TestCase):
    """B1 (readiness audit 12-17): the card's own ota-release.json must say the version and build the release is published as, or a fresh beta.1 card
    offers beta.1 to itself. One mapping (version -> build) shared with plan(): the same numbers the manifest gets."""

    def test_build_for_a_tag_is_the_plans_build(self):
        for tag in ("v0.1.0-beta.1", "v0.1.0-beta.2", "v0.1.0", "v0.2.3", "v0.0.0-fulltest.9", "v0.0.0-citest.4"):
            self.assertEqual(ci.release_build(tag[1:]), ci.plan(tag, True)["build"], tag)
        self.assertEqual(ci.release_build("0.1.0-beta.1"), 100001)
        self.assertEqual(ci.release_build("0.1.0"), 100999)

    def test_local_rc_build_is_base_plus_rc_number_like_rc_build_publish(self):
        self.assertEqual(ci.release_build("0.1.0-rc4"), 104)
        self.assertEqual(ci.release_build("0.1.0-rc0", rc_base=200), 200)
        self.assertEqual(ci.release_build("0.1.0-rc3", rc_base=200), 203)

    def test_a_version_that_is_no_release_is_refused_never_guessed(self):
        for v in ("0.1.0-beta1", "", "latest", "0.1.0-rgds-beta", "1.2", "v0.1.0"):
            with self.assertRaises(CiError, msg=v):
                ci.release_build(v)

    def test_release_file_is_version_and_build(self):
        self.assertEqual(ci.release_file("0.1.0-beta.1"), {"version": "0.1.0-beta.1", "build": 100001})
        self.assertEqual(ci.release_file("0.1.0-rc4"), {"version": "0.1.0-rc4", "build": 104})

    def test_cli_writes_it(self):
        with tempfile.TemporaryDirectory() as t:
            out = os.path.join(t, "ota-release.json")
            p = subprocess.run([sys.executable, TOOL, "release-file", "--version", "0.1.0-beta.1", "--out", out], capture_output=True, text=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.load(open(out)), {"version": "0.1.0-beta.1", "build": 100001})
            bad = subprocess.run([sys.executable, TOOL, "release-file", "--version", "0.1.0-beta1", "--out", out + "2"], capture_output=True, text=True)
            self.assertNotEqual(bad.returncode, 0); self.assertFalse(os.path.exists(out + "2"))


class ApprovalSummaryTest(unittest.TestCase):
    """SR-14: the plan job's step summary names the commits the reviewer is about to sign for, and warns when they are not on main."""
    TAG_SHA, SRC_SHA = "a" * 40, "b" * 40

    def run_summary(self, tag_on_main, source_on_main):
        p = subprocess.run([sys.executable, TOOL, "summary", "--tag", "v0.1.0-beta.1", "--tag-sha", self.TAG_SHA, "--source-sha", self.SRC_SHA,
                            "--tag-on-main", tag_on_main, "--source-on-main", source_on_main], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.splitlines()

    def test_shows_full_shas_and_on_main_for_each(self):
        out = self.run_summary("yes", "yes")
        self.assertIn(f"tag commit: `{self.TAG_SHA}` (on main: yes)", out)
        self.assertIn(f"source commit (SOURCE_REF): `{self.SRC_SHA}` (on main: yes)", out)
        self.assertFalse([l for l in out if "NOT on main" in l])

    def test_not_on_main_warns_at_the_top(self):
        for t, s in (("no", "yes"), ("yes", "no"), ("no", "no"), ("unknown", "yes")):
            out = self.run_summary(t, s)
            self.assertEqual(out[0], "**NOT on main: do not approve**", (t, s))
            self.assertIn("(on main: " + t + ")", " ".join(out))

    def test_staging_layout_each_commit_checked_in_its_own_repo(self):
        def mk(d, name):
            r = os.path.join(d, name)
            os.makedirs(r)
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
            run = lambda *a: subprocess.run(["git", "-C", r, *a], check=True, capture_output=True, text=True, env=env).stdout.strip()  # noqa: E731
            run("init", "-q"); run("commit", "-q", "--allow-empty", "-m", name)
            sha = run("rev-parse", "HEAD"); run("update-ref", "refs/remotes/origin/main", sha)
            return r, sha, run
        def on_main(r, sha):
            return subprocess.run([sys.executable, TOOL, "on-main", "--repo-dir", r, "--sha", sha], capture_output=True, text=True).stdout.strip()
        with tempfile.TemporaryDirectory() as d:
            docs, tag_sha, _ = mk(d, "docs")      # the workflow repo: the tag points here
            src, src_sha, run = mk(d, "source")   # the source checkout: another repo entirely
            self.assertEqual((on_main(docs, tag_sha), on_main(src, src_sha)), ("yes", "yes"))
            self.assertEqual(on_main(src, tag_sha), "unknown")   # the old logic: the tag commit is not in the source repo
            out = subprocess.run([sys.executable, TOOL, "summary", "--tag", "v0.1.0-beta.1", "--tag-sha", tag_sha, "--source-sha", src_sha,
                                  "--tag-on-main", on_main(docs, tag_sha), "--source-on-main", on_main(src, src_sha)], capture_output=True, text=True).stdout
            self.assertNotIn("NOT on main", out)
            self.assertIn(f"tag commit: `{tag_sha}` (on main: yes)", out)
            self.assertIn(f"source commit (SOURCE_REF): `{src_sha}` (on main: yes)", out)
            run("commit", "-q", "--allow-empty", "-m", "off main")   # a source commit past main
            self.assertEqual(on_main(src, run("rev-parse", "HEAD")), "no")

    def test_workflow_plan_job_writes_the_summary(self):
        wf = open(os.path.join(REPO, "ci", "github", "release.yml")).read()
        plan_job = wf.split("\n  parts:")[0]
        self.assertIn("tools/ci-release summary", plan_job)
        self.assertIn("GITHUB_STEP_SUMMARY", plan_job)
        self.assertIn("fetch-depth: 0", plan_job)
        self.assertIn("repository: ${{ github.repository }}", plan_job)   # the tag commit is checked in the workflow repo's own checkout


class PlanTest(unittest.TestCase):
    def test_beta_and_stable(self):
        b = ci.plan("v0.1.0-beta.2")
        self.assertEqual((b["kind"], b["channel"], b["channel_tag"], b["prerelease"], b["environment"], b["strict"], b["mode"]),
                         ("beta", "beta", "ch-beta", "true", "release", "1", "full"))
        s = ci.plan("v1.2.3")
        self.assertEqual((s["kind"], s["channel"], s["prerelease"], s["version"], s["environment"]), ("stable", "stable", "false", "1.2.3", "release"))

    def test_release_title_names_the_product(self):
        self.assertEqual(ci.plan("v0.1.0-beta.1")["title"], "EternalOS 0.1.0-beta.1")
        self.assertEqual(ci.plan("v1.2.3")["title"], "EternalOS 1.2.3")

    def test_anything_else_is_ignored(self):
        for t in ("v1", "v1.2", "v1.2.3.4", "1.2.3", "v1.2.3-rc.1", "v1.2.3-beta", "v1.2.3-beta.x", "vx.y.z", "release-1", "v1.2.3-beta.1+x", "v0.1.0-citest.1", ""):
            self.assertEqual(ci.plan(t), {"kind": "ignore"}, t)

    def test_citest_only_when_allowed_and_only_the_test_environment(self):
        self.assertEqual(ci.plan("v0.0.0-citest.1"), {"kind": "ignore"})
        c = ci.plan("v0.0.0-citest.3", allow_citest=True)
        self.assertEqual((c["environment"], c["strict"], c["mode"], c["channel_tag"]), ("release-test", "0", "fixture", "ch-citest"))
        self.assertNotIn(ci.plan("v0.0.0-citest.3", True)["channel_tag"], ("ch-stable", "ch-beta"))
        for kind in ("v0.1.0-beta.1", "v0.1.0"):   # the non-strict switch exists for the test environment only
            self.assertEqual(ci.plan(kind, allow_citest=True)["strict"], "1")

    def test_fulltest_is_a_real_build_in_the_test_environment_with_the_strict_bundle(self):
        self.assertEqual(ci.plan("v0.0.0-fulltest.1"), {"kind": "ignore"})
        f = ci.plan("v0.0.0-fulltest.7", allow_citest=True)
        self.assertEqual((f["kind"], f["environment"], f["strict"], f["mode"], f["channel_tag"], f["version"], f["build"], f["prerelease"]),
                         ("citest", "release-test", "1", "full", "ch-citest", "0.0.0-fulltest.7", 7, "true"))   # signs with the TEST key only (kind citest)

    def test_gate_test_runs_in_the_release_environment_but_can_never_sign(self):
        self.assertEqual(ci.plan("v0.0.0-gatetest.1"), {"kind": "ignore"})
        g = ci.plan("v0.0.0-gatetest.1", allow_citest=True)
        self.assertEqual((g["environment"], g["mode"]), ("release", "fixture"))
        root = tempfile.mkdtemp(); self.addCleanup(lambda: shutil.rmtree(root))
        os.makedirs(os.path.join(root, os.path.dirname(ci.REPO_TRUST)))
        with open(os.path.join(root, ci.REPO_TRUST), "w") as f:
            f.write(ed25519.public_key(OTHER_SEED).hex() + "\n")
        for seed in (TEST_SEED, OTHER_SEED):   # not with the test key, and not with a key the image trusts
            with self.assertRaises(CiError) as c:
                ci.sign("/nonexistent/manifest.json", seed, "gatetest", root)
            self.assertEqual(c.exception.code, "gate_test")

    def test_build_numbers_order_like_versions(self):
        order = ["v0.1.0-beta.1", "v0.1.0-beta.9", "v0.1.0", "v0.1.1-beta.1", "v0.1.1", "v0.2.0-beta.1", "v1.0.0-beta.1", "v1.0.0"]
        b = [ci.plan(t)["build"] for t in order]
        self.assertEqual(b, sorted(set(b)))
        self.assertGreater(b[0], 105)   # above the rc builds (100 + n) the beta channel serves

    def test_out_of_range_refused(self):
        for t in ("v0.100.0", "v0.1.100", "v0.1.0-beta.999", "v0.1.0-beta.0"):
            with self.assertRaises(CiError, msg=t):
                ci.plan(t)


class Chain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.tmp))
        self.stage, self.out = f"{self.tmp}/stage", f"{self.tmp}/out"
        self.run_tool("fixture", "--out", self.stage, "--version", "0.0.0-citest.1")
        self.root = f"{self.tmp}/src"   # a stand-in repo checkout with its trust file
        os.makedirs(os.path.join(self.root, os.path.dirname(ci.REPO_TRUST)))
        self.real = ed25519.public_key(OTHER_SEED)
        with open(os.path.join(self.root, ci.REPO_TRUST), "w") as f:
            f.write(self.real.hex() + "\n")
        self.card = f"{self.stage}/rgds-card-0.0.0-citest.1.img.xz"

    def run_tool(self, *a, key=None, ok=True):
        env = {k: v for k, v in os.environ.items() if k != "OTA_SIGNING_KEY"}
        if key:
            env["OTA_SIGNING_KEY"] = key
        p = subprocess.run([sys.executable, TOOL, *a], capture_output=True, text=True, env=env)
        if ok:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p

    def prepare(self, tag="v0.0.0-citest.1", channel_tag="ch-citest", version="0.0.0-citest.1", build=1):
        self.run_tool("prepare", "--stage", self.stage, "--out", self.out, "--repo", "o/r", "--tag", tag, "--version", version, "--build", str(build),
                      "--channel", "beta", "--channel-tag", channel_tag, "--extra", self.card)
        return os.path.join(self.out, "beta", "github", "manifest.json")

    def test_prepare_writes_an_unsigned_manifest_with_relative_urls(self):
        m = self.prepare()
        self.assertFalse(os.path.exists(m + ".sig"))
        d = json.load(open(m))
        self.assertRegex(d["system"]["url"], r"^[0-9a-f]{64}\.img$")   # next to the manifest, whatever address the manifest is fetched from
        self.assertEqual((d["channel"], d["version"], d["build"]), ("beta", "0.0.0-citest.1", 1))

    def sign_args(self, m, kind="citest", **kw):
        a = dict(version="0.0.0-citest.1", build="1", channel="beta"); a.update(kw)
        return ["sign", "--manifest", m, "--kind", kind, "--version", a["version"], "--build", a["build"], "--channel", a["channel"]]

    def test_test_run_signs_with_the_test_key_and_verifies(self):
        m = self.prepare()
        p = self.run_tool(*self.sign_args(m), key=TEST_SEED.hex())
        self.assertIn(TEST_PUBLIC.hex(), p.stdout); self.assertNotIn(TEST_SEED.hex(), p.stdout + p.stderr)
        mf.parse(open(m, "rb").read(), open(m + ".sig").read(), [TEST_PUBLIC], "beta", "rgds")

    def test_a_test_run_refuses_the_real_key_and_a_real_run_refuses_the_test_key(self):
        m = self.prepare()
        p = self.run_tool(*self.sign_args(m), key=OTHER_SEED.hex(), ok=False)
        self.assertNotEqual(p.returncode, 0); self.assertIn("wrong_key", p.stderr); self.assertFalse(os.path.exists(m + ".sig"))
        # the real kind needs a key in the repo's trust file: the test key is not
        with self.assertRaises(CiError) as c:
            ci.sign(m, TEST_SEED, "beta", self.root)
        self.assertEqual(c.exception.code, "wrong_key")
        self.assertEqual(ci.sign(m, OTHER_SEED, "beta", self.root), self.real.hex())   # a trusted key signs a real run
        mf.verify_signature(open(m, "rb").read(), open(m + ".sig").read(), [self.real])

    def test_sign_refuses_a_manifest_that_does_not_match_the_plan(self):
        m = self.prepare()
        for kw in ({"version": "0.0.0-citest.2"}, {"build": "2"}, {"channel": "stable"}):
            p = self.run_tool(*self.sign_args(m, **kw), key=TEST_SEED.hex(), ok=False)
            self.assertNotEqual(p.returncode, 0, kw); self.assertFalse(os.path.exists(m + ".sig"), kw)

    def test_sign_refuses_a_manifest_that_names_a_blob_by_address_or_path(self):
        m = self.prepare()
        good = json.load(open(m))
        for url in ("https://github.com/o/r/releases/download/v0.0.0-citest.1/" + good["system"]["url"], "blobs/" + good["system"]["url"],
                    "../" + good["system"]["url"], "x" * 64 + ".img"):
            d = json.loads(json.dumps(good)); d["system"]["url"] = url
            with self.assertRaises(CiError, msg=url) as c:
                ci.check_manifest(json.dumps(d).encode(), {"channel": "beta", "version": "0.0.0-citest.1", "build": 1})
            self.assertEqual(c.exception.code, "manifest_mismatch")

    def test_sign_needs_the_key_in_the_environment_only(self):
        m = self.prepare()
        p = self.run_tool(*self.sign_args(m), ok=False)
        self.assertNotEqual(p.returncode, 0); self.assertIn("OTA_SIGNING_KEY", p.stderr)

    def test_publish_uploads_in_order_and_only_the_exact_signed_manifest(self):
        m = self.prepare()
        self.run_tool(*self.sign_args(m), key=TEST_SEED.hex())
        signed = f"{self.tmp}/signed"; os.makedirs(signed)   # the sign job's output, a different directory from the publish job's
        shutil.copy(m, signed); shutil.copy(m + ".sig", signed)
        calls = []
        plan = github.prepare(self.out, "beta", "o/r", tag="v0.0.0-citest.1", channel_tag="ch-citest", extra_assets=[self.card])
        shutil.copy(f"{signed}/manifest.json.sig", plan["manifest"] + ".sig")
        github.upload(plan, "o/r", runner=lambda argv: calls.append(argv) and 0, prerelease=True)
        self.assertEqual([(c[2], c[3]) for c in calls], [("create", "v0.0.0-citest.1"), ("view", "ch-citest"), ("upload", "ch-citest"), ("upload", "ch-citest")])
        self.assertIn("--prerelease", calls[0]); self.assertEqual(calls[3][4:6], [plan["manifest"], plan["manifest"] + ".sig"])
        self.assertEqual(sorted(calls[2][4:-3]), sorted(plan["files"].values()))   # the blobs sit next to the manifest, the manifest goes last
        # through the CLI: a manifest that differs from the one this job prepared is refused, before any gh call
        with open(f"{signed}/manifest.json", "a") as f:
            f.write(" ")
        p = self.run_tool("publish", "--out", self.out, "--channel", "beta", "--repo", "o/r", "--tag", "v0.0.0-citest.1", "--channel-tag", "ch-citest",
                          "--signed", f"{signed}/manifest.json", "--extra", self.card, "--dry-run", ok=False)
        self.assertNotEqual(p.returncode, 0); self.assertIn("not the manifest this job prepared", p.stderr)
        shutil.copy(m, signed)
        p = self.run_tool("publish", "--out", self.out, "--channel", "beta", "--repo", "o/r", "--tag", "v0.0.0-citest.1", "--channel-tag", "ch-citest",
                          "--signed", f"{signed}/manifest.json", "--extra", self.card, "--dry-run")
        self.assertIn("dry run: nothing uploaded", p.stdout)

    def test_every_source_part_and_the_checksum_file_is_uploaded(self):
        self.prepare()
        src = f"{self.tmp}/srcparts"; os.makedirs(src)
        names = ["eternalos-source-1.tar.xz.001", "eternalos-source-1.tar.xz.002", "eternalos-source-1.tar.xz.003", "SOURCES.sha256", "eternalos-source-1.README.txt"]
        for n in names:
            open(f"{src}/{n}", "wb").write(n.encode())
        plan = github.prepare(self.out, "beta", "o/r", tag="v0.0.0-citest.1", channel_tag="ch-citest", extra_assets=[self.card, *[f"{src}/{n}" for n in names]])
        calls = []
        r = github.upload(plan, "o/r", runner=lambda argv: calls.append(argv) and 0)
        self.assertTrue(set(names) <= set(r["assets"]))
        self.assertTrue(all(any(a.endswith("/" + n) for a in calls[0]) for n in names), calls[0])

    def test_verify_downloads_the_release_back_and_checks_it(self):
        """The whole chain with a fake gh that stores uploads in a directory per release: prepare, sign, publish, then `verify` (a failure there once passed CI)."""
        m = self.prepare()
        self.run_tool(*self.sign_args(m), key=TEST_SEED.hex())
        sig = f"{self.tmp}/manifest.json.sig"; shutil.copy(m + ".sig", sig)   # the sign job's output (prepare below clears the one next to the manifest)
        remote = f"{self.tmp}/remote"; os.makedirs(f"{remote}/v0.0.0-citest.1"); os.makedirs(f"{remote}/ch-citest")
        src = f"{self.tmp}/srcsum"; os.makedirs(src)
        subprocess.run(f"cp {self.card} {self.card}.sha256 {src}/ && echo x > {src}/b.tar.xz && (cd {src} && sha256sum b.tar.xz > b.tar.xz.sha256)", shell=True, check=True)
        plan = github.prepare(self.out, "beta", "o/r", tag="v0.0.0-citest.1", channel_tag="ch-citest", extra_assets=[f"{src}/{n}" for n in os.listdir(src)])
        for f in plan["extras"].values():
            shutil.copy(f, f"{remote}/v0.0.0-citest.1/")
        for f in plan["files"].values():
            shutil.copy(f, f"{remote}/ch-citest/")
        shutil.copy(plan["manifest"], f"{remote}/ch-citest/"); shutil.copy(sig, f"{remote}/ch-citest/")
        os.makedirs(f"{self.tmp}/bin")
        with open(f"{self.tmp}/bin/gh", "w") as f:
            f.write(f'#!/bin/bash\n# fake gh: release download TAG -R repo -D DIR\nt=$3; while [ $# -gt 0 ]; do [ "$1" = -D ] && d=$2; shift; done; cp {remote}/$t/* "$d"/\n')
        os.chmod(f"{self.tmp}/bin/gh", 0o755)
        env = dict(os.environ, PATH=f"{self.tmp}/bin:" + os.environ["PATH"]); env.pop("OTA_SIGNING_KEY", None)
        args = [sys.executable, TOOL, "verify", "--repo", "o/r", "--tag", "v0.0.0-citest.1", "--channel-tag", "ch-citest", "--channel", "beta",
                "--kind", "citest", "--version", "0.0.0-citest.1", "--build", "1"]
        p = subprocess.run(args, capture_output=True, text=True, env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("manifest verified with the TEST key", p.stdout)
        blob = next(iter(plan["files"]))
        with open(f"{remote}/ch-citest/{blob}", "ab") as f:
            f.write(b"x")   # a blob changed after publishing: verify must fail loudly
        p = subprocess.run(args, capture_output=True, text=True, env=env)
        self.assertNotEqual(p.returncode, 0)


if __name__ == "__main__":
    unittest.main()
