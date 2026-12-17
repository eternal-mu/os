"""Hybrid sleep policy (sysbridge/sleep.py): thresholds, marker lifecycle, state-file safety, boot-time resume, OTA refusal.
Run: python3 -m unittest discover -s sysbridge/tests"""
import os, sys, tempfile, threading, time, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..")); sys.path.insert(0, os.path.join(HERE, "..", "..")); sys.path.insert(0, os.path.join(HERE, "..", "..", "tests", "unit"))
import sleep as S  # noqa: E402
from hw import FakeBattery  # noqa: E402
from store import Store  # noqa: E402


class World:
    """A fake machine: a clock, an RTC alarm file, and a power controller whose suspend plays a script of wake events.
    script entry: ("alarm",) the RTC fires | ("user", seconds) a person wakes it after that long | ("hang",) suspend never happens."""

    def __init__(self, d, script=()):
        self.t, self.suspends, self.acts, self.script = 1_000_000.0, 0, [], list(script)
        self.rtc_path = os.path.join(d, "wakealarm"); open(self.rtc_path, "w").write("")
        self.rtc = S.Rtc(self.rtc_path)

    def clock(self):
        return self.t

    def act(self, what):
        self.acts.append(what)
        if what != "suspend":
            return
        ev = self.script.pop(0) if self.script else ("hang",)
        if ev[0] == "hang":
            return
        alarm = int(open(self.rtc_path).read() or 0)
        if ev[0] == "alarm":
            assert alarm, "alarm wake but no alarm armed"
            self.t = max(self.t, alarm); open(self.rtc_path, "w").write("")  # an alarm that fired reads back empty
        else:
            self.t += ev[1]
        self.suspends += 1

    def count(self):
        return self.suspends

    def wait(self, s):
        self.t += s  # the polling loops advance fake time


class Emu:
    """The emulator end of EmuLink: polls like Azahar and answers save/load."""

    def __init__(self, link, save_ok=True, load_ok=True, session="s1", title="0004000000070f00"):
        self.link, self.save_ok, self.load_ok, self.session, self.title, self.seen = link, save_ok, load_ok, session, title, []
        self.stop = False
        self.th = threading.Thread(target=self.run, daemon=True); self.th.start()

    def run(self):
        while not self.stop:
            w = self.link.poll({"session": self.session, "title_id": self.title, "boot_file": "/x/home.app"}).get("want")
            if w:
                self.seen.append(w)
                if w["op"] == "save":
                    self.link.ack(w["seq"], self.save_ok, title_id=self.title, boot_file="/x/home.app", state="/x/state.cst")
                elif w["op"] == "load":
                    self.link.ack(w["seq"], self.load_ok, **({} if self.load_ok else {"error": "bad_state"}))
            time.sleep(0.005)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.store = Store(self.d + "/st.json")
        self.world = World(self.d); self.marker = S.Marker(self.d + "/resume-pending")
        self.link = S.EmuLink(); self.bat = FakeBattery(80, False); self.runs = []
        self.emus = []
        self.synced = 0

    def tearDown(self):
        for e in self.emus:
            e.stop = True

    def emu(self, **kw):
        e = Emu(self.link, **kw); self.emus.append(e); time.sleep(0.05); return e

    def sleeper(self, script=()):
        self.world.script = list(script)
        return S.Sleeper(self.store, self.bat, self.world, self.link, self.marker, rtc=self.world.rtc, clock=self.world.clock,
                         wait=self.world.wait, count=self.world.count, sync=lambda: None,
                         runner=lambda argv, **kw: self.runs.append(argv), spawn=lambda f: f())


class PolicyTest(Base):
    def test_deep_reason_thresholds(self):
        s = self.sleeper(); st = lambda p, c=False, present=True: {"percent": p, "charging": c, "present": present}
        H = 3600
        self.assertIsNone(s.deep_reason(2 * H, st(80)))
        self.assertEqual(s.deep_reason(3 * H, st(80)), "timer")
        self.assertEqual(s.deep_reason(1, st(10)), "battery")           # at the threshold
        self.assertIsNone(s.deep_reason(1, st(11)))
        self.assertIsNone(s.deep_reason(1, st(5, c=True)))              # charging: battery never triggers
        self.assertIsNone(s.deep_reason(1, st(5, present=False)))       # no battery (VM): never
        self.store.set("sleep.deep_after_h", 0); self.store.set("sleep.deep_on_battery_pct", 0)
        self.assertIsNone(s.deep_reason(99 * H, st(1)))                 # 0 = never, both
        self.store.set("sleep.deep_after_h", 1)
        self.assertEqual(s.deep_reason(H, st(80)), "timer")
        self.assertEqual(s.deep_reason(30, st(80), after_s=30), "timer")  # override

    def test_defaults_and_ranges(self):
        self.assertEqual((self.store.get("sleep.deep_after_h"), self.store.get("sleep.deep_on_battery_pct")), (3, 10))
        for k, v in (("sleep.deep_after_h", 73), ("sleep.deep_on_battery_pct", 51), ("sleep.deep_after_h", -1)):
            with self.assertRaises(ValueError):
                self.store.set(k, v)


