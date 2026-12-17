"""Blobs named by absolute URLs, redirects (GitHub's releases/download 302s to a CDN), resume across a redirect, the host and scheme
rules, and the GitHub publish tool (commands and manifest, run through a fake `gh`). A redirecting test server stands in for GitHub."""
import json, os, re, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))
from otahelp import DEV, Env  # noqa: E402
from test_ota import Base  # noqa: E402
from ota import github, manifest as mf, release  # noqa: E402
from ota.engine import Engine  # noqa: E402
from ota.errors import OtaError  # noqa: E402
from ota.testkey import TEST_PUBLIC, TEST_SEED  # noqa: E402
from ota.transfer import MAX_REDIRECTS, HttpFetcher, RedirectPolicy  # noqa: E402
import urllib.request  # noqa: E402


class AbsoluteUrlTest(Base):
    def gh(self, hops=1, host_dir_ok=True, **kw):
        """Server up first (its port is in the manifest), blobs named by absolute URLs behind `hops` redirects."""
        self.env.serve(**{k: kw.pop(k) for k in ("drop_after",) if k in kw})
        self.env.publish("0.2.0", 20, url_prefix=f"{self.env.url}r{hops}/stable/", **kw)
        return self.env.boot()

    def test_manifest_names_absolute_urls_and_checks(self):
        e = self.gh()
        self.assertTrue(json.load(open(os.path.join(self.env.host, "stable/manifest.json")))["system"]["url"].startswith("http://127.0.0.1:"))
        self.assertTrue(e.check()["available"])

    def test_stage_follows_a_redirect_chain(self):
        e = self.gh(hops=3); e.check(); e.stage()
        sysb = open(os.path.join(self.env.imgs, "s20"), "rb").read()
        self.assertEqual(self.env.slot_bytes("system", "b", len(sysb)), sysb)
        hit = [p for p, r in self.env.srv.hits if "/blobs/" in p]
        self.assertTrue(any(p.startswith("/r3/") for p in hit) and any(p.startswith("/r0/") for p in hit), hit)

    def test_five_redirects_ok_six_refused(self):
        self.assertEqual(MAX_REDIRECTS, 5)
        e = self.gh(hops=5); e.check(); e.stage()
        self.env.close_srv()
        e = self.gh(hops=6)
        e.check()
        self.assertEqual(self.code(e.stage), "network")

    def test_resume_after_redirect_rerequests_the_original_url_with_range(self):
        e = self.gh(hops=2, drop_after=100_000); e.check()
        self.assertEqual(self.code(e.stage), "network")
        off = e.st["staged"]["system_off"]
        self.assertTrue(0 < off < 400_000)
        e.stage()
        again = [(p, r) for p, r in self.env.srv.hits if p.startswith("/r2/") and "/blobs/" in p and r]
        self.assertEqual(again, [(again[0][0], f"bytes={off}-")])  # the first hop is the original URL, Range rides through every hop
        self.assertTrue(any(p.startswith("/r0/") and r == f"bytes={off}-" for p, r in self.env.srv.hits))
        sysb = open(os.path.join(self.env.imgs, "s20"), "rb").read()
        self.assertEqual(self.env.slot_bytes("system", "b", len(sysb)), sysb)

    def test_hash_mismatch_after_redirect(self):
        e = self.gh(hops=1); e.check()
        blobs = os.path.join(self.env.host, "stable", "blobs")
        f = os.path.join(blobs, [n for n in os.listdir(blobs) if n.endswith(".img")][0])
        data = bytearray(open(f, "rb").read()); data[1000] ^= 0xFF; open(f, "wb").write(data)
        self.assertEqual(self.code(e.stage), "hash_mismatch")
        self.assertFalse(e.st["slots"]["b"]["valid"])

    def test_blob_on_another_host_refused_before_any_request(self):
        self.env.serve()
        self.env.publish("0.2.0", 20, url_prefix="http://127.0.0.1:1/stable/")  # same IP, other port = other host
        e = self.env.boot(); e.check()
        self.assertEqual(self.code(e.stage), "bad_host")
        self.assertEqual([p for p, r in self.env.srv.hits if "/blobs/" in p], [])

    def test_extra_hosts_in_config_are_allowed(self):
        self.env.serve()
        self.env.publish("0.2.0", 20, url_prefix="http://127.0.0.1:1/stable/")
        e = self.env.boot(cfg_kw={"hosts": ["127.0.0.1:1"]}); e.check()
        self.assertEqual(self.code(e.stage), "network")  # allowed through, then nothing listens there

    def test_plain_http_refused_unless_the_config_allows_it(self):
        self.env.serve(); self.env.publish("0.2.0", 20)
        e = Engine(self.env.cfg(allow_http=False), self.env.bc)
        self.assertEqual(self.code(e.check), "insecure_url")

    def test_missing_channel_url_is_a_config_error(self):
        self.env.serve(); self.env.publish("0.2.0", 20)
        e = self.env.boot(cfg_kw={"manifest_urls": {}})
        self.assertEqual(self.code(e.check), "bad_config")

    def test_each_channel_has_its_own_manifest_url(self):
        self.env.serve(); self.env.publish("0.2.0", 20, channel="beta")
        e = self.env.boot(); e.set_channel("beta")
        self.assertTrue(e.check()["available"])


