"""Verified Homebrew Launcher updates (sysbridge/hbmenu.py, `hbmenu.status` / `hbmenu.update`, the manifest's `components.hbmenu`).
The swap and rollback path is destructive (it replaces the launcher the 3DS apps home boots), so its failure cases come first:
bad hash, wrong size, not a 3DSX, interrupted download, home running, missing previous, crash mid-swap."""
import hashlib, json, os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
import hbmenu as hb  # noqa: E402
from ota.errors import OtaError  # noqa: E402

MAGIC = b"3DSX"


def launcher(tag, n=2000):
    out, i = bytearray(MAGIC), 0
    while len(out) < n:
        out += hashlib.sha256(f"{tag}{i}".encode()).digest(); i += 1
    return bytes(out[:n])


def sha(b): return hashlib.sha256(b).hexdigest()


def entry(version, data, **kw):
    return dict({"version": version, "url": "https://example.test/hbmenu/%s/boot.3dsx" % version, "size": len(data), "sha256": sha(data)}, **kw)


class FakeSource:
    """What the OTA engine offers: the signed manifest's hbmenu entry and the bytes behind its URL."""
    def __init__(self, ent=None, data=b""):
        self.ent, self.data, self.fetched, self.refreshed, self.fail = ent, data, 0, 0, None

    def refresh(self):
        self.refreshed += 1
        if self.fail == "refresh": raise OtaError("network", "down")

    def component(self, name): return self.ent if name == "hbmenu" else None

    def fetch(self, ent, limit):
        self.fetched += 1
        if self.fail == "fetch": raise OtaError("network", "reset by peer")
        if self.fail == "short": return self.data[: len(self.data) // 2]
        return self.data


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="hbm-"); self.root, self.factory = self.t + "/card/hbmenu", self.t + "/image/hbmenu"
        os.makedirs(self.factory); self.v1 = launcher("v1")
        open(self.factory + "/boot.3dsx", "wb").write(self.v1); open(self.factory + "/VERSION", "w").write("v2.4.4\n")
        self.v2, self.v3 = launcher("v2", 2600), launcher("v3", 3100)
        self.src = FakeSource(entry("v2.4.5", self.v2), self.v2); self.running = False
        self.h = hb.Hbmenu(self.root, self.factory, self.src, running=lambda: self.running)

    def cur(self): return open(self.root + "/boot.3dsx", "rb").read() if os.path.exists(self.root + "/boot.3dsx") else None
    def prev(self): return open(self.root + "/previous/boot.3dsx", "rb").read() if os.path.exists(self.root + "/previous/boot.3dsx") else None
    def leftovers(self): return [n for n in (os.listdir(self.root) if os.path.isdir(self.root) else []) if n.startswith(".")]
    def err(self, fn, *a):
        with self.assertRaises(hb.HbmenuError) as e: fn(*a)
        return e.exception.code


class Status(Base):
    def test_image_copy_only(self):
        s = self.h.status()
        self.assertEqual((s["installed"], s["source"], s["available"], s["update"], s["previous"], s["running"]), ("v2.4.4", "image", "v2.4.5", True, None, False))

    def test_up_to_date_and_no_manifest_entry(self):
        self.src.ent = entry("v2.4.4", self.v1); self.assertEqual((self.h.status()["update"], self.h.status()["available"]), (False, "v2.4.4"))
        self.src.ent = None; s = self.h.status(); self.assertEqual((s["update"], s["available"]), (False, None))

    def test_older_manifest_version_is_not_an_update(self):
        self.src.ent = entry("v2.3.0", self.v2); self.assertFalse(self.h.status()["update"])

    def test_nothing_installed_at_all_does_not_crash(self):
        os.remove(self.factory + "/boot.3dsx"); s = self.h.status(); self.assertEqual((s["installed"], s["source"]), (None, "none"))

    def test_garbage_manifest_entries_are_no_update(self):
        for bad in ({}, {"version": 3}, {"version": "v9", "url": "x", "size": -1, "sha256": "zz"}, {"version": "latest", "url": "https://a/b", "size": 5, "sha256": "0" * 64},
                    {"version": "v9.0.0", "url": "https://a/b", "size": 5, "sha256": "0" * 64, "x": 1}[:0] if False else "str", [1, 2]):
            self.src.ent = bad; s = self.h.status(); self.assertFalse(s["update"], bad); self.assertIsNone(s["available"], bad)

    def test_status_is_offline_and_refresh_is_asked_for(self):
        self.h.status(); self.assertEqual(self.src.refreshed, 0)
        self.h.status(refresh=True); self.assertEqual(self.src.refreshed, 1)
        self.src.fail = "refresh"; self.assertEqual(self.err(self.h.status, True), "network")

    def test_running_flag(self):
        self.running = True; self.assertTrue(self.h.status()["running"])


