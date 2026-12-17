"""Local wireless between EternalOS devices (docs/local-play.md): beacon codec, nearby table, session state machine, and two services over real UDP on loopback.
No game, no Nintendo file; the emulator hookup is a fake start/stop pair."""
import json, os, socket, sys, tempfile, threading, time, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(__file__))
import localplay as lp  # noqa: E402


def beacon(**kw):
    d = dict(id="aaaa1111", name="Ann", sys="ds", emu="melonds", port=7064, slots=4, free=3)
    d.update(kw)
    return lp.encode_beacon(**d)


class Codec(unittest.TestCase):
    def test_round_trip(self):
        m = lp.decode(beacon())
        self.assertEqual((m["kind"], m["id"], m["name"], m["sys"], m["emu"], m["port"], m["slots"], m["free"]),
                         ("beacon", "aaaa1111", "Ann", "ds", "melonds", 7064, 4, 3))

    def test_who_probe(self):
        self.assertEqual(lp.decode(lp.encode_who("bbbb2222"))["kind"], "who")

    def test_bad_datagrams_are_dropped(self):
        good = json.loads(beacon())
        cases = [b"", b"\xff\xfe", b"not json", b"[]", b"{}", b"x" * 600,
                 json.dumps(dict(good, m="OTHER")).encode(), json.dumps(dict(good, v=2)).encode(),
                 json.dumps(dict(good, sys="psp")).encode(), json.dumps(dict(good, emu="dolphin")).encode(),
                 json.dumps(dict(good, port=0)).encode(), json.dumps(dict(good, port=70000)).encode(),
                 json.dumps(dict(good, port="7064")).encode(), json.dumps(dict(good, slots=99)).encode(),
                 json.dumps(dict(good, free=5)).encode(), json.dumps(dict(good, id="")).encode(),
                 json.dumps(dict(good, id="x" * 40)).encode(), json.dumps(dict(good, name=5)).encode()]
        for c in cases:
            self.assertIsNone(lp.decode(c), c[:40])

    def test_name_is_cleaned_and_cut(self):
        m = lp.decode(beacon(name="Ann\n\x00\x1b[31mXXXXXXXXXXXXXX"))
        self.assertTrue(m["name"].isprintable())
        self.assertLessEqual(len(m["name"]), 10)

    def test_encoding_refuses_nonsense(self):
        for kw in (dict(sys="psp"), dict(emu="x"), dict(port=0), dict(slots=1, free=2), dict(id="")):
            with self.assertRaises(ValueError, msg=str(kw)): beacon(**kw)

    def test_a_beacon_names_no_game_and_no_hardware(self):
        self.assertEqual(sorted(json.loads(beacon())), ["emu", "free", "id", "m", "name", "port", "slots", "sys", "v"])


class NearbyTable(unittest.TestCase):
    def test_expiry_and_refresh(self):
        n = lp.Nearby(ttl=6)
        n.update(lp.decode(beacon()), ("10.0.0.5", 7065), now=100)
        self.assertEqual([e["id"] for e in n.list(now=105)], ["aaaa1111"])
        n.update(lp.decode(beacon(free=1)), ("10.0.0.5", 7065), now=105)
        self.assertEqual(n.list(now=110)[0]["free"], 1)
        self.assertEqual(n.list(now=112), [])

    def test_the_address_comes_from_the_datagram_not_the_payload(self):
        n = lp.Nearby()
        n.update(lp.decode(beacon()), ("192.0.2.9", 7065), now=0)
        self.assertEqual(n.list(now=1)[0]["addr"], "192.0.2.9")

    def test_cap(self):
        n = lp.Nearby()
        for i in range(lp.MAX_NEARBY + 10):
            n.update(lp.decode(beacon(id="id%05d" % i)), ("10.0.0.1", 7065), now=0)
        self.assertEqual(len(n.list(now=0)), lp.MAX_NEARBY)

    def test_same_id_from_two_addresses_keeps_the_latest(self):
        n = lp.Nearby()
        n.update(lp.decode(beacon()), ("10.0.0.5", 7065), now=0)
        n.update(lp.decode(beacon()), ("10.0.0.6", 7065), now=1)
        self.assertEqual([e["addr"] for e in n.list(now=1)], ["10.0.0.6"])


