import base64, errno, json, os, sys, unittest
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(__file__))
from otahelp import DEV, SLOT, Env, blob, sha, tar_of  # noqa: E402
from ota import manifest as mf  # noqa: E402
from ota.bootctl import FakeBootControl  # noqa: E402
from ota.errors import OtaError  # noqa: E402
from ota.testkey import OTHER_SEED, TEST_PUBLIC  # noqa: E402
from ota.transfer import HttpFetcher, Response, extract_tar  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.addCleanup(self.env.close)

    def code(self, fn, *a):
        with self.assertRaises(OtaError) as c:
            fn(*a)
        return c.exception.code

    def v2(self, **kw):
        self.sys2, self.boot2, self.m2 = self.env.publish("0.2.0", 20, **kw)
        self.env.serve()
        return self.env.boot()


class ManifestTest(Base):
    """Refuse an empty, unsigned, wrong-key, tampered, wrong-channel, wrong-device or malformed manifest."""

    def raw(self, **over):
        m = {"format": 1, "channel": "stable", "version": "1", "build": 5, "boot": {DEV: {"url": "b/x", "size": 5, "sha256": "a" * 64, "rev": 1}},
             "system": {"url": "b/y", "size": 9, "sha256": "b" * 64}}
        m.update(over)
        return json.dumps(m).encode()

    def sig(self, raw, seed=None):
        from ota import ed25519
        from ota.testkey import TEST_SEED
        return base64.b64encode(ed25519.sign(seed or TEST_SEED, raw)).decode()

    def parse(self, raw, sig=None, channel="stable", device=DEV):
        return mf.parse(raw, self.sig(raw) if sig is None else sig, [TEST_PUBLIC], channel, device)

    def test_good_manifest_parses(self):
        self.assertEqual(self.parse(self.raw())["build"], 5)

    def test_empty(self):
        self.assertEqual(self.code(self.parse, b"", ""), "empty_manifest")

    def test_unsigned_variants(self):
        r = self.raw()
        for s in ("", "not base64!!", base64.b64encode(b"short").decode()):
            self.assertEqual(self.code(self.parse, r, s), "unsigned")

    def test_wrong_key_and_tamper(self):
        r = self.raw()
        self.assertEqual(self.code(self.parse, r, self.sig(r, OTHER_SEED)), "bad_signature")
        self.assertEqual(self.code(self.parse, r.replace(b'"build": 5', b'"build": 6'), self.sig(r)), "bad_signature")

    def test_signed_garbage_is_not_parsed_as_a_manifest(self):
        for r in (b"not json", b"[1]"):
            self.assertEqual(self.code(self.parse, r), "bad_manifest")

    def test_wrong_channel_and_device_and_format(self):
        self.assertEqual(self.code(self.parse, self.raw(channel="beta")), "wrong_channel")
        self.assertEqual(self.code(self.parse, self.raw(), None, "stable", "other-dev"), "no_boot_for_device")
        self.assertEqual(self.code(self.parse, self.raw(format=2)), "unsupported_format")

    def test_field_validation(self):
        bad = [dict(build=-1), dict(build=True), dict(version=""), dict(boot=[1]),
               dict(system={"url": "b/y", "size": 0, "sha256": "b" * 64}),
               dict(system={"url": "b/y", "size": 9, "sha256": "B" * 64}),
               dict(system={"url": "/etc/passwd", "size": 9, "sha256": "b" * 64}),
               dict(system={"url": "../x", "size": 9, "sha256": "b" * 64}),
               dict(system={"url": "ftp://evil/x", "size": 9, "sha256": "b" * 64}),
               dict(system={"url": "b/y", "size": 9, "sha256": "b" * 64, "kind": "exe"}),
               dict(boot={DEV: {"url": "b/x", "size": 5, "sha256": "a" * 64}})]  # boot without rev
        for over in bad:
            self.assertEqual(self.code(self.parse, self.raw(**over)), "bad_manifest", over)

    def test_keyfile(self):
        self.assertEqual(len(mf.load_pubkeys("# c\n" + TEST_PUBLIC.hex() + "  # x\n\n" + OTHER_SEED.hex() + "\n")), 2)
        for t in ("", "zz", "abcd"):
            self.assertEqual(self.code(mf.load_pubkeys, t), "bad_keyfile")

    def test_rotation_second_key_verifies(self):
        r = self.raw()
        from ota import ed25519
        k2 = ed25519.public_key(OTHER_SEED)
        mf.parse(r, self.sig(r, OTHER_SEED), [TEST_PUBLIC, k2], "stable", DEV)


