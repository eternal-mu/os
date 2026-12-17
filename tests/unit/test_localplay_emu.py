"""Local wireless emulator hookups (docs/local-play.md section 5): melonDS over its control line, Azahar over the app.poll channel.
A fake control socket and a real EmuLink stand in for the emulators; no game, no Nintendo file."""
import os, socket, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(__file__))
import localplay as lp  # noqa: E402
import lpemu  # noqa: E402
from sleep import EmuLink  # noqa: E402


class FakeCtl:
    """A unix socket that answers one line with one JSON line, like melonds/eternalos/eternalos_hooks.cpp's control line."""
    def __init__(self, replies=None):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "ctl.sock")
        self.lines, self.replies = [], dict(replies or {})
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(self.path); self.srv.listen(4); self.srv.settimeout(0.1)
        self.stop = False
        self.t = threading.Thread(target=self.run, daemon=True); self.t.start()

    def run(self):
        while not self.stop:
            try: c, _ = self.srv.accept()
            except (socket.timeout, OSError): continue
            buf = b""
            while not buf.endswith(b"\n"):
                d = c.recv(256)
                if not d: break
                buf += d
            line = buf.decode().strip()
            self.lines.append(line)
            c.sendall((self.replies.get(line.split(" ")[0] + " " + (line.split(" ")[1] if " " in line else ""), '{"ok":true}') + "\n").encode())
            c.close()

    def close(self):
        self.stop = True; self.t.join(1); self.srv.close()
        for f in os.listdir(self.dir): os.unlink(os.path.join(self.dir, f))
        os.rmdir(self.dir)


class Melonds(unittest.TestCase):
    def setUp(self):
        self.c = FakeCtl(); self.addCleanup(self.c.close)
        self.l = lpemu.MelondsLink(path=lambda: self.c.path, nickname=lambda: "Ann", slots=4)

    def test_host_sends_the_lan_line_with_name_and_slots(self):
        self.assertTrue(self.l.start("host", None, 7064))
        self.assertEqual(self.c.lines, ["lan host Ann 4"])

    def test_join_sends_the_address_and_name(self):
        self.assertTrue(self.l.start("join", "10.0.0.7", 7064))
        self.assertEqual(self.c.lines, ["lan join 10.0.0.7 Ann"])

    def test_stop_leaves(self):
        self.l.stop()
        self.assertEqual(self.c.lines, ["lan leave"])

    def test_the_emulator_saying_no_is_a_failed_start(self):
        self.c.replies["lan host"] = '{"ok":false,"error":"start_failed"}'
        self.assertFalse(self.l.start("host", None, 7064))

    def test_no_emulator_is_a_failed_start_not_a_crash(self):
        l = lpemu.MelondsLink(path=lambda: "/nonexistent/ctl.sock", nickname=lambda: "Ann")
        self.assertFalse(l.start("host", None, 7064))
        l.stop()                                                                  # nothing to leave: quiet
        self.assertIsNone(l.probe())

    def test_a_bad_address_sends_nothing(self):
        for a in (None, "", "evil.example.com", "10.0.0.7; power off", "10.0.0", "300.1.1.1", "10.0.0.7\nlan host x 4", "::1"):
            self.assertFalse(self.l.start("join", a, 7064), a)
        self.assertEqual(self.c.lines, [])

    def test_the_name_is_made_safe_for_the_control_line(self):
        for raw, want in (("Ann Lee", "Ann_Lee"), ("", "EternalOS"), (None, "EternalOS"), ("a\nlid closed", "EternalOS"), ("X" * 30, "X" * 10), ("é☃", "EternalOS")):
            c = FakeCtl(); l = lpemu.MelondsLink(path=lambda: c.path, nickname=lambda r=raw: r)
            l.start("host", None, 7064); c.close()
            self.assertEqual(c.lines, ["lan host %s 4" % want], raw)

    def test_probe_reads_the_lan_status(self):
        self.c.replies["lan status"] = '{"ok":true,"lan":{"mode":"host","players":2,"max":4}}'
        self.assertEqual(self.l.probe(), {"alive": True, "players": 2})
        self.c.replies["lan status"] = '{"ok":true,"lan":{"mode":"off","players":0,"max":0}}'
        self.assertEqual(self.l.probe(), {"alive": False, "players": 0})
        self.c.replies["lan status"] = "not json"
        self.assertIsNone(self.l.probe())

    def test_an_old_emulator_without_lan_is_a_failed_start(self):
        self.c.replies["lan host"] = '{"ok":false,"error":"bad_command"}'
        self.assertFalse(self.l.start("host", None, 7064))