class Update(Base):
    def test_happy_path_card_copy_shadows_the_image_copy_and_the_image_one_stays(self):
        r = self.h.update()
        self.assertEqual(r["installed"], "v2.4.5"); self.assertEqual(self.cur(), self.v2)
        self.assertEqual(open(self.factory + "/boot.3dsx", "rb").read(), self.v1)
        s = self.h.status(); self.assertEqual((s["installed"], s["source"], s["update"], s["previous"]), ("v2.4.5", "card", False, None))
        self.assertEqual(self.leftovers(), []); self.assertEqual(self.src.refreshed, 1)

    def test_second_update_keeps_the_first_as_previous(self):
        self.h.update(); self.src.ent, self.src.data = entry("v2.5.0", self.v3), self.v3
        self.h.update(); self.assertEqual((self.cur(), self.prev()), (self.v3, self.v2))
        s = self.h.status(); self.assertEqual((s["installed"], s["previous"]), ("v2.5.0", "v2.4.5"))

    def test_bad_hash_changes_nothing(self):
        self.h.update(); before = (self.cur(), self.prev())
        self.src.ent, self.src.data = entry("v2.5.0", self.v3), self.v3[:-1] + b"X"
        self.src.ent["size"] = len(self.src.data)
        self.assertEqual(self.err(self.h.update), "bad_hash"); self.assertEqual((self.cur(), self.prev()), before); self.assertEqual(self.leftovers(), [])

    def test_bad_hash_on_a_first_update_leaves_no_card_copy(self):
        self.src.data = self.v2[:-1] + b"X"; self.assertEqual(self.err(self.h.update), "bad_hash")
        self.assertIsNone(self.cur()); self.assertEqual(self.h.status()["installed"], "v2.4.4"); self.assertEqual(self.leftovers(), [])

    def test_wrong_size_or_oversize(self):
        self.src.ent["size"] = len(self.v2) + 1; self.assertEqual(self.err(self.h.update), "bad_size"); self.assertIsNone(self.cur())
        self.src.ent["size"] = hb.MAX_BYTES + 1; self.assertEqual(self.err(self.h.update), "bad_size"); self.assertEqual(self.src.fetched, 1)   # refused before a second download

    def test_not_a_3dsx_even_with_a_matching_hash(self):
        junk = b"MZ" + b"\0" * 3000; self.src.ent, self.src.data = entry("v2.5.0", junk), junk
        self.assertEqual(self.err(self.h.update), "bad_file"); self.assertIsNone(self.cur())

    def test_interrupted_download(self):
        self.src.fail = "fetch"; self.assertEqual(self.err(self.h.update), "network"); self.assertIsNone(self.cur()); self.assertEqual(self.leftovers(), [])
        self.src.fail = "short"; self.assertIn(self.err(self.h.update), ("bad_size", "bad_hash")); self.assertIsNone(self.cur()); self.assertEqual(self.leftovers(), [])

    def test_refresh_failure_is_reported_and_nothing_is_fetched(self):
        self.src.fail = "refresh"; self.assertEqual(self.err(self.h.update), "network"); self.assertEqual(self.src.fetched, 0)

    def test_refuses_while_the_3ds_apps_home_runs_before_any_download(self):
        self.running = True; self.assertEqual(self.err(self.h.update), "home_running")
        self.assertEqual((self.src.fetched, self.src.refreshed, self.cur()), (0, 0, None)); self.assertFalse(os.path.exists(self.root))

    def test_no_update_when_current_or_older_or_missing(self):
        self.src.ent = entry("v2.4.4", self.v1); self.assertEqual(self.err(self.h.update), "no_update")
        self.src.ent = entry("v2.4.3", self.v1); self.assertEqual(self.err(self.h.update), "no_update")
        self.src.ent = None; self.assertEqual(self.err(self.h.update), "no_update"); self.assertEqual(self.src.fetched, 0)

    def test_a_downgrade_is_refused_after_an_update_too(self):
        self.h.update(); self.src.ent, self.src.data = entry("v2.4.4", self.v1), self.v1
        self.assertEqual(self.err(self.h.update), "no_update"); self.assertEqual(self.cur(), self.v2)

    def test_stale_temp_files_are_cleaned_and_never_used(self):
        os.makedirs(self.root); open(self.root + "/.new.3dsx", "wb").write(b"half"); open(self.root + "/.versions.json.tmp", "w").write("{")
        self.h.update(); self.assertEqual(self.cur(), self.v2); self.assertEqual(self.leftovers(), [])

    def test_crash_before_the_final_replace_keeps_the_old_launcher(self):
        self.h.update(); old = self.cur(); self.src.ent, self.src.data = entry("v2.5.0", self.v3), self.v3
        real = os.replace
        def boom(a, b):
            if os.path.basename(b) == "boot.3dsx" and os.path.dirname(b) == self.root: raise OSError("power cut")
            return real(a, b)
        hb.os.replace = boom
        try: self.assertEqual(self.err(self.h.update), "write_failed")
        finally: hb.os.replace = real
        self.assertEqual(self.cur(), old); self.assertEqual(self.h.status()["installed"], "v2.4.5"); self.assertEqual(self.leftovers(), [])

    def test_unsafe_targets_are_refused(self):
        os.makedirs(self.t + "/elsewhere"); os.makedirs(os.path.dirname(self.root)); os.symlink(self.t + "/elsewhere", self.root)
        self.assertEqual(self.err(self.h.update), "unsafe"); self.assertEqual(os.listdir(self.t + "/elsewhere"), [])

    def test_symlinked_current_file_is_not_followed(self):
        os.makedirs(self.root); open(self.t + "/victim", "wb").write(b"keep"); os.symlink(self.t + "/victim", self.root + "/boot.3dsx")
        self.assertEqual(self.err(self.h.update), "unsafe"); self.assertEqual(open(self.t + "/victim", "rb").read(), b"keep")

    def test_two_updates_at_once_second_is_busy(self):
        # The first update waits inside fetch() until released; the thread's own outcome is recorded and joined with no short timeout: a 10 s join
        # that gave up under load left boot.3dsx unwritten (cur() None) while the update thread was still running.
        gate, inside, out = threading.Event(), threading.Event(), {}
        class Slow(FakeSource):
            def fetch(s, ent, limit):
                inside.set(); gate.wait(120); return super().fetch(ent, limit)
        def first():
            try: out["r"] = self.h.update()
            except Exception as e: out["e"] = e
        self.h.source = Slow(self.src.ent, self.v2); th = threading.Thread(target=first); th.start()
        try:
            self.assertTrue(inside.wait(120)); self.assertEqual(self.err(self.h.update), "busy")
        finally:
            gate.set(); th.join(120)
        self.assertFalse(th.is_alive()); self.assertNotIn("e", out); self.assertEqual(self.cur(), self.v2)


