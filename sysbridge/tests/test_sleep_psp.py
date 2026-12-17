"""Deep sleep with a PSP title running (docs/sleep.md "PSP home side"): the PPSSPP patch (ppsspp/eternalos/sleep.h) speaks the same app.poll/app.ack as melonDS and
Azahar, so sysbridge/sleep.py needs no PSP code. These tests pin the contract the PSP side relies on: the marker carries the title's games-folder path and the state
file, the load request reaches the PSP home with slot 99, an ok ack clears the marker, and every failure keeps the state file and sends the home back to the XMB.
Run: python3 -m unittest discover -s sysbridge/tests"""
import os, sys, threading, time, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_sleep as T  # noqa: E402  (puts sysbridge/ on the path)
import sleep as S  # noqa: E402

GAME, TITLE = "/storage/eternalos/games/PSP/hb.pbp", "EOSHB0001_1.00"


class PspEmu:
    """What the PSP home sends: polls with the title's id and path, answers save with the state path it wrote, load with ok or an error."""

    def __init__(self, link, state, session="p1", at_xmb=False, save_error=None, load_error=None):
        self.link, self.state, self.session, self.at_xmb, self.save_error, self.load_error = link, state, session, at_xmb, save_error, load_error
        self.seen, self.stop = [], False
        self.th = threading.Thread(target=self.run, daemon=True); self.th.start()

    def run(self):
        while not self.stop:
            info = {"session": self.session} if self.at_xmb else {"session": self.session, "title_id": TITLE, "boot_file": GAME}
            w = self.link.poll(info).get("want")
            if w:
                self.seen.append(w)
                if w["op"] == "save":
                    if self.save_error:
                        self.link.ack(w["seq"], False, error=self.save_error)
                    else:
                        open(self.state, "w").write("S" * 100)
                        self.link.ack(w["seq"], True, title_id=TITLE, boot_file=GAME, state=self.state)
                elif w["op"] == "load":
                    self.link.ack(w["seq"], self.load_error is None, **({"error": self.load_error, "dirty": True} if self.load_error else {"title_id": TITLE, "boot_file": GAME, "state": self.state}))
            time.sleep(0.005)


class PspTest(T.Base):
    def psp(self, **kw):
        self.state = self.d + "/EOSHB0001_1.00_99.ppst"
        e = PspEmu(self.link, self.state, **kw); self.emus.append(e); time.sleep(0.05); return e

    def test_deep_sleep_with_a_title_writes_a_marker_naming_the_games_path_and_the_state(self):
        self.psp(); s = self.sleeper([("alarm",)]); s.sleep(deep_after_s=600)
        self.assertEqual(self.world.acts, ["suspend", "poweroff"])
        m = self.marker.read()
        self.assertEqual((m["slot"], m["title_id"], m["boot_file"], m["state"], m["reason"]), (99, TITLE, GAME, self.state, "timer"))
        self.assertTrue(os.path.exists(self.state))

    def test_the_home_at_the_xmb_that_stopped_polling_powers_off_without_a_marker(self):
        e = self.psp(at_xmb=True); e.stop = True; time.sleep(0.05)
        self.link.last_poll = self.link.now() - 60          # no poll for a minute: not an emulator sysbridge can save
        s = self.sleeper([("alarm",)]); s.sleep(deep_after_s=600)
        self.assertEqual(self.world.acts, ["suspend", "poweroff"]); self.assertFalse(self.marker.pending())

    def test_a_timer_save_the_home_refuses_keeps_the_machine_up(self):
        e = self.psp(save_error="not_resumable"); s = self.sleeper([("alarm",), ("user", 1)]); s.sleep(deep_after_s=600)
        self.assertNotIn("poweroff", self.world.acts); self.assertFalse(self.marker.pending())
        self.assertEqual([w["slot"] for w in e.seen], [99])  # only the reserved slot is ever asked for

    def test_boot_asks_the_home_to_load_slot_99_for_the_same_title_and_clears_the_marker_on_ok(self):
        st = self.d + "/EOSHB0001_1.00_99.ppst"; open(st, "w").write("S" * 100)
        self.marker.write(title_id=TITLE, slot=99, state=st, boot_file=GAME, ts=1)
        s = self.sleeper(); self.assertTrue(s.on_boot())
        e = self.psp(at_xmb=True)                           # the home starts at the XMB and polls
        end = time.monotonic() + 20
        while not e.seen and time.monotonic() < end: time.sleep(0.02)
        w = e.seen[0]
        self.assertEqual((w["op"], w["slot"], w["title_id"], w["boot_file"]), ("load", 99, TITLE, GAME))
        end = time.monotonic() + 20
        while self.marker.pending() and time.monotonic() < end: time.sleep(0.02)
        self.assertFalse(self.marker.pending()); self.assertIsNone(self.marker.last_failure()); self.assertTrue(os.path.exists(st)); self.assertEqual(self.runs, [])

    def test_a_refused_load_keeps_the_state_and_sends_the_home_back_to_the_xmb(self):
        for err in ("wrong_title", "state_invalid", "bad_boot_file", "boot_timeout", "load_failed", "load_dead"):
            self.runs.clear(); self.link = S.EmuLink()
            st = self.d + "/EOSHB0001_1.00_99.ppst"; open(st, "w").write("S" * 100)
            self.marker.write(title_id=TITLE, slot=99, state=st, boot_file=GAME, ts=1)
            s = self.sleeper(); s.on_boot()
            w = self.link.poll({"session": "n" + err})["want"]
            self.link.ack(w["seq"], False, error=err, dirty=True)
            self.assertFalse(self.marker.pending(), err); self.assertEqual(self.marker.last_failure()["error"], err)
            self.assertTrue(os.path.exists(st), err)         # the state is never deleted, whatever the home said
            self.assertEqual(self.runs, [["systemctl", "restart", "--no-block", "kiosk.service"]], err)

    def test_a_state_that_is_gone_fails_before_the_home_is_asked(self):
        self.marker.write(title_id=TITLE, slot=99, state=self.d + "/gone.ppst", boot_file=GAME, ts=1)
        s = self.sleeper(); self.assertFalse(s.on_boot())
        self.assertEqual(self.marker.last_failure()["error"], "state_missing"); self.assertIsNone(self.link.poll({"session": "q"}).get("want"))

    def test_a_home_that_never_acks_is_given_up_after_three_starts(self):
        st = self.d + "/EOSHB0001_1.00_99.ppst"; open(st, "w").write("S" * 100)
        self.marker.write(title_id=TITLE, slot=99, state=st, boot_file=GAME, ts=1)
        s = self.sleeper(); s.on_boot()
        for ses in ("a", "b", "c"): self.assertEqual(self.link.poll({"session": ses})["want"]["op"], "load")
        self.link.poll({"session": "d"})
        end = time.monotonic() + 60
        while self.marker.pending() and time.monotonic() < end: time.sleep(0.05)
        self.assertEqual(self.marker.last_failure()["error"], "no_ack"); self.assertTrue(os.path.exists(st))


if __name__ == "__main__":
    unittest.main()