class UpdateHostRedirectTest(Base):
    """updates.eternal.mu answers 302 to the GitHub release for the manifest AND for every blob, which the manifest names relatively: the local
    server's /r1/ route is that 302 (absolute Location, same host here), and the blobs must be fetched from the manifest's own host."""

    def setUp(self):
        super().setUp()
        self.env.serve(); self.env.publish("0.2.0", 20)
        self.murl = {c: f"{self.env.url}r1/{c}/manifest.json" for c in ("stable", "beta")}
        self.e = self.env.boot(cfg_kw={"manifest_urls": self.murl})

    def test_manifest_and_relative_blobs_are_fetched_through_the_redirect(self):
        self.assertTrue(json.load(open(os.path.join(self.env.host, "stable/manifest.json")))["system"]["url"].startswith("blobs/"))
        self.assertTrue(self.e.check()["available"])
        self.e.stage()
        sysb = open(os.path.join(self.env.imgs, "s20"), "rb").read()
        self.assertEqual(self.env.slot_bytes("system", "b", len(sysb)), sysb)
        hit = [p for p, r in self.env.srv.hits]
        self.assertIn("/r1/stable/manifest.json", hit)
        self.assertTrue(any(p.startswith("/r1/stable/blobs/") for p in hit), hit)   # resolved against the manifest URL, so through the redirect too
        self.assertTrue(any(p.startswith("/r0/stable/blobs/") for p in hit), hit)

    def test_no_request_goes_to_a_host_the_manifest_did_not_come_from(self):
        self.e.check(); self.e.stage()
        self.assertEqual({p.split("/")[1] for p, r in self.env.srv.hits}, {"r1", "r0"})


class RedirectPolicyTest(unittest.TestCase):
    def redirect(self, allow_http, url):
        req = urllib.request.Request("https://example.test/a", headers={"Range": "bytes=5-"})
        return RedirectPolicy(allow_http).redirect_request(req, None, 302, "Found", {}, url)

    def test_https_target_followed_and_range_kept(self):
        r = self.redirect(False, "https://cdn.example.test/b")
        self.assertEqual((r.full_url, r.get_header("Range")), ("https://cdn.example.test/b", "bytes=5-"))

    def test_http_target_refused(self):
        with self.assertRaises(OtaError) as c:
            self.redirect(False, "http://cdn.example.test/b")
        self.assertEqual(c.exception.code, "insecure_url")

    def test_other_schemes_refused_even_when_http_is_allowed(self):
        for u in ("ftp://x/y", "file:///etc/passwd", "javascript:1"):
            with self.assertRaises(OtaError):
                self.redirect(True, u)

    def test_fetcher_refuses_plain_http_up_front(self):
        with self.assertRaises(OtaError) as c:
            HttpFetcher().open("http://127.0.0.1:1/x", 0)
        self.assertEqual(c.exception.code, "insecure_url")


class ManifestUrlTest(unittest.TestCase):
    def piece(self, url):
        return mf._piece({"url": url, "size": 5, "sha256": "a" * 64}, "system")["url"]

    def test_accepted(self):
        for u in ("blobs/x.img", "https://github.com/eternal-mu/docs/releases/download/v0.0.1-test/x.img", "http://127.0.0.1:8080/r1/x"):
            self.assertEqual(self.piece(u), u)

    def test_refused(self):
        for u in ("ftp://h/x", "https:///x", "https://u:p@h/x", "https://h/../x", "//h/x", "file:///x", "https://h/x#f", "javascript:1",
                  "https://h/" + "a" * 3000):
            with self.assertRaises(OtaError, msg=u):
                self.piece(u)


class FakeGh:
    def __init__(self, existing=()):
        self.calls, self.existing = [], set(existing)

    def __call__(self, argv):
        self.calls.append(list(argv))
        if argv[:3] == ["gh", "release", "view"]:
            return 0 if argv[3] in self.existing else 1
        if argv[:3] == ["gh", "release", "create"]:
            self.existing.add(argv[3])
        return 0