class Rollback(Base):
    def test_restores_the_previous_launcher(self):
        self.h.update(); self.src.ent, self.src.data = entry("v2.5.0", self.v3), self.v3; self.h.update()
        r = self.h.rollback(); self.assertEqual(r["installed"], "v2.4.5"); self.assertEqual(self.cur(), self.v2)
        s = self.h.status(); self.assertEqual((s["installed"], s["previous"]), ("v2.4.5", None)); self.assertEqual(self.leftovers(), [])

    def test_first_update_rolls_back_to_the_image_copy(self):
        self.h.update(); r = self.h.rollback(); self.assertEqual((r["installed"], self.cur()), ("v2.4.4", None))
        self.assertEqual(self.h.status()["source"], "image")

    def test_nothing_to_roll_back_to(self):
        self.assertEqual(self.err(self.h.rollback), "no_previous"); self.assertEqual(self.cur(), None)
        os.remove(self.factory + "/boot.3dsx"); self.assertEqual(self.err(self.h.rollback), "no_previous")

    def test_missing_previous_but_card_copy_and_no_image_copy_changes_nothing(self):
        self.h.update(); os.remove(self.factory + "/boot.3dsx")
        self.assertEqual(self.err(self.h.rollback), "no_previous"); self.assertEqual(self.cur(), self.v2)

    def test_corrupt_previous_is_not_restored(self):
        self.h.update(); self.src.ent, self.src.data = entry("v2.5.0", self.v3), self.v3; self.h.update()
        open(self.root + "/previous/boot.3dsx", "wb").write(b"garbage"); self.assertEqual(self.err(self.h.rollback), "bad_file"); self.assertEqual(self.cur(), self.v3)

    def test_refuses_while_the_home_runs(self):
        self.h.update(); self.running = True; self.assertEqual(self.err(self.h.rollback), "home_running"); self.assertEqual(self.cur(), self.v2)