class Fake:
    """The seams: settings, Wi-Fi link, the emulator hookup."""
    def __init__(self, enabled=True, linked=True, mode="ds", start_ok=True):
        self.enabled, self.linked, self.mode, self.start_ok = enabled, linked, mode, start_ok
        self.calls = []

    def make(self, t=lambda: 0.0):
        return lp.LocalPlay(enabled=lambda: self.enabled, linked=lambda: self.linked, system=lambda: self.mode, start=self.start, stop=self.stop,
                            ident="me000001", name=lambda: "Me", clock=t)

    def start(self, role, system, addr, port):
        self.calls.append(("start", role, system, addr, port))
        return self.start_ok

    def stop(self):
        self.calls.append(("stop",))


class Probe(unittest.TestCase):
    """The emulator reports back (`probe() -> {"alive", "players"}` or None): the session follows what the emulator really has."""
    def setUp(self):
        self.f = Fake(); self.t = [0.0]; self.p = {"alive": True, "players": 1}; self.asked = 0
        self.m = lp.LocalPlay(enabled=lambda: True, linked=lambda: True, system=lambda: "ds", start=self.f.start, stop=self.f.stop,
                              probe=self.probe, ident="me000001", name=lambda: "Me", clock=lambda: self.t[0])

    def probe(self):
        self.asked += 1
        return self.p

    def at(self, t):
        self.t[0] = t; self.m.tick()

    def test_a_second_player_makes_the_host_active_and_shrinks_the_beacon(self):
        self.m.host()
        self.p = {"alive": True, "players": 2}; self.at(2)
        self.assertEqual(self.m.status()["state"], "active")
        self.assertEqual(json.loads(self.m.beacon_due())["free"], 2)          # 4 slots, 2 in
        self.p = {"alive": True, "players": 4}; self.at(4)
        self.assertFalse(self.m._hosting_open())                              # full: no beacon

    def test_the_host_goes_back_to_hosting_when_the_guest_leaves(self):
        self.m.host()
        self.p = {"alive": True, "players": 2}; self.at(2)
        self.p = {"alive": True, "players": 1}; self.at(4)
        self.assertEqual(self.m.status()["state"], "hosting")
        self.assertEqual(self.m._free, 3)

    def test_a_joiner_is_active_once_in_and_ends_when_the_host_goes(self):
        self.m.on_datagram(beacon(), ("10.0.0.7", 7065))
        self.assertTrue(self.m.join("aaaa1111")["ok"])
        self.p = {"alive": True, "players": 2}; self.at(2)
        self.assertEqual(self.m.status()["state"], "active")
        self.p = {"alive": True, "players": 1}; self.at(4)
        self.assertEqual(self.m.status()["state"], "idle")
        self.assertEqual(self.m.status().get("ended"), "session_ended")

    def test_the_emulator_dying_ends_the_session_without_a_stop_call(self):
        self.m.host()
        self.p = {"alive": False, "players": 0}; self.at(2)
        self.assertEqual(self.m.status()["state"], "idle")
        self.assertNotIn(("stop",), self.f.calls)

    def test_no_answer_changes_nothing(self):
        self.m.host(); self.p = None; self.at(2); self.at(5)
        self.assertEqual(self.m.status()["state"], "hosting")

    def test_probes_are_rate_limited_and_only_run_in_a_session(self):
        self.at(1); self.at(2)
        self.assertEqual(self.asked, 0)                                         # idle: never asked
        self.m.host()
        self.at(2); n = self.asked; self.at(2.2); self.at(2.4)
        self.assertEqual(self.asked, n)                                         # inside the interval
        self.at(3.5)
        self.assertEqual(self.asked, n + 1)

    def test_a_probe_that_raises_is_ignored(self):
        self.m.host()
        def boom(): raise OSError("x")
        self.m.probe = boom
        self.at(2)
        self.assertEqual(self.m.status()["state"], "hosting")