class CycleTest(Base):
    def test_user_wake_stays_up_and_clears_alarm(self):
        s = self.sleeper([("user", 60)]); self.assertTrue(s.sleep())
        self.assertEqual((self.world.acts, s.state), (["suspend"], "awake"))
        self.assertEqual(open(self.world.rtc_path).read(), "0")  # alarm cancelled
        self.assertFalse(self.marker.pending())

    def test_alarm_armed_for_min_of_poll_and_deep_after(self):
        rec = []
        for after, want in ((600, 600), (7200, S.POLL_S)):
            s = self.sleeper([("user", 1)]); s.rtc = type("R", (), {"arm": lambda _, e: rec.append(e), "clear": lambda _: None, "fired": lambda *_: False})()
            self.world.t = 1_000_000.0; s.sleep(deep_after_s=after); self.assertEqual(rec[-1] - 1_000_000, want)

    def test_timer_wake_saves_marks_and_powers_off(self):
        self.emu(); s = self.sleeper([("alarm",)]); s.sleep(deep_after_s=600)
        self.assertEqual(self.world.acts, ["suspend", "poweroff"])
        m = self.marker.read()
        self.assertEqual((m["slot"], m["title_id"], m["reason"], m["state"]), (99, "0004000000070f00", "timer", "/x/state.cst"))
        self.assertEqual(s.state, "off")

    def test_battery_checked_on_quiet_wake(self):
        self.emu(); self.bat.percent = 9
        s = self.sleeper([("alarm",)]); s.sleep()                      # default 3 h, poll alarm at 15 min
        self.assertEqual(self.marker.read()["reason"], "battery"); self.assertEqual(self.world.acts[-1], "poweroff")
        self.assertLess(self.world.t - 1_000_000, 3600)               # woke at the poll, not at 3 h

    def test_quiet_wake_with_battery_ok_goes_back_to_sleep(self):
        self.emu(); s = self.sleeper([("alarm",), ("alarm",), ("user", 5)]); s.sleep()
        self.assertEqual(self.world.acts, ["suspend"] * 3); self.assertFalse(self.marker.pending()); self.assertEqual(s.state, "awake")

    def test_long_sleep_reaches_deep_after_polls(self):
        self.emu(); s = self.sleeper([("alarm",)] * 12); s.sleep()     # 15-min polls, 3 h = the 12th
        self.assertEqual(self.world.acts.count("suspend"), 12); self.assertEqual(self.marker.read()["reason"], "timer")

    def test_charging_ignores_battery_but_not_timer(self):
        self.emu(); self.bat.percent, self.bat.charging = 2, True
        s = self.sleeper([("alarm",)] * 12); s.sleep()
        self.assertEqual(self.world.acts.count("suspend"), 12)

    def test_never_settings_arm_no_alarm(self):
        self.store.set("sleep.deep_after_h", 0); self.store.set("sleep.deep_on_battery_pct", 0)
        s = self.sleeper([("user", 5)]); s.sleep()
        self.assertEqual(open(self.world.rtc_path).read(), "0"); self.assertEqual(s.state, "awake")

    def test_panels_dark_on_quiet_wake_lit_on_user_wake(self):
        calls = []; bl = type("B", (), {"panel": lambda _, on: calls.append(on)})()
        self.emu(); s = self.sleeper([("alarm",), ("user", 1)]); s.backlight = bl; s.sleep()
        self.assertEqual(calls, [False, True])

    def test_suspend_that_never_happens_returns_awake(self):
        s = self.sleeper([("hang",)]); s.sleep(); self.assertEqual(s.state, "awake"); self.assertNotIn("poweroff", self.world.acts)

    def test_second_sleep_while_asleep_ignored(self):
        s = self.sleeper(); s.state = "sleeping"; self.assertFalse(s.sleep())

    def test_failed_timer_save_stays_up_no_marker(self):
        self.emu(save_ok=False); s = self.sleeper([("alarm",), ("user", 1)]); s.sleep(deep_after_s=600)
        self.assertNotIn("poweroff", self.world.acts); self.assertFalse(self.marker.pending())

    def test_failed_battery_save_still_powers_off_without_marker(self):
        self.emu(save_ok=False); self.bat.percent = 5
        s = self.sleeper([("alarm",)]); s.sleep()
        self.assertEqual(self.world.acts[-1], "poweroff"); self.assertFalse(self.marker.pending())

    def test_no_emulator_nothing_to_save(self):
        self.bat.percent = 5; s = self.sleeper([("alarm",)]); s.sleep()
        self.assertEqual(self.world.acts[-1], "poweroff"); self.assertFalse(self.marker.pending())

    def test_marker_written_after_save_before_poweroff(self):
        order = []
        self.emu(); s = self.sleeper([("alarm",)])
        orig_act, orig_write = self.world.act, self.marker.write
        self.world.act = lambda w: (order.append(w), orig_act(w))
        self.marker.write = lambda **kw: (order.append("marker"), orig_write(**kw))
        s.sleep(deep_after_s=600)
        self.assertEqual(order, ["suspend", "marker", "poweroff"])


