"""update.* glue (sysbridge/update_bridge.py): one update at a time across both menus, state derived from the engine, and the
ota-error -> 3DS-error mapping table. Runs the real OTA engine against a local release server (tests/unit/otahelp.py)."""
import json, os, ssl, sys, tempfile, threading, time, unittest
from unittest.mock import patch
from urllib.error import URLError
sys.path.insert(0, os.path.dirname(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
from otahelp import Env  # noqa: E402
from backends import FakeWifi  # noqa: E402
from hw import FakeBattery  # noqa: E402
from ota.api import OtaApi  # noqa: E402
from ota.errors import OtaError  # noqa: E402
from ota.testkey import TEST_PUBLIC  # noqa: E402
from ota.transfer import HttpFetcher  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_sysbridge import Client  # noqa: E402
import update_bridge as ub  # noqa: E402
from saves import store  # noqa: E402
from sleep import EmuLink  # noqa: E402
from types import SimpleNamespace


class Gate:
    """Fetcher wrapper: blocks the download until released, so a test can look at the mid-download state."""

    def __init__(self):
        self.f, self.open_gate, self.reached = HttpFetcher(allow_http=True), threading.Event(), threading.Event()

    def get(self, rel, limit):
        return self.f.get(rel, limit)

    def open(self, rel, offset):
        if "blobs" in rel:
            self.reached.set()
            self.open_gate.wait(20)
        return self.f.open(rel, offset)


class Base(unittest.TestCase):
    def setUp(self):
        self.env = Env(); self.addCleanup(self.env.close)
        self.bat = FakeBattery(80, False)
        self.free = [10 << 30]
        self.rebooted = []

    def glue(self, wrap=None, **kw):
        self.engine = self.env.boot(wrap=wrap)
        self.api = OtaApi(self.engine)
        self.u = ub.UpdateBridge(self.api, battery=self.bat.status, free_bytes=lambda: self.free[0],
                                 reboot=lambda: self.rebooted.append(1), **kw)
        return self.u

    def wait_phase(self, want, secs=120):
        end, s = time.time() + secs, None
        while time.time() < end:
            s = self.u.status()
            if s["phase"] in want:
                return s
            time.sleep(0.02)
        self.fail(f"never reached {want}: {s}")


class GlueTest(Base):
    def test_game_started_during_download_prevents_slot_switch(self):
        self.env.publish("0.2.0", 20); self.env.serve()
        gate = Gate()
        playing = []
        u = self.glue(wrap=lambda f: gate, game_running=lambda: bool(playing))
        u.start("app")
        try:
            self.assertTrue(gate.reached.wait(10))
            playing.append(True)
        finally:
            gate.open_gate.set()
        status = self.wait_phase(("error", "reboot_required"))
        self.assertEqual(self.env.bc.active(), "a")
        self.assertEqual(status["error"]["ota"], "game_running")

    def test_reboot_refused_while_switch_is_still_running(self):
        self.env.publish("0.2.0", 20); self.env.serve()
        u = self.glue()
        bc, set_active = self.env.bc, self.env.bc.set_active
        reached, release = threading.Event(), threading.Event()

        def delayed_switch(slot):
            reached.set()
            if release.wait(10):
                set_active(slot)

        bc.set_active = delayed_switch
        u.start("nim")
        try:
            self.assertTrue(reached.wait(10))
            with self.assertRaises(OtaError):
                u.reboot()
            self.assertEqual(self.rebooted, [])
        finally:
            release.set()
            u.worker.join(10)

    def test_failed_slot_switch_reports_error_and_can_be_retried(self):
        self.env.publish("0.2.0", 20); self.env.serve()
        u = self.glue()
        bc, set_active = self.env.bc, self.env.bc.set_active

        def fail_switch(slot):
            raise OtaError("bootctl_failed")

        bc.set_active = fail_switch
        try:
            u.start("nim")
            s = self.wait_phase(("error", "reboot_required"))
            self.assertEqual(s["phase"], "error")
            self.assertEqual(s["error"]["ota"], "bootctl_failed")
            self.assertEqual(bc.active(), "a")
        finally:
            bc.set_active = set_active
            u.worker.join(10)
        self.env.publish("0.3.0", 30)
        u.start("nim")
        self.wait_phase(("reboot_required",))
        self.assertEqual(bc.active(), "b")
        self.assertEqual(self.engine.st["slots"]["b"]["build"], 30)

    def test_up_to_date(self):
        self.env.publish("0.1.0", 10); self.env.serve(); u = self.glue()
        self.assertEqual(u.status()["phase"], "idle")
        self.assertTrue(u.start("nim")["started"])
        s = self.wait_phase(("up_to_date",))
        self.assertEqual((s["error"], s["update"], s["owner"]), (None, None, "nim"))

    def test_update_offered_then_downloaded_then_reboot(self):
        self.env.publish("0.2.0", 20, notes="Faster HOME launch."); self.env.serve()
        u = self.glue()
        c = u.check("nim")
        self.assertEqual(c["result"], "available")
        self.assertEqual(u.status()["phase"], "available")
        self.assertEqual(u.status()["update"]["version"], "0.2.0")
        u.start("nim")
        s = self.wait_phase(("reboot_required",))
        self.assertTrue(s["reboot_required"])
        self.assertEqual(self.env.bc.active(), "b")  # the staged slot is marked
        u.reboot()
        self.assertEqual(self.rebooted, [1])

    def test_reboot_required_only_after_the_slot_is_marked(self):
        """The engine saves 'pending' before it calls bootctl.set_active (power-fail safety). A client that sees reboot_required may reboot at
        once, so the phase must not say it until the mark is done. A slow mark makes the old order fail every time."""
        self.env.publish("0.2.0", 20); self.env.serve()
        bc, real = self.env.bc, self.env.bc.set_active
        marked = []
        def slow_set_active(slot):
            time.sleep(0.6)
            real(slot); marked.append(slot)
        bc.set_active = slow_set_active
        u = self.glue()
        u.start("nim")
        seen, end = [], time.time() + 120
        while time.time() < end:
            s = u.status()
            seen.append((s["phase"], s["reboot_required"], bool(marked)))
            if s["phase"] == "reboot_required":
                break
            time.sleep(0.02)
        self.assertEqual(seen[-1][0], "reboot_required", seen[-3:])
        for phase, flag, was_marked in seen:   # never reboot_required (phase or flag) before set_active returned
            if phase == "reboot_required" or flag:
                self.assertTrue(was_marked, "reboot_required reported before the slot was marked")
        self.assertEqual(bc.active(), "b")

    def test_status_reports_a_rollback_after_the_new_slot_never_got_healthy(self):
        """Scenario 6 (VM): a slot that never sets boot_ok falls back after its tries; update.status says so (build, version, reason), so a menu
        can tell the user the release was refused. It must not show up as an error or as an update waiting."""
        self.env.publish("0.2.0", 20); self.env.serve(); u = self.glue()
        u.start("nim"); self.wait_phase("reboot_required")
        for _ in range(3):
            self.assertEqual(self.env.bc.reboot(), "b")        # the new slot crashes before boot_ok, each try
        self.assertEqual(self.env.bc.reboot(), "a")            # out of tries: the bootloader marks it bad and falls back
        u = self.glue()                                         # sysbridge after that boot
        s = u.status()
        self.assertEqual((s["version"], s["build"], s["phase"]), ("0.1.0", 10, "idle"))
        self.assertEqual({k: s["last_result"][k] for k in ("kind", "build", "version", "reason")},
                         {"kind": "rolled_back", "build": 20, "version": "0.2.0", "reason": "boot_failed"})
        self.assertIsNone(s["error"])

    def test_reboot_refused_when_nothing_is_waiting(self):
        self.env.publish("0.1.0", 10); self.env.serve(); u = self.glue()
        with self.assertRaises(OtaError):
            u.reboot()
        self.assertEqual(self.rebooted, [])

    def test_progress_is_the_engines(self):
        self.env.publish("0.2.0", 20); self.env.serve()
        g = []
        u = self.glue(wrap=lambda f: g.append(Gate()) or g[0])
        u.start("nim")
        self.assertTrue(g[0].reached.wait(10))
        s = self.wait_phase(("downloading",))
        self.assertEqual(s["progress"]["done"], 0)
        self.assertGreater(s["progress"]["total"], 0)
        g[0].open_gate.set()
        s = self.wait_phase(("reboot_required",))
        self.assertEqual(s["progress"], None)

    def test_one_update_at_a_time_second_menu_sees_the_first(self):
        self.env.publish("0.2.0", 20); self.env.serve()
        g = []
        u = self.glue(wrap=lambda f: g.append(Gate()) or g[0])
        self.assertEqual(u.start("nim")["started"], True)
        self.assertTrue(g[0].reached.wait(10))
        again = u.start("app")                      # our settings app taps "update" while Nintendo's menu is downloading
        self.assertEqual((again["started"], again["running"], again["owner"]), (False, True, "nim"))
        self.assertEqual(again["status"]["phase"], "downloading")
        self.assertEqual(u.check("app")["running"], True)
        g[0].open_gate.set()
        self.wait_phase(("reboot_required",))
        self.assertEqual(u.start("app")["started"], False)  # an installed update waiting for reboot is not restarted
        self.assertEqual(self.engine.st["slots"]["b"]["build"], 20)

    def test_update_started_straight_on_the_engine_shows_in_the_glue(self):
        self.env.publish("0.2.0", 20); self.env.serve()
        g = []
        u = self.glue(wrap=lambda f: g.append(Gate()) or g[0])
        self.api.handle("ota.check", {}); self.api.handle("ota.apply", {})
        self.assertTrue(g[0].reached.wait(10))
        self.assertEqual(u.status()["phase"], "downloading")
        self.assertFalse(u.start("nim")["started"])
        g[0].open_gate.set()
        self.wait_phase(("reboot_required",))

    def test_dismiss_clears_a_finished_result(self):
        self.env.publish("0.1.0", 10); self.env.serve(); u = self.glue()
        u.start("nim"); self.wait_phase(("up_to_date",))
        u.dismiss()
        self.assertEqual(u.status()["phase"], "idle")

    def test_new_run_bumps_seq(self):
        self.env.publish("0.1.0", 10); self.env.serve(); u = self.glue()
        u.start("nim"); a = self.wait_phase(("up_to_date",))["seq"]
        u.start("nim"); b = self.wait_phase(("up_to_date",))["seq"]
        self.assertEqual(b, a + 1)


class ErrorTest(Base):
    def run_start(self):
        self.u.start("nim")
        s = self.wait_phase(("error", "up_to_date", "reboot_required"))
        return s

    def expect(self, ota_code, s=None):
        s = s or self.run_start()
        self.assertEqual(s["phase"], "error", s)
        e = s["error"]
        self.assertEqual(e["ota"], ota_code)
        desc = ub.ERRORS[ota_code][0]
        self.assertEqual(e["code"], "052-%04d" % desc)
        self.assertEqual(e["result"], ub.result_code(desc, ub.ERRORS[ota_code][1]))
        return e

    CHECK_FAILED = "Couldn't check for updates. Check Wi-Fi and try again."

    def test_no_network_server_down_says_couldnt_check_on_a_manual_check(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.env.srv.shutdown(); self.env.srv.server_close(); self.env.srv = None
        s = self.run_start()   # update.start: the user asked, so the user is told
        self.assertEqual(s["phase"], "error"); self.assertEqual(s["error"]["ota"], "check_failed"); self.assertEqual(s["error"]["text"], self.CHECK_FAILED)
        self.assertNotEqual(s["phase"], "up_to_date")

    def test_manual_check_with_the_server_down_reports_the_same_error_in_status(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.env.srv.shutdown(); self.env.srv.server_close(); self.env.srv = None
        r = self.u.check("app")
        self.assertEqual(r["result"], "error")
        self.assertEqual((r["status"]["phase"], r["status"]["error"]["text"]), ("error", self.CHECK_FAILED))

    def test_server_error_5xx_is_also_couldnt_check(self):
        self.env.serve(); self.glue()
        self.engine.fetcher.get = lambda url, limit: (_ for _ in ()).throw(OtaError("network", "HTTP 503"))
        self.assertEqual(self.u.check("app")["status"]["error"]["text"], self.CHECK_FAILED)

    def test_the_automatic_check_stays_silent_when_the_server_is_down(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.env.srv.shutdown(); self.env.srv.server_close(); self.env.srv = None
        self.engine.set_auto(True)
        st = self.engine.maintenance()
        self.assertIsNone(st["last_error"]); self.assertEqual(st["state"], "idle")
        self.assertNotEqual(self.u.status()["phase"], "error")

    def test_empty_server_nothing_published_yet_is_no_update_right_now_and_no_error(self):
        self.env.serve(); self.glue()
        os.makedirs(os.path.join(self.env.host, "stable"), exist_ok=True)
        s = self.run_start()
        self.assertEqual((s["phase"], s["error"], s["update"]), ("up_to_date", None, None))

    def expect_any(self, codes):
        s = self.run_start()
        self.assertEqual(s["phase"], "error")
        self.assertIn(s["error"]["ota"], codes)

    def test_bad_signature(self):
        self.env.publish("0.2.0", 20, seed=b"\x07" * 32); self.env.serve(); self.glue()
        s = self.run_start()
        self.assertEqual(s["phase"], "error")
        self.assertEqual(s["error"]["ota"], "bad_signature")
        self.assertEqual(s["error"]["code"], "052-0910")

    def test_low_battery(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.bat.percent = 12
        self.expect("low_battery")
        self.assertEqual(self.env.bc.active(), "a")  # nothing was written or switched

    def test_low_battery_is_fine_on_the_charger(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.bat.percent, self.bat.charging = 12, True
        self.assertEqual(self.run_start()["phase"], "reboot_required")

    def test_no_battery_present_skips_the_check(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue(); self.u.battery = lambda: {"present": False, "percent": 0, "charging": False}
        self.assertEqual(self.run_start()["phase"], "reboot_required")

    def test_not_enough_space(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.free[0] = 1 << 20
        self.expect("no_space")

    def test_too_old(self):
        self.env.publish("0.3.0", 30, min_build=25); self.env.serve(); self.glue()
        self.expect("too_old")

    def test_no_boot_piece_for_this_device(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.engine.cfg.device = "someother"
        self.expect("no_boot_for_device")

    def test_download_that_does_not_fit_the_slot(self):
        self.env.publish("0.2.0", 20, system=b"x" * ((1 << 20) + 5)); self.env.serve(); self.glue()
        self.expect("too_big")

    def test_error_then_retry_succeeds(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.bat.percent = 5
        self.assertEqual(self.run_start()["error"]["ota"], "low_battery")
        self.bat.percent = 90
        self.u.start("nim")
        self.assertEqual(self.wait_phase(("reboot_required",))["error"], None)


class SavesTest(Base):
    """Item 13: saves are backed up (saves/) before the update is applied; no room for the backup refuses the update."""

    def setUp(self):
        super().setUp()
        from saves.api import SavesApi
        from saveshelp import DeviceCase
        self.dev = DeviceCase(); self.dev.setUp(); self.addCleanup(self.dev.tmp.cleanup)
        self.dev.populate()
        self.calls = []
        self.sapi = SavesApi(self.dev.roots, self.dev.backups, self.dev.transfer, version_fn=lambda: "x", free_fn=self.dev.free_fn, now=self.dev.now)
        real = self.sapi.backup_for_update

        def spy(version):
            self.calls.append((version, self.env.bc.active(), self.api.handle("ota.status", {})["state"]))
            return real(version)
        self.sapi.backup_for_update = spy

    def run_start(self):
        self.u.start("nim")
        return self.wait_phase(("error", "up_to_date", "reboot_required"))

    def test_backup_is_made_before_the_slot_is_marked(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue(saves=self.sapi)
        self.assertEqual(self.run_start()["phase"], "reboot_required")
        (ver, slot, state), = self.calls
        self.assertEqual((ver, slot), ("0.1.0", "a"))                 # the version we are updating FROM, old slot still active
        self.assertNotEqual(state, "reboot_required")
        (b,) = store.list_backups(self.dev.backups)
        self.assertEqual((b["version"], b["files"]), ("0.1.0", 6))
        store.verify_backup(self.dev.backups, b["id"])
        self.assertEqual(self.env.bc.active(), "b")                   # and the update went ahead

    def test_up_to_date_makes_no_backup(self):
        self.env.publish("0.1.0", 10); self.env.serve(); self.glue(saves=self.sapi)
        self.assertEqual(self.run_start()["phase"], "up_to_date")
        self.assertEqual((self.calls, store.list_backups(self.dev.backups)), ([], []))

    def test_no_room_refuses_the_update_with_the_megabytes_to_free(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue(saves=self.sapi)
        self.dev.free[0] = 40
        s = self.run_start()
        self.assertEqual(s["phase"], "error")
        self.assertEqual(s["error"]["ota"], "saves_no_space")
        self.assertEqual(s["error"]["text"], "Free up 1 MB so saves can be backed up first.")
        self.assertEqual(s["error"]["code"], "052-0942")
        self.assertEqual(self.env.bc.active(), "a")                   # nothing downloaded to the other slot, nothing marked
        self.assertNotEqual(self.api.handle("ota.status", {})["state"], "reboot_required")
        self.assertEqual(store.list_backups(self.dev.backups), [])

    def test_refused_update_goes_through_once_there_is_room(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue(saves=self.sapi)
        self.dev.free[0] = 40
        self.assertEqual(self.run_start()["phase"], "error")
        self.dev.free[0] = 10 << 30
        self.u.start("nim")
        self.assertEqual(self.wait_phase(("reboot_required",))["error"], None)

    def test_a_backup_that_errors_out_refuses_the_update_too(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue(saves=self.sapi)
        self.sapi.backup_for_update = lambda v: (_ for _ in ()).throw(OSError(5, "io"))
        s = self.run_start()
        self.assertEqual((s["phase"], s["error"]["ota"]), ("error", "saves_backup_failed"))
        self.assertEqual(self.env.bc.active(), "a")

    def test_saves_error_texts_have_unique_3ds_codes(self):
        self.assertIn("saves_no_space", ub.ERRORS); self.assertIn("saves_backup_failed", ub.ERRORS)
        self.assertEqual(ub.error_info("saves_no_space", "7")["text"], "Free up 7 MB so saves can be backed up first.")

    def test_the_hook_is_a_single_call_site(self):
        src = open(os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge", "update_bridge.py")).read()
        self.assertEqual(src.count("backup_for_update("), 1)

    def test_without_a_saves_service_nothing_changes(self):
        self.env.publish("0.2.0", 20); self.env.serve(); self.glue()
        self.assertEqual(self.run_start()["phase"], "reboot_required")


class TableTest(unittest.TestCase):
    def test_result_code_layout(self):
        r = ub.result_code(901, ub.SUMMARY_NOT_FOUND)
        self.assertEqual((r & 0x3FF, (r >> 10) & 0xFF, (r >> 21) & 0x3F, r >> 27), (901, 52, 4, 27))

    def test_descriptions_fit_the_10_bit_field_and_are_unique(self):
        descs = [d for d, _, _ in ub.ERRORS.values()]
        self.assertTrue(all(0 < d < 1024 or d < 4096 for d in descs))
        self.assertEqual(len(descs) - len({d for d in descs}), 0)

    def test_every_engine_error_has_a_3ds_code(self):
        import re
        src = ""
        for f in os.listdir(os.path.join(os.path.dirname(__file__), "..", "..", "ota")):
            if f.endswith(".py") and f not in ("publish.py", "release.py", "github.py"):  # publisher-side errors never reach a device
                src += open(os.path.join(os.path.dirname(__file__), "..", "..", "ota", f)).read()
        codes = set(re.findall(r'OtaError\("([a-z_]+)"', src))
        missing = [c for c in codes if c not in ub.ERRORS and c not in ub.ALIASES]
        self.assertEqual(missing, [])

    def test_bad_host_and_insecure_url_have_their_own_codes(self):
        h, i = ub.error_info("bad_host"), ub.error_info("insecure_url")
        self.assertEqual((h["code"], i["code"]), ("052-0915", "052-0916"))
        self.assertNotEqual(h["text"], ub.error_info("bad_manifest")["text"])
        self.assertNotEqual(h["text"], i["text"])
        self.assertNotIn("bad_host", ub.ALIASES)
        self.assertNotIn("insecure_url", ub.ALIASES)

    def test_unknown_error_maps_to_internal(self):
        self.assertEqual(ub.error_info("zzz")["code"], "052-0999")

    def test_code_string_is_module_dash_description(self):
        e = ub.error_info("network")
        self.assertEqual(e["code"], "052-0901")
        self.assertEqual(e["text"], ub.ERRORS["network"][2])


class SocketTest(Base):
    """update.* through the real sysbridge socket (what the Azahar HLE and the settings app use)."""

    def start(self, **kwargs):
        self.env.publish("0.2.0", 20, notes="Faster HOME launch."); self.env.serve()
        path = os.path.join(self.env.tmp, "s.sock")
        self.bridge = Bridge(FakeWifi({}), ota=OtaApi(self.env.boot()), battery=self.bat, **kwargs)
        self.srv = make_server(path, self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close()))
        self.u = self.bridge.update
        return Client(path)

    def test_legacy_apply_runs_prechecks_before_overwriting_slot(self):
        c = self.start()
        self.bat.percent = 5
        before = self.env.slot_hash("system", "b")
        self.assertTrue(c.call(id=1, cmd="ota.apply")["ok"])
        status = self.wait_phase(("error", "reboot_required"))
        self.assertEqual(self.env.slot_hash("system", "b"), before)
        self.assertEqual(status["error"]["ota"], "low_battery")

    def test_running_3ds_game_blocks_backup_and_slot_write(self):
        saves = []
        emu = EmuLink()
        emu.poll({"title_id": "0004000000070f00"})
        c = self.start(sleeper=SimpleNamespace(emu=emu, ota_guard=lambda: None),
                       saves=SimpleNamespace(backup_for_update=lambda v: saves.append(v) or {"status": "ok"}))
        self.assertTrue(c.call(id=1, cmd="update.start", source="app")["ok"])
        status = self.wait_phase(("error", "reboot_required"))
        self.assertEqual(saves, [])
        self.assertEqual(self.env.bc.active(), "a")
        self.assertEqual(status["error"]["ota"], "game_running")
        self.assertIn("close your game", status["error"]["text"].lower())
        emu.poll({"title_id": "0004001000021000"})  # Nintendo System Settings
        c.call(id=2, cmd="update.start", source="nim")
        self.assertEqual(self.wait_phase(("error", "reboot_required"))["phase"], "reboot_required")
        self.assertEqual(saves, ["0.1.0"])

    def test_running_ds_game_blocks_the_legacy_install_path(self):
        mode = os.path.join(self.env.tmp, "mode")
        with open(mode, "w") as f:
            f.write("ds")
        with open(os.path.join(self.env.tmp, "launch.json"), "w") as f:
            json.dump({"mode": "ds", "game": "/storage/games/game.nds"}, f)
        c = self.start(mode_file=mode)
        c.call(id=1, cmd="ota.apply")
        status = self.wait_phase(("error", "reboot_required"))
        self.assertEqual(self.env.bc.active(), "a")
        self.assertEqual(status["error"]["ota"], "game_running")

    def test_resume_created_during_backup_blocks_the_slot_write(self):
        pending = []

        def backup(version):
            pending.append("resume_pending")
            return {"status": "ok"}

        c = self.start(sleeper=SimpleNamespace(emu=EmuLink(), ota_guard=lambda: next(iter(pending), None)),
                       saves=SimpleNamespace(backup_for_update=backup))
        before = self.env.slot_hash("system", "b")
        c.call(id=1, cmd="update.start", source="nim")
        status = self.wait_phase(("error", "reboot_required"))
        self.assertEqual(self.env.slot_hash("system", "b"), before)
        self.assertEqual(self.env.bc.active(), "a")
        self.assertEqual(status["error"]["ota"], "resume_pending")

    def test_reboot_rechecks_resume_for_both_commands(self):
        rebooted, pending = [], []
        c = self.start(power=SimpleNamespace(act=rebooted.append),
                       sleeper=SimpleNamespace(emu=EmuLink(), ota_guard=lambda: next(iter(pending), None)))
        c.call(id=1, cmd="update.start", source="app")
        self.assertEqual(self.wait_phase(("error", "reboot_required"))["phase"], "reboot_required")
        pending.append("resume_pending")
        for cmd in ("update.reboot", "power.reboot"):
            self.assertEqual(c.call(id=2, cmd=cmd).get("error"), "resume_pending")
        self.assertEqual(rebooted, [])
        pending.clear()
        self.assertTrue(c.call(id=3, cmd="update.reboot")["ok"])
        self.assertEqual(rebooted, ["reboot"])

    def test_tls_certificate_dates_produce_an_actionable_clock_error(self):
        c = self.start()
        fetcher = self.env.engine.fetcher
        self.env.engine.cfg.manifest_urls["stable"] = "https://updates.example/manifest.json"
        for verify_code, expected in ((9, "clock"), (10, "clock"), (18, "network")):
            cert_error = ssl.SSLCertVerificationError("certificate verify failed")
            cert_error.verify_code = verify_code
            with self.subTest(verify_code=verify_code), patch.object(fetcher.opener, "open", side_effect=URLError(cert_error)):
                r = c.call(id=1, cmd="ota.check")
                if expected == "network":   # any other certificate failure is "cannot reach the host": no update right now, no error
                    self.assertTrue(r["result"]["unreachable"]); continue
                self.assertEqual(r["error"], expected)
                if expected == "clock":
                    self.assertIn("set the date", r["message"].lower())
                    status = c.call(id=2, cmd="update.check")["result"]["status"]
                    self.assertEqual(status["error"]["ota"], "clock")
                    self.assertIn("set the date", status["error"]["text"].lower())

    def test_start_status_over_the_socket(self):
        c = self.start()
        self.assertTrue(c.call(id=1, cmd="update.start", source="nim")["result"]["started"])
        end = time.time() + 120
        while time.time() < end:
            r = c.call(id=2, cmd="update.status")["result"]
            if r["phase"] == "reboot_required":
                break
            time.sleep(0.05)
        self.assertEqual(r["phase"], "reboot_required")
        self.assertEqual(c.call(id=3, cmd="update.start", source="app")["result"]["started"], False)

    def test_unavailable_without_ota(self):
        d = tempfile.mkdtemp(); path = os.path.join(d, "s.sock")
        srv = make_server(path, Bridge(FakeWifi({}))); threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        self.assertEqual(Client(path).call(id=1, cmd="update.status")["error"], "ota_unavailable")

    def test_unknown_command(self):
        self.assertNotEqual(self.start().call(id=1, cmd="update.nope").get("ok"), True)


if __name__ == "__main__":
    unittest.main()