class Machine(unittest.TestCase):
    def setUp(self):
        self.f = Fake(); self.t = [0.0]
        self.m = self.f.make(lambda: self.t[0])

    def host_beacon(self, **kw):
        self.m.on_datagram(beacon(**kw), ("10.0.0.7", 7065))

    def test_starts_idle_when_enabled_and_off_when_not(self):
        self.assertEqual(self.m.status()["state"], "idle")
        self.f.enabled = False
        self.assertEqual(self.m.status()["state"], "off")

    def test_host_then_connected_then_leave(self):
        r = self.m.host()
        self.assertEqual((r["ok"], r["state"]), (True, "hosting"))
        self.assertEqual(self.f.calls[-1], ("start", "host", "ds", None, 7064))
        self.m.mark_connected(); self.assertEqual(self.m.status()["state"], "active")
        self.m.leave(); self.assertEqual(self.m.status()["state"], "idle")
        self.assertEqual(self.f.calls[-1], ("stop",))

    def test_3ds_hosts_on_the_room_port(self):
        self.f.mode = "3ds"
        self.m.host()
        self.assertEqual(self.f.calls[-1], ("start", "host", "3ds", None, 24872))

    def test_refusals_start_nothing(self):
        cases = [("disabled", dict(enabled=False)), ("wifi_off", dict(linked=False)), ("unsupported_system", dict(mode="hb"))]
        for err, kw in cases:
            f = Fake(**kw); m = f.make()
            r = m.host()
            self.assertEqual((r["ok"], r["error"]), (False, err), err)
            self.assertEqual(f.calls, [], err)
            self.assertNotIn(m.status()["state"], ("hosting", "joining", "active"))

    def test_twilight_follows_ds(self):
        f = Fake(mode="twilight"); f.make().host()
        self.assertEqual(f.calls[-1][:3], ("start", "host", "ds"))

    def test_busy(self):
        self.m.host()
        self.assertEqual(self.m.host()["error"], "busy")
        self.assertEqual(self.m.join("aaaa1111")["error"], "busy")
        self.assertEqual(len([c for c in self.f.calls if c[0] == "start"]), 1)

    def test_join_a_nearby_host(self):
        self.host_beacon()
        r = self.m.join("aaaa1111")
        self.assertEqual((r["ok"], r["state"]), (True, "joining"))
        self.assertEqual(self.f.calls[-1], ("start", "join", "ds", "10.0.0.7", 7064))
        self.m.mark_connected(); self.assertEqual(self.m.status()["state"], "active")

    def test_join_refusals(self):
        self.assertEqual(self.m.join("nobody")["error"], "not_found")
        self.host_beacon(sys="3ds", emu="azahar", port=24872)
        self.assertEqual(self.m.join("aaaa1111")["error"], "different_system")      # we are DS, the host is 3DS
        self.host_beacon(id="full0001", free=0)
        self.assertEqual(self.m.join("full0001")["error"], "full")
        self.t[0] = 60
        self.assertEqual(self.m.join("aaaa1111")["error"], "not_found")             # its beacons stopped
        self.assertEqual([c for c in self.f.calls if c[0] == "start"], [])

    def test_ds_and_dsi_play_together(self):
        self.f.mode = "dsi"
        self.host_beacon(sys="ds")
        self.assertTrue(self.m.join("aaaa1111")["ok"])

    def test_the_emulator_refusing_leaves_us_idle(self):
        self.f.start_ok = False
        r = self.m.host()
        self.assertEqual((r["ok"], r["error"], self.m.status()["state"]), (False, "start_failed", "idle"))

    def test_wifi_loss_ends_the_session(self):
        self.m.host(); self.f.linked = False
        self.m.tick()
        self.assertEqual(self.m.status()["state"], "idle")
        self.assertEqual(self.m.status().get("ended"), "wifi_lost")
        self.assertEqual(self.f.calls[-1], ("stop",))

    def test_turning_the_setting_off_ends_the_session(self):
        self.m.host(); self.f.enabled = False
        self.m.tick()
        self.assertEqual(self.m.status()["state"], "off")
        self.assertEqual(self.f.calls[-1], ("stop",))

    def test_emulator_ended_returns_to_idle(self):
        self.m.host(); self.m.mark_connected(); self.m.mark_ended()
        self.assertEqual(self.m.status()["state"], "idle")
        self.assertEqual(self.f.calls.count(("stop",)), 0)       # it already ended: nothing to stop

    def test_leave_when_idle_is_harmless(self):
        self.assertTrue(self.m.leave()["ok"])
        self.assertEqual(self.f.calls, [])

    def test_beacons_only_while_hosting_with_room_and_enabled(self):
        self.assertIsNone(self.m.beacon_due())
        self.m.host()
        b = lp.decode(self.m.beacon_due())
        self.assertEqual((b["id"], b["name"], b["sys"], b["emu"], b["port"]), ("me000001", "Me", "ds", "melonds", 7064))
        self.assertIsNone(self.m.beacon_due())                    # not again within the interval
        self.t[0] += lp.BEACON_EVERY
        self.assertIsNotNone(self.m.beacon_due())
        self.f.linked = False; self.t[0] += lp.BEACON_EVERY
        self.assertIsNone(self.m.beacon_due())

    def test_who_is_answered_only_while_hosting(self):
        self.assertIsNone(self.m.on_datagram(lp.encode_who("zzzz9999"), ("10.0.0.7", 7065)))
        self.m.host()
        self.assertEqual(lp.decode(self.m.on_datagram(lp.encode_who("zzzz9999"), ("10.0.0.7", 7065)))["id"], "me000001")

    def test_own_beacon_and_disabled_state_ignore_incoming(self):
        self.m.on_datagram(beacon(id="me000001"), ("10.0.0.2", 7065))
        self.assertEqual(self.m.status()["nearby"], [])
        self.f.enabled = False
        self.m.on_datagram(beacon(), ("10.0.0.7", 7065))
        self.f.enabled = True
        self.assertEqual(self.m.status()["nearby"], [])

    def test_status_text(self):
        self.assertIn("No one", self.m.status()["text"])
        self.host_beacon()
        self.assertIn("Ann", self.m.status()["text"])
        self.f.enabled = False
        self.assertEqual(self.m.status()["text"], "Off")
        self.f.enabled, self.f.linked = True, False
        self.assertEqual(self.m.status()["text"], "Wi-Fi is off")


