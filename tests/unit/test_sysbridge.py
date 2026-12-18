import json, os, socket, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
from backends import FakeWifi, NMWifi, WifiError, link_level, parse_security, _split_t  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from hw import PowerCtl, Clock, FakeBattery, Mixer, SysfsBacklight, SysfsBattery, battery_level, load_profile  # noqa: E402
from store import Store  # noqa: E402
from supervisor import Supervisor  # noqa: E402

NETS = {"HomeWPA2": {"security": "wpa2", "signal": 80, "psk": "correct horse"},
        "CoffeeOpen": {"security": "open", "signal": 40},
        "Sae3": {"security": "wpa3", "signal": 60, "psk": "x"}}


class Client:
    def __init__(self, path):
        self.s = socket.socket(socket.AF_UNIX); self.s.connect(path); self.f = self.s.makefile("rw")

    def call(self, **req):
        self.f.write(json.dumps(req) + "\n"); self.f.flush()
        return json.loads(self.f.readline())


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.path = os.path.join(self.d, "s.sock")
        self.wifi = FakeWifi(json.loads(json.dumps(NETS)))
        self.srv = make_server(self.path, Bridge(self.wifi))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def test_ping_and_unknown(self):
        self.assertEqual(self.c.call(id=1, cmd="ping"), {"v": 1, "id": 1, "ok": True, "result": {"pong": True}})
        self.assertEqual(self.c.call(id=2, cmd="nope")["error"], "unknown_cmd")

    def test_bad_json_keeps_connection(self):
        self.c.f.write("not json\n"); self.c.f.flush()
        self.assertEqual(json.loads(self.c.f.readline())["error"], "bad_request")
        self.assertTrue(self.c.call(id=3, cmd="ping")["ok"])

    def test_scan_uses_cache_unless_fresh(self):
        self.assertEqual(len(self.c.call(id=1, cmd="wifi.scan")["result"]["networks"]), 3)  # no cache yet: live
        self.wifi.nets.pop("Sae3")
        self.assertEqual(len(self.c.call(id=2, cmd="wifi.scan", fresh=True)["result"]["networks"]), 2)
        self.wifi.nets["New"] = {"security": "open", "signal": 50}
        self.assertEqual(len(self.c.call(id=3, cmd="wifi.scan")["result"]["networks"]), 2)  # cached, New not seen yet
        self.assertEqual(len(self.c.call(id=4, cmd="wifi.scan", fresh=True)["result"]["networks"]), 3)

    def test_status_reports_connected_slot(self):
        self.slot(2, "CoffeeOpen", "open"); self.c.call(id=1, cmd="wifi.connect", slot=2)
        self.assertEqual(self.c.call(id=2, cmd="wifi.status")["result"]["slot"], 2)

    def test_scan_lists_networks(self):
        r = self.c.call(id=1, cmd="wifi.scan")["result"]["networks"]
        self.assertEqual({n["ssid"] for n in r}, set(NETS))
        self.assertEqual(next(n for n in r if n["ssid"] == "CoffeeOpen")["security"], "open")

    def slot(self, n, ssid, sec, pw=""):
        return self.c.call(id=n, cmd="wifi.slot_set", slot=n, ssid=ssid, security=sec, passphrase=pw)

    def test_slot_roundtrip_and_connect_ok(self):
        self.assertFalse(self.c.call(id=1, cmd="wifi.slot_get", slot=1)["result"]["configured"])
        self.assertTrue(self.slot(1, "HomeWPA2", "wpa2", "correct horse")["ok"])
        g = self.c.call(id=2, cmd="wifi.slot_get", slot=1)["result"]
        self.assertEqual((g["configured"], g["ssid"], g["security"], g["passphrase"]), (True, "HomeWPA2", "wpa2", "correct horse"))
        r = self.c.call(id=3, cmd="wifi.connect", slot=1)
        self.assertTrue(r["ok"]); self.assertEqual((r["result"]["ssid"], r["result"]["level"]), ("HomeWPA2", 3))

    def test_wrong_password_and_missing_field_and_unsaved_slot(self):
        self.slot(1, "HomeWPA2", "wpa2", "bad")
        self.assertEqual(self.c.call(id=2, cmd="wifi.connect", slot=1)["error"], "bad_password")
        self.assertEqual(self.c.call(id=3, cmd="wifi.slot_set", slot=1)["error"], "bad_request")
        self.assertEqual(self.c.call(id=4, cmd="wifi.connect", slot=3)["error"], "not_found")

    def test_unsupported_and_missing(self):
        self.slot(1, "Sae3", "wpa2", "x")
        self.assertEqual(self.c.call(id=1, cmd="wifi.connect", slot=1)["error"], "unsupported")
        self.slot(2, "Gone", "open")
        self.assertEqual(self.c.call(id=2, cmd="wifi.connect", slot=2)["error"], "not_found")

    def test_enable_off_drops_link_and_blocks_connect(self):
        self.slot(1, "CoffeeOpen", "open"); self.c.call(id=1, cmd="wifi.connect", slot=1)
        st = self.c.call(id=2, cmd="wifi.enable", enabled=False)["result"]
        self.assertEqual((st["enabled"], st["linked"], st["level"]), (False, False, 0))
        self.assertEqual(self.c.call(id=3, cmd="wifi.scan")["result"]["networks"], [])
        self.assertEqual(self.c.call(id=4, cmd="wifi.connect", slot=1)["error"], "rfkill")
        self.assertTrue(self.c.call(id=5, cmd="wifi.enable", enabled=True)["result"]["enabled"])

    def test_delete_slot_disconnects_its_network(self):
        self.slot(2, "CoffeeOpen", "open"); self.c.call(id=1, cmd="wifi.connect", slot=2)
        self.c.call(id=2, cmd="wifi.slot_delete", slot=2)
        self.assertFalse(self.c.call(id=3, cmd="wifi.status")["result"]["linked"])
        self.assertFalse(self.c.call(id=4, cmd="wifi.slot_get", slot=2)["result"]["configured"])

    def test_backend_fault_is_reported_not_fatal(self):
        self.wifi.scan = lambda: 1 / 0
        self.assertEqual(self.c.call(id=1, cmd="wifi.scan")["error"], "internal")
        self.assertTrue(self.c.call(id=2, cmd="ping")["ok"])


