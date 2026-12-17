"""SR-13: a replayed old signed manifest cannot freeze updates (signed `expires`) or roll a component back (monotonic per-component version)."""
import json, os, sys, time, unittest, base64
sys.path.insert(0, os.path.dirname(__file__))
from otahelp import DEV, Env  # noqa: E402
from ota import manifest as mf, release, ed25519  # noqa: E402
from ota.errors import OtaError  # noqa: E402
from ota.testkey import TEST_PUBLIC, TEST_SEED  # noqa: E402

NOW = 1_800_000_000  # 2027-01-15
iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def comp(version, tag="x"):
    return {"hbmenu": {"version": version, "url": f"c/{tag}", "size": 10, "sha256": "a" * 64}}


class ManifestExpiry(unittest.TestCase):
    def raw(self, **kw):
        m = {"format": 1, "channel": "stable", "version": "1", "build": 5, "boot": {DEV: {"url": "b/x", "size": 9, "sha256": "b" * 64, "rev": 1}},
             "system": {"url": "b/y", "size": 9, "sha256": "c" * 64}}
        m.update(kw)
        return json.dumps(m).encode()

    def parse(self, raw, now=NOW):
        return mf.parse(raw, base64.b64encode(ed25519.sign(TEST_SEED, raw)).decode(), [TEST_PUBLIC], "stable", DEV, now=now)

    def code(self, *a):
        with self.assertRaises(OtaError) as x:
            self.parse(*a)
        return x.exception.code

    def test_future_expiry_is_accepted_and_reported(self):
        self.assertEqual(self.parse(self.raw(expires=iso(NOW + 100)))["expires"], NOW + 100)

    def test_past_expiry_is_refused_as_expired(self):
        self.assertEqual(self.code(self.raw(expires=iso(NOW - 1))), "expired")
        self.assertEqual(self.code(self.raw(expires=iso(NOW))), "expired")

    def test_malformed_expiry_is_a_bad_manifest(self):
        for bad in ("tomorrow", 5, "", "2027-01-15", None, True):
            self.assertEqual(self.code(self.raw(expires=bad)), "bad_manifest", bad)

    def test_missing_expiry_is_legacy_and_parses(self):
        self.assertIsNone(self.parse(self.raw())["expires"])

    def test_expiry_is_covered_by_the_signature(self):
        r = self.raw(expires=iso(NOW - 5))
        sig = base64.b64encode(ed25519.sign(TEST_SEED, r)).decode()
        forged = r.replace(iso(NOW - 5).encode(), iso(NOW + 5).encode())
        with self.assertRaises(OtaError) as x:
            mf.parse(forged, sig, [TEST_PUBLIC], "stable", DEV, now=NOW)
        self.assertEqual(x.exception.code, "bad_signature")

    def test_build_release_sets_expires_in_the_future(self):
        env = Env(); self.addCleanup(env.close)
        _, _, m = env.publish("0.2.0", 20)
        self.assertGreater(mf._parse_time(m["expires"]), time.time() + 20 * 86400)
        _, _, m = env.publish("0.2.0", 20, expires=iso(NOW))
        self.assertEqual(m["expires"], iso(NOW))

    def test_the_error_text_is_clear(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
        import update_bridge as ub
        self.assertIn("out of date", ub.ERRORS["expired"][2])


class EngineFreshness(unittest.TestCase):
    def setUp(self):
        self.env = Env(); self.addCleanup(self.env.close)
        self.now = [time.time()]

    def engine(self):
        from ota.engine import Engine
        from ota.transfer import HttpFetcher
        self.env.serve()
        self.env.engine = Engine(self.env.cfg(), self.env.bc, HttpFetcher(allow_http=True), clock=lambda: self.now[0])
        return self.env.engine

    def err(self, e):
        with self.assertRaises(OtaError) as x:
            e.check()
        return x.exception.code

    def test_expired_manifest_is_refused_and_fresh_one_works_again(self):
        self.env.publish("0.2.0", 20, expires=iso(time.time() + 3600))
        e = self.engine()
        self.assertTrue(e.check()["available"])
        self.now[0] += 7200                                  # the same signed bytes, replayed later
        self.assertEqual(self.err(e), "expired")
        self.assertEqual(e.st["last_error"], "expired")
        self.env.publish("0.2.0", 20, expires=iso(time.time() + 99999))
        self.assertTrue(e.check()["available"])

    def test_manifest_without_expires_is_accepted_until_one_with_expires_was_seen(self):
        self.env.publish("0.2.0", 20, expires="")            # beta.1-format manifest: no expires key
        e = self.engine()
        self.assertTrue(e.check()["available"])
        self.env.publish("0.2.0", 20, expires=iso(time.time() + 3600))
        e.check()
        self.env.publish("0.2.0", 20, expires="")            # a replayed legacy manifest after that is a downgrade of the format
        self.assertEqual(self.err(e), "expired")

    def test_component_version_cannot_go_down(self):
        self.env.publish("0.2.0", 20, components=comp("v2.4.5"))
        e = self.engine(); e.check()
        self.assertEqual(e.component("hbmenu")["version"], "v2.4.5")
        self.env.publish("0.2.0", 20, components=comp("v2.4.4"))      # an older, validly signed manifest replayed
        info = e.check()
        self.assertIsNone(e.component("hbmenu"))
        self.assertEqual(info["components_refused"], ["hbmenu"])
        self.env.publish("0.2.0", 20, components=comp("v2.4.5"))      # same version is fine
        e.check(); self.assertEqual(e.component("hbmenu")["version"], "v2.4.5")
        self.env.publish("0.2.0", 20, components=comp("v2.10.0"))     # numeric, not lexical, ordering
        e.check(); self.assertEqual(e.component("hbmenu")["version"], "v2.10.0")

    def test_component_floor_survives_a_reboot(self):
        self.env.publish("0.2.0", 20, components=comp("v2.4.5"))
        self.engine().check()
        self.env.publish("0.2.0", 20, components=comp("v2.4.4"))
        e = self.engine(); e.check()
        self.assertIsNone(e.component("hbmenu"))


if __name__ == "__main__":
    unittest.main()