class HardcoreTest(Base):
    """A hardcore RetroArch session (launch.json engine+hardcore) keeps no sleep state: loading one would drop hardcore, and nothing may save over the run."""
    def sleeper_hc(self, hc):
        s = self.sleeper()
        s.hardcore = lambda: hc
        return s

    def test_low_battery_off_asks_no_state_and_writes_no_resume_marker_in_hardcore(self):
        e = self.emu(); s = self.sleeper_hc(True); self.bat.percent = 3
        self.assertTrue(s.deep_off("battery"))
        self.assertEqual(e.seen, []); self.assertIsNone(self.marker.read()); self.assertEqual(self.world.acts[-1], "poweroff")

    def test_a_timer_deep_sleep_stays_up_in_hardcore_instead_of_losing_the_run(self):
        e = self.emu(); s = self.sleeper_hc(True)
        self.assertFalse(s.deep_off("timer"))
        self.assertEqual(e.seen, []); self.assertNotIn("poweroff", self.world.acts)

    def test_softcore_still_saves_a_state(self):
        e = self.emu(); s = self.sleeper_hc(False)
        self.assertTrue(s.deep_off("battery"))
        self.assertEqual([w["op"] for w in e.seen], ["save"]); self.assertEqual(self.marker.read()["reason"], "battery")


class CriticalTest(Base):
    def test_grace_then_save_and_off(self):
        self.emu(); s = self.sleeper(); self.bat.percent = 3
        self.assertFalse(s.check_critical())                 # first sight: HOME's low-battery warning shows first
        self.world.t += S.LOWBATT_GRACE_S - 1; self.assertFalse(s.check_critical())
        self.world.t += 2; self.assertTrue(s.check_critical())
        self.assertEqual((self.marker.read()["reason"], self.world.acts[-1]), ("critical", "poweroff"))

    def test_plugged_in_or_recovered_resets(self):
        self.emu(); s = self.sleeper(); self.bat.percent = 2; s.check_critical()
        self.bat.charging = True; self.world.t += 100; self.assertFalse(s.check_critical()); self.assertIsNone(s.lowbatt_since)
        self.bat.charging = False; self.assertFalse(s.check_critical())   # grace restarts
        self.assertNotIn("poweroff", self.world.acts)

    def test_above_critical_never(self):
        s = self.sleeper(); self.bat.percent = 4
        for _ in range(5):
            self.world.t += 60; self.assertFalse(s.check_critical())


class MarkerTest(Base):
    def test_lifecycle(self):
        self.assertFalse(self.marker.pending())
        self.marker.write(title_id="T", slot=99, ts=1); self.assertTrue(self.marker.pending())
        self.assertEqual(self.marker.read()["title_id"], "T"); self.assertEqual(oct(os.stat(self.marker.path).st_mode & 0o777), "0o644")
        self.marker.clear(); self.marker.clear(); self.assertFalse(self.marker.pending())

    def test_corrupt_marker_moved_aside_not_blocking(self):
        open(self.marker.path, "w").write("{not json")
        self.assertFalse(self.marker.pending()); self.assertTrue(os.path.exists(self.marker.path + ".bad")); self.assertFalse(os.path.exists(self.marker.path))

    def test_fail_keeps_state_file(self):
        st = self.d + "/state.cst"; open(st, "w").write("state")
        self.marker.write(title_id="T", slot=99, state=st)
        self.marker.fail("bad_state", self.marker.read())
        self.assertTrue(os.path.exists(st)); self.assertEqual(open(st).read(), "state")
        self.assertFalse(self.marker.pending()); self.assertEqual(self.marker.last_failure()["error"], "bad_state")