class GithubPublishTest(unittest.TestCase):
    def setUp(self):
        self.env = Env(); self.addCleanup(self.env.close)
        self.env.publish("0.2.0", 20, channel="beta")
        self.out = self.env.host
        self.repo = "eternal-mu/docs"

    def run_pub(self, runner, **kw):
        return github.publish(self.out, "beta", self.repo, runner=runner, seed=TEST_SEED, **kw)

    def test_blobs_then_manifest_go_to_the_channel_release_in_order(self):
        gh = FakeGh(); r = self.run_pub(gh)
        self.assertEqual(r["tag"], "v0.0.20-test")
        verbs = [(c[2], c[3]) for c in gh.calls]
        # the manifest's blob urls are relative, so the blobs sit next to it: in the channel release, the manifest last (no extras: no versioned release)
        self.assertEqual(verbs, [("view", "ch-beta"), ("create", "ch-beta"), ("upload", "ch-beta"), ("upload", "ch-beta")])
        blobs, up = gh.calls[-2], gh.calls[-1]
        self.assertEqual(sorted(re.sub(r"^.*/", "", a) for a in blobs if a.endswith((".img", ".boot"))), sorted(r["assets"]))
        self.assertFalse([a for a in blobs if a.endswith("manifest.json")])
        self.assertIn("--clobber", blobs)
        self.assertIn("--clobber", up)
        self.assertEqual(sorted(os.path.basename(a) for a in up if a.endswith(("manifest.json", "manifest.json.sig"))), ["manifest.json", "manifest.json.sig"])
        for c in gh.calls:
            self.assertEqual(c[c.index("--repo") + 1], self.repo)

    def test_existing_channel_release_is_not_recreated(self):
        gh = FakeGh(existing={"ch-beta"}); self.run_pub(gh)
        self.assertEqual([(c[2], c[3]) for c in gh.calls], [("view", "ch-beta"), ("upload", "ch-beta"), ("upload", "ch-beta")])

    def test_extras_go_to_the_versioned_release_and_blobs_to_the_channel_release(self):
        extra = os.path.join(self.out, "card.img.xz"); open(extra, "wb").write(b"x" * 10)
        gh = FakeGh(); r = self.run_pub(gh, tag="v0.1.0-beta.1", channel_tag="ch-beta", extra_assets=[extra])
        self.assertEqual([(c[2], c[3]) for c in gh.calls], [("create", "v0.1.0-beta.1"), ("view", "ch-beta"), ("create", "ch-beta"), ("upload", "ch-beta"), ("upload", "ch-beta")])
        self.assertEqual([a for a in gh.calls[0][4:] if os.path.exists(a)], [extra])
        self.assertFalse([a for a in gh.calls[0] if a.endswith((".img", ".boot"))])
        self.assertEqual(r["url"], "https://github.com/eternal-mu/docs/releases/download/ch-beta/manifest.json")

    def test_manifest_has_relative_blob_urls_and_verifies_under_the_test_key(self):
        gh = FakeGh(); r = self.run_pub(gh)
        raw, sig = open(r["manifest"], "rb").read(), open(r["manifest"] + ".sig").read()
        m = mf.parse(raw, sig, [TEST_PUBLIC], "beta", DEV)
        for p in (m["system"], m["boot"]):
            self.assertEqual(p["url"], f"{p['sha256']}.{'img' if p is m['system'] else 'boot'}")

    def test_asset_names_and_tags_are_boring(self):
        gh = FakeGh(); self.run_pub(gh)
        names = [os.path.basename(a) for c in gh.calls for a in c if os.path.exists(a)]
        self.assertTrue(names)
        for n in names:
            self.assertRegex(n, r"^(manifest\.json(\.sig)?|[0-9a-f]{64}\.(img|boot))$")
        for c in gh.calls:
            for a in (a for a in c if not os.path.exists(a)):
                self.assertNotRegex(a.lower(), r"duo|" + "eter" + r"nal(?!-mu/docs)|3ds|nintendo|eternalos")
        self.assertTrue(all(re.match(r"^(v0\.0\.\d+-test|ch-(stable|beta))$", c[3]) for c in gh.calls))
        self.assertFalse([c for c in gh.calls if c[3].startswith("v0")], "no versioned release without extras")

    def test_release_notes_are_neutral(self):
        gh = FakeGh(); self.run_pub(gh)
        for c in gh.calls:
            if c[2] == "create":
                self.assertEqual(c[c.index("--notes") + 1], "Test build.")

    def test_one_release_mode_puts_blobs_extras_and_manifest_under_one_prerelease_tag(self):
        extra = os.path.join(self.out, "card.img.xz"); open(extra, "wb").write(b"x" * 10)
        gh = FakeGh(); tag = "eternalos-rgds-0.1.0-rc0"
        r = self.run_pub(gh, tag=tag, channel_tag=tag, prerelease=True, title="EternalOS RG DS 0.1.0 rc0", notes="rc0.", extra_assets=[extra])
        self.assertEqual([(c[2], c[3]) for c in gh.calls], [("create", tag), ("view", tag), ("upload", tag)])
        create = gh.calls[0]
        self.assertIn("--prerelease", create)
        self.assertEqual(create[create.index("--title") + 1], "EternalOS RG DS 0.1.0 rc0")
        self.assertEqual(create[create.index("--notes") + 1], "rc0.")
        self.assertIn(extra, create)
        raw, sig = open(r["manifest"], "rb").read(), open(r["manifest"] + ".sig").read()
        m = mf.parse(raw, sig, [TEST_PUBLIC], "beta", DEV)
        self.assertRegex(m["system"]["url"], r"^[0-9a-f]{64}\.img$")   # relative: resolves next to the manifest, in this one release
        self.assertEqual(r["url"], f"https://github.com/eternal-mu/docs/releases/download/{tag}/manifest.json")

    def test_applet_manifest_reaches_the_content_check(self):
        from unittest import mock
        seen = []
        with mock.patch.object(github.pub, "check_artifact", side_effect=lambda *a, **k: seen.append(k.get("manifest")) or []):
            self.run_pub(FakeGh(), applet_manifest="/x/eternalos-settings.manifest.json")
        self.assertEqual(set(seen), {"/x/eternalos-settings.manifest.json"}); self.assertEqual(len(seen), 2)  # system + boot piece

    def test_default_mode_is_not_a_prerelease(self):
        gh = FakeGh(); self.run_pub(gh)
        self.assertTrue(all("--prerelease" not in c for c in gh.calls))

    def test_an_extra_asset_over_the_size_limit_or_missing_is_refused_before_any_gh_call(self):
        gh = FakeGh(); big = os.path.join(self.out, "big.xz"); open(big, "wb").write(b"x" * 20)
        with self.assertRaises(OtaError):
            self.run_pub(gh, tag="t", channel_tag="t", extra_assets=[big], max_asset=10)
        with self.assertRaises(OtaError):
            self.run_pub(gh, tag="t", channel_tag="t", extra_assets=[os.path.join(self.out, "nope")])
        self.assertEqual(gh.calls, [])

    def test_dry_run_runs_nothing_and_prints_the_commands(self):
        gh = FakeGh(); lines = []
        r = self.run_pub(gh, dry_run=True, out=lines.append)
        self.assertEqual(gh.calls, [])
        self.assertTrue(any("gh release create ch-beta" in l for l in lines))
        self.assertTrue(any("--clobber" in l for l in lines))
        self.assertTrue(os.path.exists(r["manifest"]))  # the signed manifest is still written, for inspection

    def test_a_failing_gh_stops_before_the_manifest_goes_up(self):
        calls = []

        def gh(argv):
            calls.append(argv)
            return 1 if argv[2] in ("create", "upload") and not (argv[2] == "create" and argv[3] == "ch-beta") else 0
        with self.assertRaises(OtaError):
            self.run_pub(gh)
        self.assertEqual([(c[2], c[3]) for c in calls], [("view", "ch-beta"), ("upload", "ch-beta")])   # the blob upload failed: no manifest went up
        self.assertFalse([c for c in calls if any(a.endswith("manifest.json") for a in c)])

    def test_forbidden_content_refused_before_any_gh_call(self):
        self.env.publish("0.2.1", 21, channel="beta", boot=b"x" * 100 + TEST_SEED.hex().encode())
        gh = FakeGh()
        with self.assertRaises(OtaError):
            self.run_pub(gh)
        self.assertEqual(gh.calls, [])

    def test_repo_must_be_owner_slash_name(self):
        for bad in ("docs", "a/b/c", "a b/c", ""):
            with self.assertRaises(OtaError):
                github.publish(self.out, "beta", bad, runner=FakeGh(), seed=TEST_SEED)

    def test_a_blob_over_the_asset_limit_is_refused(self):
        with self.assertRaises(OtaError):
            self.run_pub(FakeGh(), max_asset=1000)


if __name__ == "__main__":
    unittest.main()