class Loopback(unittest.TestCase):
    """Two devices = two services on 127.0.0.1 with their own ports; real UDP, no broadcast."""

    def free_port(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p

    def test_b_sees_a_and_forgets_it(self):
        fa, fb = Fake(), Fake(mode="dsi")
        a, b = fa.make(time.monotonic), fb.make(time.monotonic)
        a.ident, b.ident = "device0a", "device0b"
        pa, pb = self.free_port(), self.free_port()
        sa = lp.Service(a, bind=("127.0.0.1", pa), targets=[("127.0.0.1", pb)], poll=0.02)
        sb = lp.Service(b, bind=("127.0.0.1", pb), targets=[("127.0.0.1", pa)], poll=0.02)
        sa.start(); sb.start()
        try:
            a.host()
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline and not b.status()["nearby"]: time.sleep(0.02)
            near = b.status()["nearby"]
            self.assertEqual([(e["id"], e["name"], e["sys"]) for e in near], [("device0a", "Me", "ds")])
            self.assertEqual(near[0]["addr"], "127.0.0.1")
            self.assertTrue(b.join("device0a")["ok"])                       # ds host, dsi joiner
            self.assertEqual(fb.calls[-1], ("start", "join", "dsi", "127.0.0.1", 7064))
            self.assertEqual(a.status()["nearby"], [])                      # a never lists itself
            a.leave()
            self.assertIsNone(a.beacon_due())
        finally:
            sa.stop(); sb.stop()

    def test_service_does_not_listen_while_disabled(self):
        f = Fake(enabled=False); m = f.make(time.monotonic)
        p = self.free_port()
        s = lp.Service(m, bind=("127.0.0.1", p), targets=[], poll=0.02)
        s.start()
        try:
            time.sleep(0.15)
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            probe.sendto(beacon(), ("127.0.0.1", p))
            time.sleep(0.15)
            self.assertEqual(m.status()["nearby"], [])
            self.assertFalse(s.listening)
            f.enabled = True
            end = time.monotonic() + 60
            while not s.listening and time.monotonic() < end: time.sleep(0.02)
            self.assertTrue(s.listening)
        finally:
            s.stop()


class Api(unittest.TestCase):
    """The sysbridge commands, through the real Bridge with a fake Wi-Fi and the real settings store."""

    def setUp(self):
        from backends import FakeWifi
        from sysbridge import Bridge
        from store import Store
        self.d = tempfile.mkdtemp()
        self.f = Fake()
        self.wifi = FakeWifi({"Home": {"signal": 70, "security": "wpa2"}})
        self.store = Store(self.d + "/st.json")
        self.m = lp.LocalPlay.for_bridge(self.store, self.wifi, start=self.f.start, stop=self.f.stop, ident="me000001")
        self.b = Bridge(self.wifi, store=self.store, localplay=self.m)

    def call(self, cmd, **kw):
        return self.b.handle(dict(kw, cmd=cmd))

    def test_defaults_off(self):
        self.assertIs(self.store.get("localplay.enabled"), False)
        self.assertEqual(self.store.get("online.ds"), "off")
        self.assertEqual(self.call("localplay.status")["state"], "off")
        self.assertEqual(self.call("localplay.status")["text"], "Off")
        self.assertEqual(self.call("localplay.nearby")["nearby"], [])

    def test_host_refusals_follow_the_real_settings_and_wifi(self):
        self.assertEqual(self.call("localplay.host")["error"], "disabled")
        self.store.set("localplay.enabled", True)
        self.assertEqual(self.call("localplay.host")["error"], "wifi_off")            # enabled, but no Wi-Fi link yet
        self.wifi.current = "Home"
        self.store.set("session.mode", "hb")
        self.assertEqual(self.call("localplay.host")["error"], "unsupported_system")
        self.assertEqual(self.f.calls, [])

    def test_host_then_leave(self):
        self.store.set("localplay.enabled", True); self.wifi.current = "Home"; self.store.set("session.mode", "3ds")
        r = self.call("localplay.host")
        self.assertEqual((r["ok"], r["state"]), (True, "hosting"))
        self.assertEqual(self.f.calls[-1], ("start", "host", "3ds", None, 24872))
        self.assertEqual(self.call("localplay.status")["state"], "hosting")
        self.assertTrue(self.call("localplay.leave")["ok"])
        self.assertEqual(self.call("localplay.status")["state"], "idle")

    def test_wifi_switched_off_ends_it_on_the_next_status(self):
        self.store.set("localplay.enabled", True); self.wifi.current = "Home"
        self.call("localplay.host")
        self.wifi.enabled = False
        self.assertEqual(self.call("localplay.status")["state"], "idle")
        self.assertEqual(self.f.calls[-1], ("stop",))

    def test_join_needs_an_id(self):
        with self.assertRaises(ValueError): self.call("localplay.join")

    def test_the_commands_are_in_the_api_doc(self):
        doc = open(os.path.join(os.path.dirname(__file__), "..", "..", "docs", "sysbridge-api.md")).read()
        for c in ("localplay.status", "localplay.nearby", "localplay.host", "localplay.join", "localplay.leave"):
            self.assertIn(c, doc)


if __name__ == "__main__":
    unittest.main()