class BootTest(Base):
    def test_no_marker_no_load(self):
        s = self.sleeper(); self.assertFalse(s.on_boot()); self.assertIsNone(self.link.poll({"session": "a"}).get("want"))

    def test_load_success_clears_marker_only_after_ack(self):
        st = self.d + "/state.cst"; open(st, "w").write("x")
        self.marker.write(title_id="T", slot=99, state=st, boot_file="/x/home.app", ts=1)
        s = self.sleeper(); self.assertTrue(s.on_boot())
        self.assertTrue(self.marker.pending())                                  # not cleared by merely queueing
        w = self.link.poll({"session": "a"})["want"]
        self.assertEqual((w["op"], w["slot"], w["title_id"]), ("load", 99, "T")); self.assertTrue(self.marker.pending())  # nor by delivery
        self.link.ack(w["seq"], True)
        self.assertFalse(self.marker.pending()); self.assertIsNone(self.marker.last_failure()); self.assertTrue(os.path.exists(st))

    def test_load_failure_keeps_state_goes_home(self):
        st = self.d + "/state.cst"; open(st, "w").write("x")
        self.marker.write(title_id="T", slot=99, state=st, boot_file="/games/example.app", ts=1)
        s = self.sleeper(); s.on_boot(); w = self.link.poll({"session": "a"})["want"]
        self.link.ack(w["seq"], False, error="bad_state")
        self.assertTrue(os.path.exists(st)); self.assertFalse(self.marker.pending())
        self.assertEqual(self.marker.last_failure()["error"], "bad_state")
        self.assertEqual(self.runs, [["systemctl", "restart", "--no-block", "kiosk.service"]])  # booted into a title: back to HOME

    def test_failure_when_booted_to_home_needs_no_restart(self):
        self.marker.write(title_id="T", slot=99, boot_file=S.HOME_APP, ts=1)
        s = self.sleeper(); s.on_boot(); self.link.ack(self.link.poll({"session": "a"})["want"]["seq"], False)
        self.assertEqual(self.runs, []); self.assertFalse(self.marker.pending())

    def test_dirty_failure_restarts_the_emulator_even_on_home(self):
        # the load had started (throw while deserialising, frozen after it): the running machine is in an unknown state
        st = self.d + "/state.cst"; open(st, "w").write("x")
        self.marker.write(title_id="T", slot=99, state=st, boot_file=S.HOME_APP, ts=1)
        s = self.sleeper(); s.on_boot(); self.link.ack(self.link.poll({"session": "a"})["want"]["seq"], False, error="load_failed", dirty=True)
        self.assertEqual(self.runs, [["systemctl", "restart", "--no-block", "kiosk.service"]])
        self.assertTrue(os.path.exists(st)); self.assertEqual(self.marker.last_failure()["error"], "load_failed")

    def test_missing_state_file_fails_without_asking_the_emulator(self):
        self.marker.write(title_id="T", slot=99, state=self.d + "/gone.cst", ts=1)
        s = self.sleeper(); self.assertFalse(s.on_boot())
        self.assertFalse(self.marker.pending()); self.assertEqual(self.marker.last_failure()["error"], "state_missing")

    def test_request_redelivered_to_a_restarted_emulator_and_given_up_after_three(self):
        st = self.d + "/state.cst"; open(st, "w").write("x")
        self.marker.write(title_id="T", slot=99, state=st, ts=1)
        s = self.sleeper(); s.on_boot()
        self.assertIsNotNone(self.link.poll({"session": "a"}).get("want"))
        self.assertEqual(self.link.poll({"session": "a"}).get("want", {}).get("op"), "load")  # same session keeps seeing it until acked
        for ses in ("b", "c"):
            self.assertIsNotNone(self.link.poll({"session": ses}).get("want")); self.assertTrue(self.marker.pending())
        self.link.poll({"session": "d"})                                   # fourth start without an ack: stop trying (callback runs on a thread)
        for _ in range(1200):
            if not self.marker.pending(): break
            time.sleep(0.05)
        self.assertFalse(self.marker.pending()); self.assertEqual(self.marker.last_failure()["error"], "no_ack"); self.assertTrue(os.path.exists(st))

    def test_end_to_end_with_emulator(self):
        self.emu(); s = self.sleeper([("alarm",)]); s.sleep(deep_after_s=600)          # session 1: save + off
        st = self.d + "/state.cst"; open(st, "w").write("x")
        m = self.marker.read()
        self.link = S.EmuLink(); self.marker.write(title_id=m["title_id"], slot=m["slot"], state=st, boot_file=m["boot_file"], ts=1)
        s2 = S.Sleeper(self.store, self.bat, self.world, self.link, self.marker, rtc=self.world.rtc, clock=self.world.clock, wait=self.world.wait, sync=lambda: None)
        e = Emu(self.link); self.emus.append(e); s2.on_boot()           # session 2: boots, loads
        end = time.monotonic() + 60
        while not e.seen and time.monotonic() < end: time.sleep(0.02)
        self.assertEqual([w["op"] for w in e.seen], ["load"]); self.assertFalse(self.marker.pending())