class CheckTest(Base):
    def test_available_reports_notes_and_sizes(self):
        e = self.v2()
        i = e.check()
        self.assertTrue(i["available"]); self.assertEqual((i["version"], i["notes"]), ("0.2.0", "notes 0.2.0"))
        self.assertEqual(i["download_bytes"], self.env.sys_size)  # boot piece unchanged: not counted
        self.assertFalse(i["boot_changed"]); self.assertEqual(e.status()["state"], "available")

    def test_boot_change_counts_in_download(self):
        e = self.v2(boot=blob("newboot", 40_000), rev=2)
        self.assertEqual(e.check()["download_bytes"], self.env.sys_size + 40_000)

    def test_same_or_older_build_not_offered(self):
        self.env.publish("0.1.0", 10); self.env.serve(); e = self.env.boot()
        self.assertFalse(e.check()["available"])
        self.env.publish("0.0.9", 5); self.assertFalse(e.check()["available"])
        self.assertEqual(self.code(e.stage), "nothing_to_apply")

    def test_beta1_card_does_not_offer_beta1_to_itself(self):
        """B1: a card stamped with the tag's own release file (ci.release_file) sees its own published build as up to date; the old fixed file (build 1) did not."""
        from ota import ci
        self.env.release = dict(self.env.release, **ci.release_file("0.1.0-beta.1"))
        self.env.publish("0.1.0-beta.1", 100001, channel="beta"); self.env.serve(); e = self.env.boot(cfg_kw={"channel": "beta"})
        self.assertFalse(e.check()["available"])
        self.assertEqual(self.code(e.stage), "nothing_to_apply")
        self.env.publish("0.1.0-beta.2", 100002, channel="beta")
        self.assertTrue(e.check()["available"])

    def test_the_old_fixed_release_file_offered_beta1_to_itself(self):
        self.env.release = dict(self.env.release, version="0.1.0-rgds-beta", build=1)
        self.env.publish("0.1.0-beta.1", 100001, channel="beta"); self.env.serve(); e = self.env.boot(cfg_kw={"channel": "beta"})
        self.assertTrue(e.check()["available"])

    def test_min_build_blocks(self):
        e = self.v2(min_build=15)
        i = e.check()
        self.assertFalse(i["available"]); self.assertEqual(i["blocked"], "too_old")

    # ---- Kyle 12-17: beta.1 cards look on eternal-mu/os, private until 17:00 and without a ch-beta release until the first eternalos release.
    # Not published yet (404), not allowed yet (401/403), a server error or no network at all: "no update right now", no error shown, the next check tries again.
    def status_server(self, code):
        import http.server, threading

        class H(http.server.BaseHTTPRequestHandler):
            hits = []

            def do_GET(h):
                H.hits.append(h.path); h.send_response(code); h.send_header("Content-Length", "0"); h.end_headers()

            def log_message(h, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        return "http://127.0.0.1:%d/ch-beta/manifest.json" % srv.server_address[1], H

    def test_not_published_or_not_allowed_is_plain_no_update_with_no_error(self):
        self.env.url = ""
        for code in (404, 401, 403):
            url, h = self.status_server(code)
            e = self.env.boot(cfg_kw={"manifest_urls": {"stable": url, "beta": url}})
            i = e.check()
            self.assertFalse(i["available"], code); self.assertNotIn("unreachable", i)   # the host answered: nothing is published for us (yet)
            st = e.status()
            self.assertIsNone(st["last_error"], code); self.assertEqual(st["state"], "idle", code)
            self.assertIsNone(e.st["update"], code); self.assertTrue(h.hits, code)

    def test_server_error_is_unreachable_with_no_stored_error(self):
        self.env.url = ""
        for code in (500, 502, 503):
            url, h = self.status_server(code)
            e = self.env.boot(cfg_kw={"manifest_urls": {"stable": url, "beta": url}})
            i = e.check()
            self.assertFalse(i["available"], code); self.assertTrue(i["unreachable"], code)
            self.assertIsNone(e.status()["last_error"], code); self.assertEqual(e.status()["state"], "idle", code)
            self.assertIsNone(e.st["update"], code)

    def test_no_network_at_all_is_unreachable_with_no_stored_error(self):
        e = self.v2()
        self.env.srv.shutdown(); self.env.srv.server_close(); self.env.srv = None
        i = e.check()
        self.assertFalse(i["available"]); self.assertTrue(i["unreachable"])
        self.assertIsNone(e.status()["last_error"]); self.assertEqual(e.status()["state"], "idle")
        self.assertEqual(self.code(e.stage), "nothing_to_apply")

    def test_timeout_dns_and_reset_are_unreachable(self):
        import socket, urllib.error
        self.env.url = "https://updates.invalid/"
        for exc in (socket.timeout("timed out"), urllib.error.URLError(socket.gaierror(-2, "Name or service not known")), ConnectionResetError("reset")):
            def down(f, _x=exc):
                def boom(*a, **k): raise _x
                f.opener.open = boom
                return f
            e = self.env.boot(wrap=down, cfg_kw={"allow_http": False})
            i = e.check()
            self.assertTrue(i["unreachable"], repr(exc)); self.assertFalse(i["available"]); self.assertIsNone(e.status()["last_error"])

    def test_the_next_check_retries_and_finds_the_release_once_it_exists(self):
        self.env.publish("0.1.0", 10, channel="beta"); self.env.serve()   # the host answers, but nothing newer (and no stable manifest at all)
        e = self.env.boot(cfg_kw={"channel": "stable"})
        i = e.check(); self.assertFalse(i["available"]); self.assertNotIn("unreachable", i)
        self.env.publish("0.2.0", 20, channel="stable")
        i = e.check()
        self.assertTrue(i["available"]); self.assertNotIn("unreachable", i)
        self.assertEqual(e.status()["state"], "available")

    def test_a_cached_update_survives_a_check_that_could_not_reach_the_host(self):
        e = self.v2(); self.assertTrue(e.check()["available"])
        self.env.srv.shutdown(); self.env.srv.server_close(); self.env.srv = None
        self.assertTrue(e.check()["unreachable"])
        self.assertEqual(e.status()["state"], "available"); self.assertIsNone(e.status()["last_error"])

    def test_a_manifest_that_is_there_but_wrong_is_still_an_error(self):
        e = self.v2(seed=OTHER_SEED)
        self.assertEqual(self.code(e.check), "bad_signature")

    def test_empty_manifest_on_server_refused(self):
        self.v2()
        open(os.path.join(self.env.host, "stable", "manifest.json"), "wb").close()
        self.assertEqual(self.code(self.env.boot().check), "empty_manifest")

    def test_unsigned_manifest_on_server_refused(self):
        e = self.v2()
        os.unlink(os.path.join(self.env.host, "stable", "manifest.json.sig"))
        i = e.check(); self.assertFalse(i["available"]); self.assertNotIn("unreachable", i)  # 404: the release is not (fully) published yet: no update right now
        open(os.path.join(self.env.host, "stable", "manifest.json.sig"), "w").write("")
        self.assertEqual(self.code(e.check), "unsigned")

    def test_wrong_key_on_server_refused_and_no_update_cached(self):
        e = self.v2(seed=OTHER_SEED)
        self.assertEqual(self.code(e.check), "bad_signature")
        self.assertEqual(self.code(e.stage), "nothing_to_apply")

    def test_channel_switch_uses_that_channels_manifest(self):
        self.env.publish("0.2.0", 20); self.env.publish("0.3.0b", 30, channel="beta"); self.env.serve(); e = self.env.boot()
        self.assertEqual(e.check()["version"], "0.2.0")
        e.set_channel("beta"); self.assertIsNone(e.st["update"])
        self.assertEqual(e.check()["version"], "0.3.0b")
        self.assertEqual(self.code(e.set_channel, "nightly"), "bad_value")

    def test_beta_manifest_served_on_stable_url_refused(self):
        self.env.publish("0.3.0b", 30, channel="beta"); self.env.serve()
        import shutil
        shutil.copytree(os.path.join(self.env.host, "beta"), os.path.join(self.env.host, "stable"))
        self.assertEqual(self.code(self.env.boot().check), "wrong_channel")


class StageTest(Base):
    def test_restage_durably_invalidates_old_verification_before_writing(self):
        e = self.v2()
        e.check()
        e.stage()
        write_piece = e._write_piece

        def check_state(*args):
            with open(e.path) as f:
                state = json.load(f)
            self.assertFalse(state["staged"]["verified"])
            self.assertFalse(state["slots"]["b"]["valid"])
            return write_piece(*args)

        e._write_piece = check_state
        e.stage()

    def test_newly_checked_manifest_replaces_staged_bytes_for_same_build(self):
        e = self.v2()
        e.check()
        e.stage()
        system = blob("replacement", len(self.sys2))
        self.env.publish("0.2.0", 20, system=system)
        e.check()
        e.apply()
        self.assertEqual(self.env.slot_bytes("system", "b", len(system)), system)

    def test_fresh_check_with_no_update_disables_old_cached_manifest(self):
        e = self.v2()
        self.assertTrue(e.check()["available"])
        self.env.publish("0.1.0", 10)
        self.assertFalse(e.check()["available"])
        self.assertEqual(self.code(e.stage), "nothing_to_apply")
        self.assertFalse(self.env.bc.is_unbootable("b"))

    def test_oversized_blob_with_matching_prefix_is_refused(self):
        e = self.v2()
        e.check()
        p = os.path.join(self.env.host, "stable", self.m2["system"]["url"])
        with open(p, "ab") as f:
            f.write(b"trailing data")
        self.assertEqual(self.code(e.stage), "bad_blob")
        self.assertEqual(self.code(e.switch), "nothing_staged")

    def test_writes_only_the_inactive_slot(self):
        e = self.v2()
        before = (self.env.slot_hash("system", "a"), self.env.slot_hash("boot", "a"), self.env.bc.active(), self.env.bc.is_successful("a"))
        e.check(); r = e.stage()
        self.assertEqual(r["slot"], "b")
        self.assertEqual((self.env.slot_hash("system", "a"), self.env.slot_hash("boot", "a"), self.env.bc.active(), self.env.bc.is_successful("a")), before)
        self.assertEqual(self.env.slot_bytes("system", "b", len(self.sys2)), self.sys2)
        self.assertEqual(self.env.bc.active(), "a")  # staging never switches
        self.assertEqual(e.status()["state"], "ready")

    def test_slot_unbootable_while_written_and_after_failure(self):
        e = self.v2()
        e.check()
        seen = []
        orig = e._write_piece
        e._write_piece = lambda *a, **k: (seen.append(self.env.bc.is_unbootable("b")), orig(*a, **k))
        e.stage()
        self.assertTrue(all(seen))

    def test_hash_mismatch_never_switches(self):
        e = self.v2()
        e.check()
        p = os.path.join(self.env.host, "stable", self.m2["system"]["url"])
        data = bytearray(open(p, "rb").read()); data[1000] ^= 1
        open(p, "wb").write(bytes(data))  # same size, one bit flipped, signed hash no longer matches
        self.assertEqual(self.code(e.stage), "hash_mismatch")
        self.assertEqual(self.code(e.switch), "nothing_staged")
        self.assertEqual(self.env.bc.active(), "a"); self.assertTrue(self.env.bc.is_unbootable("b"))
        self.assertFalse(e.st["slots"]["b"]["valid"])

    def test_truncated_blob_refused(self):
        e = self.v2()
        e.check()
        p = os.path.join(self.env.host, "stable", self.m2["system"]["url"])
        open(p, "r+b").truncate(1000)
        self.assertEqual(self.code(e.stage), "network")  # ends early
        self.assertEqual(self.code(e.switch), "nothing_staged")

    def test_image_bigger_than_slot_refused_before_writing(self):
        self.env.sys_size = SLOT + 10
        e = self.v2()
        e.check()
        self.assertEqual(self.code(e.stage), "too_big")
        self.assertEqual(self.env.slot_bytes("system", "b", 16), b"\0" * 16)

    def test_busy_when_switch_pending_or_unconfirmed(self):
        e = self.v2(); e.check(); e.stage(); e.switch()
        self.assertEqual(self.code(e.stage), "busy")
        self.env.publish("0.3.0", 30); self.env.bc.reboot(); e2 = self.env.boot(); e2.check()
        self.assertEqual(e2.status()["state"], "unconfirmed")
        self.assertEqual(self.code(e2.stage), "busy")  # running slot not confirmed: the old slot is the rollback target

    def test_never_targets_booted_or_active_slot(self):
        e = self.v2(); e.check()
        self.env.bc.set_active("b")  # bootloader will try b next: it is not "inactive"
        self.assertEqual(self.code(e.stage), "busy")
        self.assertEqual(self.env.slot_bytes("system", "b", 16), b"\0" * 16)

    def test_boot_copied_forward_when_unchanged(self):
        e = self.v2(); e.check(); e.stage()
        self.assertEqual(self.env.slot_bytes("boot", "b", len(self.env.v1["boot"])), self.env.v1["boot"])
        self.assertFalse(any("boot" in p and p.endswith(".boot") for p, _ in self.env.srv.requests))

    def test_boot_downloaded_when_changed(self):
        e = self.v2(boot=blob("newboot", 40_000), rev=2); e.check(); e.stage()
        self.assertEqual(self.env.slot_bytes("boot", "b", 40_000), blob("newboot", 40_000))
        self.assertEqual(self.env.slot_bytes("boot", "a", 10), self.env.v1["boot"][:10])  # active boot untouched

    def test_tar_boot_piece_extracted_into_slot_dir(self):
        t = tar_of({"Image": b"kernel", "dtb/rk.dtb": b"dt"})
        self.env.publish("0.2.0", 20, boot=t, kind="tar", rev=2); self.env.serve()
        d = self.env.bc.target("boot", "b") + "_dir"
        self.env.bc.target = lambda kind, slot, _o=self.env.bc.target: d if kind == "boot" and slot == "b" else _o(kind, slot)
        e = self.env.boot(); e.check(); e.stage()
        self.assertEqual(open(os.path.join(d, "dtb", "rk.dtb"), "rb").read(), b"dt")

    def test_tar_extractor_receives_only_the_signed_bytes(self):
        archive = tar_of({"Image": b"kernel"})
        e = self.v2(boot=archive, kind="tar")
        target = self.env.bc.target
        directory = os.path.join(self.env.tmp, "bootdir_b")
        self.env.bc.target = lambda kind, slot: directory if (kind, slot) == ("boot", "b") else target(kind, slot)
        staging = os.path.join(e.dir, "staging")
        os.makedirs(staging)
        with open(os.path.join(staging, "boot.tar"), "wb") as f:
            f.truncate(2 * len(archive))

        def extract(path, dest):
            self.assertEqual(os.path.getsize(path), len(archive))
            extract_tar(path, dest)

        e.check()
        with patch("ota.engine.extract_tar", side_effect=extract):
            e.stage()

    def test_unsafe_tar_refused(self):
        t = tar_of({"../../evil": b"x"})
        self.env.publish("0.2.0", 20, boot=t, kind="tar", rev=2); self.env.serve()
        d = os.path.join(self.env.tmp, "bootdir_b")
        self.env.bc.target = lambda kind, slot, _o=self.env.bc.target: d if kind == "boot" and slot == "b" else _o(kind, slot)
        e = self.env.boot(); e.check()
        self.assertEqual(self.code(e.stage), "bad_blob")
        self.assertFalse(os.path.exists(os.path.join(self.env.tmp, "evil")))


class ResumeTest(Base):
    def test_range_error_from_zero_fails_instead_of_repeating(self):
        e = self.v2()
        e.check()
        offsets = []

        def open_blob(url, offset):
            offsets.append(offset)
            self.assertLess(len(offsets), 3, "repeated a rejected request")
            return Response(416, offset, lambda n: b"", lambda: None)

        e.fetcher.open = open_blob
        self.assertEqual(self.code(e.stage), "network")
        self.assertEqual(offsets, [0])
        self.assertEqual(self.env.bc.active(), "a")

    def test_resume_after_dropped_connection_uses_range(self):
        self.env.publish("0.2.0", 20)
        self.env.serve(drop_after=150_000)
        e = self.env.boot(); e.check()
        self.assertEqual(self.code(e.stage), "network")
        off = e.st["staged"]["system_off"]
        self.assertTrue(0 < off <= 150_000, off)
        e = self.env.boot()  # new process: offsets come from the state file
        self.assertEqual(e.st["staged"]["system_off"], off)
        e.stage()
        ranges = [r for p, r in self.env.srv.requests if "/blobs/" in p and r]
        self.assertEqual(ranges, [f"bytes={off}-"])
        sysb = open(os.path.join(self.env.imgs, "s20"), "rb").read()
        self.assertEqual(self.env.slot_bytes("system", "b", len(sysb)), sysb)

    def test_server_ignoring_range_restarts_from_zero(self):
        self.env.publish("0.2.0", 20); self.env.serve(drop_after=100_000)

        class NoRange(HttpFetcher):
            def open(s, rel, offset):
                return HttpFetcher.open(s, rel, 0)  # a host without Range support answers 200 from byte 0
        e = self.env.boot(wrap=lambda f: NoRange(allow_http=True)); e.check()
        self.assertEqual(self.code(e.stage), "network")
        e.stage()
        sysb = open(os.path.join(self.env.imgs, "s20"), "rb").read()
        self.assertEqual(self.env.slot_bytes("system", "b", len(sysb)), sysb)

    def test_resume_at_wrong_offset_refused(self):
        self.env.publish("0.2.0", 20); self.env.serve(drop_after=100_000)
        e = self.env.boot(); e.check()
        self.code(e.stage)

        class Wrong(HttpFetcher):
            def open(s, rel, offset):
                r = HttpFetcher.open(s, rel, offset)
                return Response(206, offset + 1, r.read, r.close) if offset else r
        e = self.env.boot(wrap=lambda f: Wrong(allow_http=True))
        self.assertEqual(self.code(e.stage), "network")

    def test_cancel(self):
        e = self.v2(); e.check(); e.cancelled = False
        orig = e._tick
        def tick(*a):
            cb = orig(*a)
            def c(off):
                e.cancelled = True; cb(off)
            return c
        e._tick = tick
        e.cancelled = False
        self.assertEqual(self.code(e.stage), "cancelled")
        self.assertEqual(self.env.bc.active(), "a")


class LifecycleTest(Base):
    def test_signed_replay_after_rollback_cannot_overwrite_the_previous_slot(self):
        e = self.v2()
        e.apply()
        self.env.bc.reboot()
        e = self.env.boot()
        e.mark_good()
        e.rollback()
        self.env.bc.reboot()
        e = self.env.boot()
        before = self.env.slot_hash("system", "b")

        # A stale but correctly signed release sits between the two installed builds.
        self.env.publish("0.1.5", 15)
        self.assertFalse(e.check()["available"])
        self.assertEqual(self.code(e.stage), "nothing_to_apply")
        self.assertEqual(self.env.slot_hash("system", "b"), before)
        self.assertEqual(e.rollback()["slot"], "b")  # deliberate undo remains available

    def test_release_floor_is_migrated_and_persists_after_high_slot_is_overwritten(self):
        e = self.v2()
        e.apply()
        self.env.bc.reboot()
        e = self.env.boot()
        e.mark_good()
        e.rollback()
        self.env.bc.reboot()
        e = self.env.boot()
        e.st.pop("release_high_water", None)  # state written by the old engine
        e._save()
        e = self.env.boot()
        self.assertEqual(e.st["release_high_water"], 20)
        self.env.publish("0.3.0", 30)
        e.check()
        e.stage()  # overwrites the higher good slot without installing anything
        e = self.env.boot()
        self.env.publish("0.2.0", 20, channel="beta")
        e.set_channel("beta")
        self.assertFalse(e.check()["available"])
        self.env.publish("0.2.5", 25, channel="beta")
        self.assertTrue(e.check()["available"])  # staging 30 did not raise the floor

    def test_update_confirm_and_user_rollback(self):
        e = self.v2(); r = e.apply()
        self.assertEqual((r["reboot_required"], r["slot"]), (True, "b"))
        self.assertEqual(e.status()["state"], "reboot_required")
        self.assertEqual(self.code(e.rollback), "busy")
        self.assertEqual(self.env.bc.reboot(), "b")
        e = self.env.boot()
        s = e.status()
        self.assertEqual((s["state"], s["version"], s["slot"]), ("unconfirmed", "0.2.0", "b"))
        e.mark_good()
        s = e.status()
        self.assertEqual((s["state"], s["previous"]["version"], s["can_rollback"], s["last_result"]["kind"]), ("idle", "0.1.0", True, "updated"))
        self.assertTrue(self.env.bc.is_successful("b"))
        r = e.rollback(); self.assertEqual(r["slot"], "a")
        self.assertEqual(self.env.bc.reboot(), "a")
        e = self.env.boot()
        s = e.status()
        self.assertEqual((s["version"], s["state"], s["last_result"]["kind"]), ("0.1.0", "idle", "rolled_back_by_user"))
        self.assertTrue(self.env.bc.is_successful("a"))
        self.assertEqual(s["previous"]["version"], "0.2.0")  # undo works while the slot is intact
        self.assertEqual(self.env.slot_bytes("system", "b", len(self.sys2)), self.sys2)

    def test_rollback_without_previous_refused(self):
        self.assertEqual(self.code(self.v2().rollback), "no_previous")

    def test_forced_failed_boot_rolls_back_automatically(self):
        """v1 -> v2 -> the new slot never confirms -> bootloader falls back after 3 tries -> v1, v2 not retried."""
        e = self.v2(); e.apply()
        a_before = self.env.slot_hash("system", "a")
        booted = [self.env.bc.reboot() for _ in range(3)]  # three tries on the new slot, each "crashes"
        self.assertEqual(booted, ["b", "b", "b"])
        self.assertEqual(self.env.bc.reboot(), "a")  # fourth: out of tries, slot unbootable, fall back
        e = self.env.boot()
        s = e.status()
        self.assertEqual((s["version"], s["slot"], s["state"]), ("0.1.0", "a", "idle"))
        self.assertEqual((s["last_result"]["kind"], s["last_result"]["build"]), ("rolled_back", 20))
        self.assertFalse(s["can_rollback"]); self.assertIsNone(s["previous"])  # the failed slot is not a rollback target
        self.assertFalse(e.check()["available"])  # the failed build is not offered again
        self.assertEqual(self.code(e.rollback), "no_previous")
        self.assertEqual(self.env.slot_hash("system", "a"), a_before)  # v1 never written during any of it

    def test_confirmed_before_tries_run_out_keeps_new_slot(self):
        e = self.v2(); e.apply()
        self.env.bc.reboot(); self.env.bc.reboot()
        e = self.env.boot(); e.mark_good()
        for _ in range(5):
            self.assertEqual(self.env.bc.reboot(), "b")

    def test_confirmation_survives_power_loss_before_engine_state_save(self):
        e = self.v2()
        e.apply()
        self.env.bc.reboot()
        e = self.env.boot()
        with patch.object(e, "_save", side_effect=RuntimeError("power cut")):
            with self.assertRaises(RuntimeError):
                e.mark_good()
        e = self.env.boot()
        self.assertEqual(e.status()["last_result"]["kind"], "updated")
        e.rollback()
        self.env.bc.reboot()
        e = self.env.boot()
        self.assertTrue(e.status()["can_rollback"])
        self.assertEqual(e.status()["previous"]["build"], 20)

    def test_full_disk_during_settings_backup_preserves_existing_backup(self):
        e = self.v2()
        e.check()
        e.stage()
        e._backup_store()
        backup = os.path.join(e.dir, "backup", "settings.json")
        with open(backup, "rb") as f:
            original = f.read()

        def fail_copy(src, dst):
            with open(dst, "wb") as f:
                f.write(b"{")
            raise OSError(errno.ENOSPC, "disk full")

        with patch("ota.engine.shutil.copyfile", side_effect=fail_copy):
            with self.assertRaises(OSError):
                e.switch()
        with open(backup, "rb") as f:
            self.assertEqual(f.read(), original)
        self.assertEqual(os.listdir(os.path.dirname(backup)), ["settings.json"])
        self.assertEqual(self.env.bc.active(), "a")

    def test_power_loss_between_state_and_set_active(self):
        e = self.v2(); e.check(); e.stage()
        orig = self.env.bc.set_active
        self.env.bc.set_active = lambda s: (_ for _ in ()).throw(RuntimeError("power cut"))
        with self.assertRaises(RuntimeError):
            e.switch()
        self.env.bc.set_active = orig
        e = self.env.boot()
        self.assertIsNone(e.st["pending"])  # never switched: old slot still active, not marked failed
        self.assertEqual(e.st["failed_builds"], [])
        self.assertTrue(e.st["staged"]["verified"])
        e.switch()  # staged slot is still good: switch can be redone without downloading

    def test_power_loss_mid_download_leaves_old_slot_booting(self):
        self.env.publish("0.2.0", 20); self.env.serve(drop_after=100_000)
        e = self.env.boot(); e.check()
        self.code(e.stage)
        self.assertEqual(self.env.bc.reboot(), "a")  # unfinished slot b is unbootable; a boots
        self.assertEqual(self.env.boot().status()["version"], "0.1.0")

    def test_data_partition_never_touched(self):
        user_before = open(self.env.user_file, "rb").read()
        e = self.v2(); e.apply(); self.env.bc.reboot(); e = self.env.boot(); e.mark_good(); e.rollback()
        self.assertEqual(open(self.env.user_file, "rb").read(), user_before)
        self.assertEqual(sorted(os.listdir(self.env.data)), ["private", "settings.json"])
        self.assertEqual(os.listdir(os.path.join(self.env.data, "private")), ["user.bin"])

    def test_store_restored_if_new_release_bumped_schema_then_rolled_back(self):
        e = self.v2(); e.apply()
        json.dump({"schema": 2, "values": {"audio.volume": 33}}, open(self.env.store, "w"))  # v2's sysbridge migrated it
        self.env.bc.reboot(); e = self.env.boot(); e.mark_good(); e.rollback(); self.env.bc.reboot()
        self.env.boot()  # v1 starts: its store schema is 1
        self.assertEqual(json.load(open(self.env.store))["schema"], 1)

    def test_state_file_lost_reads_release_json(self):
        e = self.v2(); e.apply(); self.env.bc.reboot(); e = self.env.boot(); e.mark_good()
        os.unlink(os.path.join(self.env.tmp, "state", "state.json"))
        e = self.env.boot()
        self.assertEqual(e.status()["slot"], "b")  # the booted slot is known; falls back to the image's own release.json
        self.assertIsNone(e.status()["previous"])


class AutoUpdateTest(Base):
    def test_off_does_nothing_on_stages_never_switches(self):
        e = self.v2()
        self.assertEqual(e.maintenance()["state"], "idle")
        self.assertEqual(self.env.slot_bytes("system", "b", 16), b"\0" * 16)
        e.set_auto(True)
        self.assertEqual(e.maintenance()["state"], "ready")
        self.assertEqual(self.env.bc.active(), "a")
        self.assertEqual(self.code(e.set_auto, "yes"), "bad_value")
        e.switch(); self.assertEqual(self.env.bc.active(), "b")


class BackendTest(unittest.TestCase):
    def test_android_ab_commands(self):
        from ota.bootctl import AndroidAB
        log, answers = [], {"-c": "_a", "-a": "_b", "-x": "1", "-b": "1"}
        run = lambda argv: (log.append(argv[1:]), answers.get(argv[1], ""))[1]  # noqa: E731
        b = AndroidAB({"system_a": "/dev/sa", "boot_b": "/dev/bb"}, run)
        self.assertEqual((b.booted(), b.active(), b.is_successful("a"), b.target("system", "a")), ("a", "b", True, "/dev/sa"))
        b.set_active("b"); b.mark_successful("a"); b.mark_unbootable("b")
        self.assertEqual([c for c in log if c != ["-c"]][-3:], [["-s", "b"], ["-m"], ["-u", "b"]])
        with self.assertRaises(OtaError):
            b.mark_successful("b")  # the HAL confirms only the running slot

    def test_tool_failure_is_an_error_not_a_crash(self):
        from ota.bootctl import AndroidAB
        with self.assertRaises(OtaError) as c:
            AndroidAB({}, tool="/nonexistent/qbootctl").active()
        self.assertEqual(c.exception.code, "bootctl_failed")


if __name__ == "__main__":
    unittest.main()