class HelpersTest(unittest.TestCase):
    def test_link_level(self):
        self.assertEqual([link_level(True, True, s) for s in (10, 40, 90)], [1, 2, 3])
        self.assertEqual((link_level(False, True, 90), link_level(True, False, 90)), (0, 0))

    def test_security_parse(self):
        self.assertEqual([parse_security(x) for x in ("", "--", "WPA2", "WPA1 WPA2", "SAE", "WPA2 SAE", "WEP", "WPA3", "WPA2 WPA3", "WPA1")],
                         ["open", "open", "wpa2", "wpa2", "wpa3", "wpa2+wpa3", "wep", "wpa3", "wpa2+wpa3", "wpa"])

    def test_split_escaped_colons(self):
        self.assertEqual(_split_t(r"My\:Net:AA\:BB\:CC:55:WPA2"), ["My:Net", "AA:BB:CC", "55", "WPA2"])


class FakeNmcli:
    """Scripted nmcli/rfkill: records commands, returns canned output."""
    def __init__(self, blocked=False, up_rc=0, up_err=""):
        self.cmds, self.blocked, self.up_rc, self.up_err = [], blocked, up_rc, up_err

    def __call__(self, cmd, timeout=60):
        self.cmds.append(cmd)
        if cmd[0] == "rfkill" and cmd[1] == "-n":
            return 0, "wlan %s unblocked\n" % ("blocked" if self.blocked else "unblocked"), ""
        if cmd[:4] == ["nmcli", "-t", "-f", "DEVICE,TYPE"]:
            return 0, "eth0:ethernet\nwlan0:wifi\n", ""
        if "list" in cmd:
            return 0, "HomeWPA2:02\\:00\\:00\\:00\\:00\\:00:80:WPA2\nHomeWPA2:02\\:00\\:00\\:00\\:01\\:00:30:WPA2\nOpen:02\\:00\\:00\\:00\\:02\\:00:40:\nSae:02\\:00\\:00\\:00\\:03\\:00:60:SAE\n", ""
        if cmd[:3] == ["nmcli", "-w", "25"]:
            return self.up_rc, "", self.up_err
        return 0, "", ""