class OtaGuardTest(Base):
    def test_guard_follows_marker(self):
        s = self.sleeper(); self.assertIsNone(s.ota_guard())
        self.marker.write(title_id="T", slot=99, ts=1); self.assertEqual(s.ota_guard(), "resume_pending")
        self.marker.clear(); self.assertIsNone(s.ota_guard())

    def test_engine_refuses_switch_and_rollback_while_pending(self):
        from otahelp import Env
        from ota.errors import OtaError
        env = Env(); self.addCleanup(env.close)
        env.publish("0.2.0", 20); env.serve(); e = env.boot()
        e.check(); e.stage()
        s = self.sleeper(); e.guard = s.ota_guard
        self.marker.write(title_id="T", slot=99, ts=1)
        for fn in (e.switch, e.rollback, e.apply):
            with self.assertRaises(OtaError) as c:
                fn()
            self.assertEqual(c.exception.code, "resume_pending")
        self.assertEqual(env.bc.active(), "a")                           # nothing switched
        self.marker.clear(); self.assertTrue(e.switch()["reboot_required"])


class ApiTest(Base):
    def setUp(self):
        super().setUp()
        from backends import FakeWifi
        from sysbridge import Bridge, make_server
        from test_sysbridge import Client
        self.s = self.sleeper([("user", 3)])
        self.path = self.d + "/s.sock"
        self.srv = make_server(self.path, Bridge(FakeWifi({}), battery=self.bat, store=self.store, power=self.world, sleeper=self.s))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start(); self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close(); super().tearDown()

    def test_power_sleep_runs_the_policy(self):
        self.assertTrue(self.c.call(id=1, cmd="power.sleep", deep_after_s=600)["ok"])
        self.assertEqual(self.world.acts, ["suspend"])
        r = self.c.call(id=2, cmd="sleep.status")["result"]
        self.assertEqual((r["state"], r["resume_pending"], r["deep_after_h"]), ("awake", False, 3))
        self.assertEqual(self.c.call(id=3, cmd="power.sleep", deep_after_s=-1)["error"], "bad_value")

    def test_poll_ack_round_trip_over_the_socket(self):
        self.marker.write(title_id="T", slot=99, ts=1); self.s.on_boot()
        w = self.c.call(id=1, cmd="app.poll", session="x", title_id="T")["result"]["want"]
        self.assertEqual(w["op"], "load")
        self.assertTrue(self.c.call(id=2, cmd="app.ack", seq=w["seq"], ok=True)["result"]["matched"])
        self.assertFalse(self.marker.pending())
        self.assertEqual(self.c.call(id=3, cmd="app.poll", session="x")["result"], {})

    def test_dirty_flag_survives_the_socket(self):
        self.marker.write(title_id="T", slot=99, boot_file=S.HOME_APP, ts=1); self.s.on_boot()
        w = self.c.call(id=1, cmd="app.poll", session="x", title_id="T")["result"]["want"]
        self.c.call(id=2, cmd="app.ack", seq=w["seq"], ok=False, error="load_failed", dirty=True)
        self.assertEqual(self.marker.last_failure()["error"], "load_failed")
        self.assertIn(["systemctl", "restart", "--no-block", "kiosk.service"], self.runs)

    def test_hello_lists_sleep_settings(self):
        self.assertIn("sleep.deep_after_h", self.c.call(id=1, cmd="hello")["result"]["settings"])


if __name__ == "__main__":
    unittest.main()