class FakeAzahar:
    """The emulator's side of app.poll / app.ack against a real EmuLink: polls every 20 ms, does the op, acks, and reports its room."""
    def __init__(self, link, ok=True, room=None):
        self.link, self.ok, self.room, self.got, self.stop = link, ok, room or {"mode": "none", "members": 0}, [], False
        self.t = threading.Thread(target=self.run, daemon=True); self.t.start()

    def run(self):
        while not self.stop:
            r = self.link.poll({"session": "s1", "title_id": "0", "room": self.room})
            w = r.get("want")
            if w:
                self.got.append(w)
                self.link.ack(w["seq"], self.ok, **({} if self.ok else {"error": "room_failed"}))
            time.sleep(0.02)

    def close(self):
        self.stop = True; self.t.join(1)


class Azahar(unittest.TestCase):
    def setUp(self):
        self.emu = EmuLink()
        self.az = FakeAzahar(self.emu); self.addCleanup(self.az.close)
        self.l = lpemu.AzaharLink(self.emu, nickname=lambda: "Ann", slots=4, timeout=30.0)

    def settle(self, want, secs=60):
        """probe() until it reports `want` (the fake emulator polls on its own thread); the deadline only bounds a real hang."""
        end, got = time.monotonic() + secs, None
        while time.monotonic() < end:
            got = self.l.probe()
            if got == want:
                break
            time.sleep(0.02)
        return got

    def test_host_posts_a_room_host_op(self):
        self.assertTrue(self.l.start("host", None, 24872))
        w = self.az.got[-1]
        self.assertEqual((w["op"], w["port"], w["nick"], w["max"], w["password"]), ("room_host", 24872, "Ann", 4, ""))

    def test_join_posts_address_and_port(self):
        self.assertTrue(self.l.start("join", "10.0.0.7", 24872))
        w = self.az.got[-1]
        self.assertEqual((w["op"], w["addr"], w["port"], w["nick"]), ("room_join", "10.0.0.7", 24872, "Ann"))

    def test_stop_posts_room_leave(self):
        self.l.stop()
        self.assertEqual(self.az.got[-1]["op"], "room_leave")

    def test_a_refused_op_is_a_failed_start(self):
        self.az.ok = False
        self.assertFalse(self.l.start("host", None, 24872))

    def test_no_emulator_polling_is_a_failed_start_and_leaves_nothing_queued(self):
        self.az.close()
        l = lpemu.AzaharLink(self.emu, nickname=lambda: "Ann", timeout=0.3)
        self.assertFalse(l.start("host", None, 24872))
        self.assertIsNone(self.emu.pending)

    def test_a_pending_sleep_request_is_not_overwritten(self):
        self.az.close()
        self.emu.queue("save", on_ack=None, slot=8)
        l = lpemu.AzaharLink(self.emu, nickname=lambda: "Ann", timeout=0.3)
        self.assertFalse(l.start("host", None, 24872))
        self.assertEqual(self.emu.pending["op"], "save")

    def test_bad_arguments_post_nothing(self):
        for a, p in (("evil", 24872), ("10.0.0.7", 0), ("10.0.0.7", 70000), (None, 24872)):
            self.assertFalse(self.l.start("join", a, p), (a, p))
        self.assertEqual(self.az.got, [])

    def test_probe_reads_the_room_the_emulator_reports(self):
        self.assertTrue(self.l.start("host", None, 24872))
        self.az.room = {"mode": "host", "members": 2}
        self.assertEqual(self.settle({"alive": True, "players": 2}), {"alive": True, "players": 2})
        self.az.room = {"mode": "none", "members": 0}
        self.assertEqual(self.settle({"alive": False, "players": 0}), {"alive": False, "players": 0})

    def test_probe_ignores_a_report_older_than_the_ack(self):
        self.assertTrue(self.l.start("host", None, 24872))
        self.az.close()                                                           # no newer poll will arrive
        self.assertIsNone(self.l.probe())