class Versions(unittest.TestCase):
    def test_parse_and_order(self):
        self.assertEqual(hb.parse_version("v2.4.4"), (2, 4, 4)); self.assertEqual(hb.parse_version("2.10"), (2, 10))
        self.assertGreater(hb.parse_version("v2.10.0"), hb.parse_version("v2.9.9"))
        for bad in ("", "latest", "v", "v1.x", None, 5, "v" + "1." * 20 + "1", "../../etc"): self.assertIsNone(hb.parse_version(bad), bad)


class Manifest(unittest.TestCase):
    """The signed manifest's optional `components`: validated, never able to fail an OS update, ignored by older devices."""
    def setUp(self):
        from otahelp import Env
        self.env = Env(); self.addCleanup(self.env.close)

    def publish(self, comps):
        from ota import release
        sysf = os.path.join(self.env.imgs, "sx"); open(sysf, "wb").write(b"s" * 5000)
        bootf = os.path.join(self.env.imgs, "bx"); open(bootf, "wb").write(b"b" * 500)
        release.build_release(self.env.host, "stable", "0.2.0", 20, sysf, {"rpduo": (bootf, "raw", 1)}, components=comps)
        self.env.serve(); return self.env.boot()

    def test_check_records_the_verified_components_even_without_an_os_update(self):
        e = self.publish({"hbmenu": entry("v2.4.5", launcher("x"), url="c/boot.3dsx")})
        e.check(); self.assertEqual(e.component("hbmenu")["version"], "v2.4.5")
        self.assertTrue(e.component("hbmenu")["url"].startswith("http"))                # resolved against the manifest url
        self.assertIsNone(e.component("other"))

    def test_bad_entries_are_dropped_not_fatal(self):
        e = self.publish({"hbmenu": {"version": "v1", "url": "file:///etc/passwd", "size": 3, "sha256": "0" * 64}, "ok": entry("v1", launcher("y"), url="c/ok.3dsx")})
        info = e.check(); self.assertTrue(info["available"]); self.assertIsNone(e.component("hbmenu")); self.assertIsNotNone(e.component("ok"))

    def test_a_foreign_host_is_refused_before_any_request(self):
        e = self.publish({"hbmenu": entry("v2.4.5", launcher("x"))}); e.check()
        with self.assertRaises(OtaError) as x: e.component("hbmenu")                  # the entry names example.test, the manifest is on 127.0.0.1
        self.assertEqual(x.exception.code, "bad_host")

    def test_no_components_key_is_fine(self):
        e = self.publish(None); e.check(); self.assertIsNone(e.component("hbmenu"))

    def test_engine_source_end_to_end(self):
        data = launcher("served", 3000)
        e = self.publish({"hbmenu": entry("v2.4.5", data, url="c/boot.3dsx")})
        os.makedirs(os.path.join(self.env.host, "stable", "c")); open(os.path.join(self.env.host, "stable", "c", "boot.3dsx"), "wb").write(data)
        t = tempfile.mkdtemp(); fac = t + "/fac"; os.makedirs(fac); open(fac + "/boot.3dsx", "wb").write(launcher("old")); open(fac + "/VERSION", "w").write("v2.4.4")
        h = hb.Hbmenu(t + "/card/hbmenu", fac, hb.EngineSource(e), running=lambda: False)
        self.assertEqual(h.update()["installed"], "v2.4.5"); self.assertEqual(open(t + "/card/hbmenu/boot.3dsx", "rb").read(), data)