class NMTest(unittest.TestCase):
    def test_scan_dedups_by_ssid_keeps_strongest_and_maps_security(self):
        n = NMWifi(FakeNmcli()).scan()
        self.assertEqual([(x["ssid"], x["signal"], x["security"]) for x in n],
                         [("HomeWPA2", 80, "wpa2"), ("Sae", 60, "wpa3"), ("Open", 40, "open")])
        self.assertEqual(n[0]["bssid"], "02:00:00:00:00:00")

    def test_scan_empty_when_rfkill_blocked(self):
        self.assertEqual(NMWifi(FakeNmcli(blocked=True)).scan(), [])

    def test_slot_set_builds_profile(self):
        f = FakeNmcli(); NMWifi(f).slot_set(2, "HomeWPA2", "wpa2", "pw")
        add = next(c for c in f.cmds if c[:3] == ["nmcli", "connection", "add"])
        self.assertIn("eternalos-slot2", add); self.assertIn("wpa-psk", add); self.assertEqual(add[add.index("wifi-sec.psk") + 1], "pw")

    def test_slot_set_open_has_no_security(self):
        f = FakeNmcli(); NMWifi(f).slot_set(1, "Open", "open", "")
        self.assertFalse(any("wifi-sec.key-mgmt" in c for c in f.cmds))

    def test_connect_activates_saved_slot(self):
        f = FakeNmcli(); NMWifi(f).connect(2)
        self.assertTrue(any(c[:5] == ["nmcli", "-w", "25", "connection", "up"] and c[5] == "eternalos-slot2" for c in f.cmds))

    def test_wrong_password_classified_and_profile_not_left_up(self):
        f = FakeNmcli(up_rc=4, up_err="Error: Connection activation failed: Secrets were required, but not provided.")
        with self.assertRaises(WifiError) as e:
            NMWifi(f).connect(1)
        self.assertEqual(e.exception.code, "bad_password")
        self.assertIn(["nmcli", "connection", "down", "eternalos-slot1"], f.cmds)

    def test_wpa3_only_refused_before_touching_nm(self):
        f = FakeNmcli()
        with self.assertRaises(WifiError) as e:
            NMWifi(f).slot_set(1, "Sae", "wpa3", "x")
        self.assertEqual(e.exception.code, "unsupported")
        self.assertFalse(any(c[:3] == ["nmcli", "connection", "add"] for c in f.cmds))

    def test_connect_refused_when_rfkill_blocked(self):
        with self.assertRaises(WifiError) as e:
            NMWifi(FakeNmcli(blocked=True)).connect(1)
        self.assertEqual(e.exception.code, "rfkill")

    def test_slot_get_parses_nmcli_secrets(self):
        f = FakeNmcli()
        orig = f.__call__
        def call(cmd, timeout=60):
            if "show" in cmd and cmd[-1] == "eternalos-slot1":
                return 0, "802-11-wireless.ssid:HomeWPA2\n802-11-wireless-security.key-mgmt:wpa-psk\n802-11-wireless-security.psk:pw:with:colons\n", ""
            return orig(cmd, timeout)
        g = NMWifi(call).slot_get(1)
        self.assertEqual((g["ssid"], g["security"], g["passphrase"]), ("HomeWPA2", "wpa2", "pw:with:colons"))

    def test_enable_toggles_rfkill(self):
        f = FakeNmcli(); w = NMWifi(f); w.set_enabled(False); w.set_enabled(True)
        self.assertEqual([c for c in f.cmds if c[0] == "rfkill" and c[1] != "-n"], [["rfkill", "block", "wifi"], ["rfkill", "unblock", "wifi"]])

    def test_restore_rescans_then_rejoins_last_slot(self):
        f = FakeNmcli(); w = NMWifi(f); w.sleep = lambda s: None
        w.connect(2); f.cmds.clear(); w.restore()
        kinds = [c[1:4] for c in f.cmds if c[0] == "nmcli"]
        self.assertLess(kinds.index(["device", "wifi", "rescan"]), kinds.index(["-w", "25", "connection"]))
        self.assertTrue(any(c[:5] == ["nmcli", "-w", "25", "connection", "up"] and c[5] == "eternalos-slot2" for c in f.cmds))

    def test_restore_never_raises(self):
        f = FakeNmcli(up_rc=4, up_err="Error: Connection activation failed: Secrets were required"); w = NMWifi(f); w.sleep = lambda s: None
        w.restore()