class Wiring(unittest.TestCase):
    def test_build_dispatches_by_system_and_not_wired_is_gone(self):
        c = FakeCtl(); self.addCleanup(c.close)
        emu = EmuLink(); az = FakeAzahar(emu); self.addCleanup(az.close)
        mode = ["ds"]
        w = lpemu.build(system=lambda: mode[0], nickname=lambda: "Ann", emu=emu, melonds_path=lambda: c.path)
        m = lp.LocalPlay(enabled=lambda: True, linked=lambda: True, system=lambda: mode[0], start=w.start, stop=w.stop, probe=w.probe, ident="me000001")
        self.assertTrue(m.host()["ok"])
        self.assertEqual(c.lines, ["lan host Ann 4"])
        m.leave(); self.assertEqual(c.lines[-1], "lan leave")
        mode[0] = "3ds"
        self.assertTrue(m.host()["ok"])
        self.assertEqual(az.got[-1]["op"], "room_host")
        m.leave(); self.assertEqual(az.got[-1]["op"], "room_leave")

    def test_dsi_and_twilight_use_the_melonds_line(self):
        c = FakeCtl(); self.addCleanup(c.close)
        for mode in ("dsi", "twilight"):
            w = lpemu.build(system=lambda m=mode: m, nickname=lambda: "Ann", emu=EmuLink(), melonds_path=lambda: c.path)
            self.assertTrue(w.start("host", {"ds": "ds"}.get(mode, mode), None, 7064))
        self.assertEqual(len(c.lines), 2)

    def test_hb_has_no_local_play(self):
        w = lpemu.build(system=lambda: "hb", nickname=lambda: "Ann", emu=EmuLink(), melonds_path=lambda: "/nonexistent")
        self.assertFalse(w.start("host", "hb", None, 7064))


class MainWiring(unittest.TestCase):
    def test_localplay_for_is_wired_not_not_wired(self):
        c = FakeCtl(); self.addCleanup(c.close)
        vals = {"localplay.enabled": True, "session.mode": "dsi", "user.nickname": "Ann Lee"}
        store = type("S", (), {"get": lambda self, k: vals.get(k)})()
        wifi = type("W", (), {"status": lambda self: {"linked": True}})()
        m = lpemu.localplay_for(store, wifi, EmuLink(), melonds_path=lambda: c.path)
        r = m.host()
        self.assertEqual((r["ok"], r["state"]), (True, "hosting"))
        self.assertEqual(c.lines, ["lan host Ann_Lee 4"])


class EmuLinkRoomKeys(unittest.TestCase):
    def test_poll_passes_the_room_arguments_through(self):
        e = EmuLink()
        e.queue("room_join", on_ack=None, addr="10.0.0.7", port=24872, nick="Ann", max=4, password="")
        w = e.poll({"session": "s"})["want"]
        self.assertEqual((w["op"], w["addr"], w["port"], w["nick"], w["max"], w["password"]), ("room_join", "10.0.0.7", 24872, "Ann", 4, ""))

    def test_request_if_idle_refuses_over_a_pending_one(self):
        e = EmuLink()
        e.queue("save", on_ack=None, slot=8)
        self.assertIsNone(e.request("room_host", 0.1, if_idle=True))
        self.assertEqual(e.pending["op"], "save")


if __name__ == "__main__":
    unittest.main()
