import json, os, socket, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
from backends import FakeWifi, NMWifi, WifiError, link_level, parse_security, _split_t  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402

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
        self.assertEqual(self.c.call(id=1, cmd="ping"), {"id": 1, "ok": True, "result": {"pong": True}})
        self.assertEqual(self.c.call(id=2, cmd="nope")["error"], "unknown_cmd")

    def test_bad_json_keeps_connection(self):
        self.c.f.write("not json\n"); self.c.f.flush()
        self.assertEqual(json.loads(self.c.f.readline())["error"], "bad_request")
        self.assertTrue(self.c.call(id=3, cmd="ping")["ok"])

    def test_scan_lists_networks(self):
        r = self.c.call(id=1, cmd="wifi.scan")["result"]["networks"]
        self.assertEqual({n["ssid"] for n in r}, set(NETS))
        self.assertEqual(next(n for n in r if n["ssid"] == "CoffeeOpen")["security"], "open")

    def test_connect_ok_wrong_password_missing_field(self):
        r = self.c.call(id=1, cmd="wifi.connect", slot=1, ssid="HomeWPA2", security="wpa2", passphrase="correct horse")
        self.assertTrue(r["ok"]); self.assertEqual(r["result"]["ssid"], "HomeWPA2"); self.assertEqual(r["result"]["level"], 3)
        self.assertEqual(self.c.call(id=2, cmd="wifi.connect", slot=1, ssid="HomeWPA2", security="wpa2", passphrase="bad")["error"], "bad_password")
        self.assertEqual(self.c.call(id=3, cmd="wifi.connect", slot=1)["error"], "bad_request")

    def test_unsupported_and_missing(self):
        self.assertEqual(self.c.call(id=1, cmd="wifi.connect", slot=1, ssid="Sae3", security="wpa2", passphrase="x")["error"], "unsupported")
        self.assertEqual(self.c.call(id=2, cmd="wifi.connect", slot=1, ssid="Gone", security="open")["error"], "not_found")

    def test_enable_off_drops_link_and_blocks_connect(self):
        self.c.call(id=1, cmd="wifi.connect", slot=1, ssid="CoffeeOpen", security="open")
        st = self.c.call(id=2, cmd="wifi.enable", enabled=False)["result"]
        self.assertEqual((st["enabled"], st["linked"], st["level"]), (False, False, 0))
        self.assertEqual(self.c.call(id=3, cmd="wifi.scan")["result"]["networks"], [])
        self.assertEqual(self.c.call(id=4, cmd="wifi.connect", slot=1, ssid="CoffeeOpen", security="open")["error"], "rfkill")
        self.assertTrue(self.c.call(id=5, cmd="wifi.enable", enabled=True)["result"]["enabled"])

    def test_forget_disconnects_slot_network(self):
        self.c.call(id=1, cmd="wifi.connect", slot=2, ssid="CoffeeOpen", security="open")
        self.c.call(id=2, cmd="wifi.forget", slot=2)
        self.assertFalse(self.c.call(id=3, cmd="wifi.status")["result"]["linked"])

    def test_backend_fault_is_reported_not_fatal(self):
        self.wifi.scan = lambda: 1 / 0
        self.assertEqual(self.c.call(id=1, cmd="wifi.scan")["error"], "internal")
        self.assertTrue(self.c.call(id=2, cmd="ping")["ok"])


class HelpersTest(unittest.TestCase):
    def test_link_level(self):
        self.assertEqual([link_level(True, True, s) for s in (10, 40, 90)], [1, 2, 3])
        self.assertEqual((link_level(False, True, 90), link_level(True, False, 90)), (0, 0))

    def test_security_parse(self):
        self.assertEqual([parse_security(x) for x in ("", "--", "WPA2", "WPA1 WPA2", "SAE", "WPA2 SAE", "WEP")],
                         ["open", "open", "wpa2", "wpa2", "wpa3", "wpa2+wpa3", "wep"])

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

    def test_connect_builds_profile_and_activates(self):
        f = FakeNmcli(); NMWifi(f).connect(2, "HomeWPA2", "wpa2", "pw")
        add = next(c for c in f.cmds if c[:3] == ["nmcli", "connection", "add"])
        self.assertIn("eternalos-slot2", add); self.assertIn("wpa-psk", add); self.assertEqual(add[add.index("wifi-sec.psk") + 1], "pw")
        self.assertTrue(any(c[:5] == ["nmcli", "-w", "25", "connection", "up"] for c in f.cmds))

    def test_connect_open_has_no_security(self):
        f = FakeNmcli(); NMWifi(f).connect(1, "Open", "open", "")
        self.assertFalse(any("wifi-sec.key-mgmt" in c for c in f.cmds))

    def test_wrong_password_classified_and_profile_not_left_up(self):
        f = FakeNmcli(up_rc=4, up_err="Error: Connection activation failed: Secrets were required, but not provided.")
        with self.assertRaises(WifiError) as e:
            NMWifi(f).connect(1, "HomeWPA2", "wpa2", "bad")
        self.assertEqual(e.exception.code, "bad_password")

    def test_wpa3_only_refused_before_touching_nm(self):
        f = FakeNmcli()
        with self.assertRaises(WifiError) as e:
            NMWifi(f).connect(1, "Sae", "wpa3", "x")
        self.assertEqual(e.exception.code, "unsupported")
        self.assertFalse(any(c[:3] == ["nmcli", "connection", "add"] for c in f.cmds))

    def test_connect_refused_when_rfkill_blocked(self):
        with self.assertRaises(WifiError) as e:
            NMWifi(FakeNmcli(blocked=True)).connect(1, "Open", "open", "")
        self.assertEqual(e.exception.code, "rfkill")

    def test_enable_toggles_rfkill(self):
        f = FakeNmcli(); w = NMWifi(f); w.set_enabled(False); w.set_enabled(True)
        self.assertEqual([c for c in f.cmds if c[0] == "rfkill" and c[1] != "-n"], [["rfkill", "block", "wifi"], ["rfkill", "unblock", "wifi"]])


if __name__ == "__main__":
    unittest.main()