class Verbs(unittest.TestCase):
    def setUp(self):
        from backends import FakeWifi
        from sysbridge import Bridge, make_server
        from test_sysbridge import Client
        t = tempfile.mkdtemp(prefix="hbv-"); fac = t + "/fac"; os.makedirs(fac); v1 = launcher("a"); open(fac + "/boot.3dsx", "wb").write(v1); open(fac + "/VERSION", "w").write("v2.4.4")
        self.v2 = launcher("b", 2500); self.src = FakeSource(entry("v2.4.5", self.v2), self.v2)
        self.run = False
        self.h = hb.Hbmenu(t + "/card/hbmenu", fac, self.src, running=lambda: self.run)
        self.path = t + "/s.sock"; self.srv = make_server(self.path, Bridge(FakeWifi({}), hbmenu=self.h))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.c = Client(self.path)
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))

    def test_status_update_rollback(self):
        r = self.c.call(cmd="hbmenu.status"); self.assertTrue(r["ok"]); self.assertEqual((r["result"]["installed"], r["result"]["update"]), ("v2.4.4", True))
        r = self.c.call(cmd="hbmenu.update"); self.assertTrue(r["ok"]); self.assertEqual(r["result"]["installed"], "v2.4.5")
        self.assertFalse(self.c.call(cmd="hbmenu.status")["result"]["update"])
        r = self.c.call(cmd="hbmenu.rollback"); self.assertTrue(r["ok"]); self.assertEqual(r["result"]["installed"], "v2.4.4")

    def test_errors_are_codes(self):
        self.run = True; r = self.c.call(cmd="hbmenu.update"); self.assertEqual((r["ok"], r["error"]), (False, "home_running"))
        self.run = False; self.src.data = b"3DSX" + b"x" * 100; self.src.ent["size"] = 104
        r = self.c.call(cmd="hbmenu.update"); self.assertEqual((r["ok"], r["error"]), (False, "bad_hash"))

    def test_status_refresh_flag_and_no_hbmenu(self):
        self.c.call(cmd="hbmenu.status", refresh=True); self.assertEqual(self.src.refreshed, 1)
        from backends import FakeWifi
        from sysbridge import Bridge
        with self.assertRaises(Exception): Bridge(FakeWifi({})).handle({"cmd": "hbmenu.status"})


if __name__ == "__main__":
    unittest.main()