class Rec:
    """Records subprocess.run calls."""
    def __init__(self, out=""):
        self.calls, self.out = [], out

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return type("R", (), {"stdout": self.out, "returncode": 0})()


def sysfs(d, **files):
    os.makedirs(d, exist_ok=True)
    for k, v in files.items():
        open(os.path.join(d, k), "w").write(str(v))
    return d


class HwTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_battery_levels(self):
        self.assertEqual([battery_level(p) for p in (0, 5, 10, 30, 60, 100)], [0, 1, 2, 3, 4, 5])

    def test_sysfs_battery(self):
        b = SysfsBattery(sysfs(self.d + "/b", capacity=42, status="Charging"))
        self.assertEqual(b.status(), {"present": True, "percent": 42, "charging": True, "level": 4})
        sysfs(self.d + "/b", status="Discharging")
        self.assertFalse(b.status()["charging"])

    def test_missing_battery_is_full_not_an_error(self):
        for path in (None, self.d + "/nope"):
            self.assertEqual(SysfsBattery(path).status()["present"], False)

    def test_backlight_percent_mapping_and_floor(self):
        d = sysfs(self.d + "/bl", max_brightness=255, brightness=0)
        bl = SysfsBacklight(d)
        bl.set(50); self.assertEqual(open(d + "/brightness").read(), "128")
        bl.set(0); self.assertEqual(open(d + "/brightness").read(), "3")  # clamped to 1%: never dark
        bl.set(500); self.assertEqual(bl.get(), 100)

    def test_backlight_without_device_remembers(self):
        bl = SysfsBacklight(None); bl.set(30); self.assertEqual(bl.get(), 30)

    def test_mixer_wpctl_and_none(self):
        r = Rec("Volume: 0.35"); m = Mixer("wpctl", r)
        m.set(120); self.assertEqual(r.calls[-1], ["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "100%"])
        self.assertEqual(m.get(), 35)
        r2 = Rec(); n = Mixer("none", r2); n.set(20)
        self.assertEqual((r2.calls, n.get()), ([], 20))

    def test_clock(self):
        r = Rec(); resets = []; c = Clock(r, now=lambda: 1700000000.9, reset_tz=lambda: resets.append(1))
        self.assertEqual(c.get(), 1700000000)
        c.set(1800000000); c.set_zone("America/Chicago")
        self.assertEqual(resets, [1])  # kernel warp-clock one-shot is consumed before timedated changes the zone
        self.assertIn(["timedatectl", "set-time", "@1800000000"], r.calls)
        self.assertIn(["timedatectl", "set-timezone", "America/Chicago"], r.calls)

    def test_profile_fallback(self):
        self.assertEqual(load_profile(self.d + "/none.json")["profile"], 1)
        p = self.d + "/p.json"; open(p, "w").write('{"profile":1,"name":"x"}')
        self.assertEqual(load_profile(p)["name"], "x")


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.p = os.path.join(tempfile.mkdtemp(), "sub", "s.json")

    def test_defaults_roundtrip_and_validation(self):
        s = Store(self.p); self.assertEqual(s.get("display.brightness"), 100)
        s.set("display.brightness", 40); s.set("audio.mute", True)
        self.assertEqual(Store(self.p).get("display.brightness"), 40)
        self.assertTrue(s.get("overlay.enabled"))
        s.set("overlay.enabled", False)
        self.assertFalse(Store(self.p).get("overlay.enabled"))
        s.set("ui.appearance", "light")
        self.assertEqual(Store(self.p).get("ui.appearance"), "light")
        for k, v in (("display.brightness", 0), ("display.brightness", True), ("audio.volume", 101), ("audio.mute", 1), ("time.zone", ""), ("nope", 1)):
            with self.assertRaises((ValueError, KeyError)):
                s.set(k, v)

    def test_corrupt_file_falls_back_to_defaults(self):
        os.makedirs(os.path.dirname(self.p)); open(self.p, "w").write("{broken")
        self.assertEqual(Store(self.p).get("audio.volume"), 50)

    def test_bad_stored_value_is_ignored(self):
        os.makedirs(os.path.dirname(self.p)); open(self.p, "w").write('{"schema":1,"values":{"audio.volume":900,"display.brightness":10}}')
        s = Store(self.p); self.assertEqual((s.get("audio.volume"), s.get("display.brightness")), (50, 10))

    def test_migrates_schema0(self):
        os.makedirs(os.path.dirname(self.p)); open(self.p, "w").write('{"audio.volume":7}')
        self.assertEqual(Store(self.p).get("audio.volume"), 7)

    def test_newer_schema_is_never_overwritten(self):
        os.makedirs(os.path.dirname(self.p)); doc = '{"schema":99,"values":{"future":1}}'; open(self.p, "w").write(doc)
        s = Store(self.p); s.set("audio.volume", 5)
        self.assertEqual(open(self.p).read(), doc)


class NoHomeSync(unittest.TestCase):
    """A bridge without first-start state (no card, a bare test rig) answers the home commands with a plain refusal, never a crash."""
    def setUp(self):
        self.b = Bridge(FakeWifi({}))

    def test_nothing_changed_and_no_baseline(self):
        self.assertEqual(self.b.handle({"cmd": "homes.sync"}), {"changed": [], "wifi": None, "baseline": False})
        self.assertEqual(self.b.handle({"cmd": "homes.cfg"}), {})

    def test_writes_and_the_home_list_are_refused(self):
        for r in ({"cmd": "homes.apply", "home": "psp", "values": {}}, {"cmd": "homes.cfg_put", "nickname": "x"}, {"cmd": "homes.status"}):
            with self.assertRaises(WifiError, msg=r["cmd"]) as e:
                self.b.handle(r)
            self.assertEqual(e.exception.code, "firstboot_unavailable")


class ApiTest(unittest.TestCase):
    def setUp(self):
        d = tempfile.mkdtemp(); self.path = d + "/s.sock"
        self.bat, self.bl, self.mix, self.rec = FakeBattery(80, True), SysfsBacklight(None), Mixer("none"), Rec()
        self.store = Store(d + "/st.json")
        self.srv = make_server(self.path, Bridge(FakeWifi({}), battery=self.bat, backlight=self.bl, mixer=self.mix,
                                                 clock=Clock(self.rec, now=lambda: 5, reset_tz=lambda: None), store=self.store, profile={"name": "t"},
                                                 power=PowerCtl(self.rec)))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def test_hello(self):
        r = self.c.call(id=1, cmd="hello")["result"]
        self.assertEqual((r["api"], r["device"]), (1, "t")); self.assertIn("display.brightness", r["settings"])

    def test_brightness_set_applies_and_persists(self):
        self.assertTrue(self.c.call(id=1, cmd="settings.set", key="display.brightness", value=25)["ok"])
        self.assertEqual((self.bl.get(), self.store.get("display.brightness")), (25, 25))
        self.assertEqual(self.c.call(id=2, cmd="settings.get", key="display.brightness")["result"]["value"], 25)

    def test_volume_and_mute(self):
        self.c.call(id=1, cmd="settings.set", key="audio.volume", value=60); self.assertEqual(self.mix.get(), 60)
        self.c.call(id=2, cmd="settings.set", key="audio.mute", value=True); self.assertEqual(self.mix.get(), 0)
        self.c.call(id=3, cmd="settings.set", key="audio.mute", value=False); self.assertEqual(self.mix.get(), 60)

    def test_bad_values_and_keys(self):
        self.assertEqual(self.c.call(id=1, cmd="settings.set", key="audio.volume", value=999)["error"], "bad_value")
        self.assertEqual(self.c.call(id=2, cmd="settings.get", key="nope")["error"], "bad_request")
        self.assertEqual(self.bl.get(), 100)

    def test_stored_settings_applied_at_startup(self):
        self.store.set("display.brightness", 33)
        bl = SysfsBacklight(None); Bridge(FakeWifi({}), backlight=bl, store=self.store); self.assertEqual(bl.get(), 33)

    def test_power_actions_go_through_systemctl_only(self):
        for cmd, what in (("power.off", "poweroff"), ("power.reboot", "reboot"), ("power.sleep", "suspend")):
            self.assertTrue(self.c.call(id=1, cmd=cmd)["ok"])
            self.assertEqual(self.rec.calls[-1], ["systemctl", what, "--no-block"])
        n = len(self.rec.calls)
        with self.assertRaises(ValueError):
            PowerCtl(self.rec).act("halt; rm")
        self.assertEqual(len(self.rec.calls), n)

    def test_power_and_time(self):
        self.assertEqual(self.c.call(id=1, cmd="power.status")["result"]["percent"], 80)
        self.assertEqual(self.c.call(id=2, cmd="time.get")["result"], {"epoch": 5, "zone": "UTC"})
        self.c.call(id=3, cmd="time.set", epoch=1800000000)
        self.assertIn(["timedatectl", "set-time", "@1800000000"], self.rec.calls)
        self.c.call(id=4, cmd="settings.set", key="time.zone", value="Asia/Tokyo")
        self.assertIn(["timedatectl", "set-timezone", "Asia/Tokyo"], self.rec.calls)


class SupervisorTest(unittest.TestCase):
    def setUp(self):
        self.t, self.rec = [0.0], Rec()
        self.s = Supervisor("kiosk.service", 30, self.rec, lambda: self.t[0])

    def test_not_armed_before_first_beat(self):
        self.t[0] = 1000
        self.assertFalse(self.s.check()); self.assertEqual(self.rec.calls, [])

    def test_beating_frontend_is_left_alone_silent_one_is_restarted_once(self):
        self.s.beat(); self.t[0] = 20; self.assertFalse(self.s.check())
        self.s.beat(); self.t[0] = 49; self.assertFalse(self.s.check())
        self.t[0] = 80; self.assertTrue(self.s.check())
        self.assertEqual(self.rec.calls, [["systemctl", "restart", "--no-block", "kiosk.service"]])
        self.t[0] = 500; self.assertFalse(self.s.check())  # disarmed until the new instance beats
        self.assertEqual(self.s.restarts, 1)
        self.s.beat(); self.t[0] = 600; self.assertTrue(self.s.check())  # re-armed

    def test_disarm_stops_the_clock_until_the_next_beat(self):
        # a mode switch: the old emulator's last beat must not time out while the next one loads
        self.s.beat(); self.s.disarm(); self.t[0] = 500
        self.assertFalse(self.s.check()); self.assertEqual(self.rec.calls, [])
        self.s.beat(); self.t[0] = 600; self.assertTrue(self.s.check())      # the new emulator beats: watched again

    def test_disarm_over_the_socket(self):
        d = tempfile.mkdtemp(); sup = Supervisor("x", 30, self.rec, lambda: 0)
        srv = make_server(d + "/s", Bridge(FakeWifi({}), supervisor=sup))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = Client(d + "/s"); c.call(id=1, cmd="app.beat"); self.assertEqual(sup.last, 0)
            self.assertTrue(c.call(id=2, cmd="app.disarm")["ok"]); self.assertIsNone(sup.last)
        finally:
            srv.shutdown(); srv.server_close()

    def test_beat_over_the_socket(self):
        d = tempfile.mkdtemp(); sup = Supervisor("x", 30, self.rec, lambda: 0)
        srv = make_server(d + "/s", Bridge(FakeWifi({}), supervisor=sup))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.assertTrue(Client(d + "/s").call(id=1, cmd="app.beat")["ok"]); self.assertEqual(sup.last, 0)
        finally:
            srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main()
