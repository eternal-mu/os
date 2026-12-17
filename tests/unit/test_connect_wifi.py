"""Connect over Wi-Fi, the setting and its sysbridge side: schema rows, credential file, unit start/stop, password show/new, no leaks.
Nothing here touches the host: systemctl is a recorder, and the clock and power objects raise if sysbridge ever calls them."""
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, HERE)
import connectwifi as C  # noqa: E402
from backends import FakeWifi  # noqa: E402
from schema import DS_PAGES, KEYS, META, PAGES  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_sysbridge import Client  # noqa: E402


class NoHost:
    """Stands in for Clock / PowerCtl: any call is a test bug (it would change the machine the tests run on)."""
    def __getattr__(self, name):
        raise AssertionError("host-changing call in a unit test: " + name)


class Sys:
    def __init__(self):
        self.calls, self.stdin, self.rc = [], [], 0

    def run(self, argv, input=None):
        self.calls.append(list(argv))
        return self.rc, ""

    def units(self):
        return [c[1:] for c in self.calls if c[0] == "systemctl"]


def make(enabled=False, addr="192.168.1.23", profile=None, avahi=False, usb=False):
    """usb=False keeps the USB-network listener out of the way of the Wi-Fi tests; the UsbLink tests turn it on."""
    profile = json.loads(json.dumps(profile or {}))
    profile.setdefault("connect", {}).setdefault("usb", usb)
    d = tempfile.mkdtemp()
    sysf = Sys()
    st = Store(d + "/settings.json")
    addrs = {"wlan0": addr, "usb0": "169.254.170.2"}
    cw = C.Connect(st, profile, state_dir=d + "/connect", run_dir=d + "/run", runner=sysf.run, addr=lambda i: addrs.get(i), avahi=lambda: avahi, hostname="rgds")
    if enabled:
        st.set("connect.wifi", True)
        cw.reconcile()
    return cw, st, sysf, d, addrs


def state(d):
    return json.load(open(d + "/connect/connect.json"))


def auth_for(d):
    return C.Auth(lambda: {k: state(d)[k] for k in ("salt", "iterations", "key")}, clock=lambda: 0.0)


def can_login(d, pw):
    a = auth_for(d)
    ch = a.challenge()
    return a.verify(ch["nonce"], C.client_proof(pw, ch["salt"], ch["iterations"], ch["nonce"]))


class Schema(unittest.TestCase):
    def test_key_is_off_by_default_and_labelled_with_the_warning(self):
        self.assertIs(KEYS["connect.wifi"][3], False)
        m = META["connect.wifi"]
        self.assertEqual((m["label"], m["page"]), ("Connect over Wi-Fi", "connect"))
        for word in ("same Wi-Fi", "password", "not encrypted", "Off by default"):
            self.assertIn(word, m["help"])

    def pages(self):
        return (("PAGES", PAGES), ("DS_PAGES", DS_PAGES))

    def test_connect_is_a_nested_page_under_developer_in_every_applet(self):
        for name, pages in self.pages():
            dev = [p for p in pages if p["id"] == "developer"][0]
            self.assertEqual({k: dev["rows"][-1].get(k) for k in ("kind", "cmd", "arg")}, {"kind": "action", "cmd": "@page", "arg": "connect"}, name)
            page = [p for p in pages if p["id"] == "connect"]
            self.assertEqual(len(page), 1, name)
            rows = page[0]["rows"]
            self.assertEqual(rows[0], {"kind": "setting", "key": "connect.wifi"} if name == "PAGES" else rows[0], name)
            self.assertEqual([r.get("cmd") or r.get("key") for r in rows],
                             ["connect.wifi", "connect.status", "connect.status", "connect.password", "connect.password.new"], name)
            self.assertEqual([r.get("field") for r in rows[1:3]], ["address_name", "address_ip"])
            self.assertTrue(rows[4]["confirm"])
            self.assertEqual(rows[3]["show"], "password")

    def test_the_c_page_models_are_regenerated(self):
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "tools", "gen-pages.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class Enabling(unittest.TestCase):
    def test_off_out_of_the_box_touches_nothing_and_stops_the_unit(self):
        cw, st, s, d, _ = make()
        cw.reconcile()
        self.assertFalse(cw.enabled())
        self.assertFalse(os.path.exists(d + "/run/enabled"))
        self.assertEqual(s.units(), [["stop", "eternalos-connect.service"]])
        self.assertFalse(state(d)["enabled"])
        self.assertNotIn("key", state(d))                     # no credential until the first enable

    def test_first_enable_makes_a_credential_starts_the_unit_and_keeps_only_a_hash(self):
        cw, st, s, d, _ = make(enabled=True)
        stt = state(d)
        self.assertEqual((stt["enabled"], stt["port"], stt["name"]), (True, 8731, "eternalos"))
        self.assertEqual(stat.S_IMODE(os.stat(d + "/connect/connect.json").st_mode), 0o600)
        self.assertTrue(os.path.exists(d + "/run/enabled"))
        self.assertIn(["start", "eternalos-connect.service"], s.units())
        pw = cw.password()["password"]
        self.assertEqual(len(pw), 10)
        self.assertTrue(set(pw) <= set(C.ALPHABET))
        self.assertNotIn(pw, open(d + "/connect/connect.json").read())
        for f in os.listdir(d + "/connect"):
            self.assertNotIn(pw.encode(), open(os.path.join(d, "connect", f), "rb").read(), f)
        self.assertTrue(can_login(d, pw))
        self.assertFalse(can_login(d, "wrong234"))

    def test_password_is_shown_once_then_hidden(self):
        cw, _, _, d, _ = make(enabled=True)
        first = cw.password()["password"]
        again = cw.password()["password"]
        self.assertNotEqual(first, again)
        self.assertIn("New password", again)
        self.assertTrue(can_login(d, first))

    def test_new_password_replaces_it_and_restarts_the_unit_to_end_sessions(self):
        cw, _, s, d, _ = make(enabled=True)
        old = cw.password()["password"]
        s.calls.clear()
        new = cw.rotate()["password"]
        self.assertNotEqual(new, old)
        self.assertFalse(can_login(d, old))
        self.assertTrue(can_login(d, new))
        self.assertIn(["restart", "eternalos-connect.service"], s.units())

    def test_new_password_while_off_is_kept_for_later_and_starts_nothing(self):
        cw, st, s, d, _ = make()
        new = cw.rotate()["password"]
        self.assertNotIn(["start", "eternalos-connect.service"], s.units())
        self.assertNotIn(["restart", "eternalos-connect.service"], s.units())
        st.set("connect.wifi", True)
        cw.reconcile()
        self.assertTrue(can_login(d, new))

    def test_off_stops_the_unit_removes_the_marker_and_keeps_the_credential(self):
        cw, st, s, d, _ = make(enabled=True)
        pw = cw.password()["password"]
        s.calls.clear()
        st.set("connect.wifi", False)
        cw.reconcile()
        self.assertIn(["stop", "eternalos-connect.service"], s.units())
        self.assertFalse(os.path.exists(d + "/run/enabled"))
        self.assertFalse(state(d)["enabled"])
        st.set("connect.wifi", True)
        cw.reconcile()
        self.assertTrue(can_login(d, pw))                      # generated on the first enable only
        self.assertIn("New password", cw.password()["password"])

    def test_a_failed_start_is_retried_and_reported_not_running(self):
        cw, st, s, d, _ = make()
        s.rc = 1
        st.set("connect.wifi", True)
        cw.reconcile()
        self.assertFalse(cw.status()["running"])
        s.rc = 0
        cw.reconcile()
        self.assertTrue(cw.status()["running"])

    def test_settled_state_does_not_restart_every_poll(self):
        cw, _, s, _, _ = make(enabled=True)
        s.calls.clear()
        cw.reconcile()
        cw.reconcile()
        self.assertEqual(s.units(), [])

    def test_in_memory_mode_touches_nothing(self):
        st = Store(tempfile.mkdtemp() + "/s.json")
        st.set("connect.wifi", True)
        calls = []
        cw = C.Connect(st, None, state_dir=None, runner=lambda *a, **k: calls.append(a) or (0, ""), addr=lambda i: "10.0.0.2")
        cw.reconcile()
        self.assertEqual(calls, [])
        self.assertEqual(len(cw.password()["password"]), 10)

    def test_port_and_name_come_from_the_profile(self):
        cw, _, _, d, _ = make(enabled=False, profile={"connect": {"port": 9000, "hostname": "mydev"}})
        cw.store.set("connect.wifi", True)
        cw.reconcile()
        self.assertEqual((state(d)["port"], state(d)["name"]), (9000, "mydev"))

    def test_avahi_means_its_name_and_no_responder_of_ours(self):
        cw, _, _, d, _ = make(enabled=True, avahi=True)
        self.assertEqual((state(d)["name"], state(d)["own_mdns"]), ("rgds", False))
        cw, _, _, d, _ = make(enabled=True)
        self.assertTrue(state(d)["own_mdns"])


class Status(unittest.TestCase):
    def test_off(self):
        cw, *_ = make()
        s = cw.status()
        self.assertEqual((s["enabled"], s["running"], s["address_name"], s["address_ip"]), (False, False, "Off", "Off"))

    def test_both_addresses_are_shown_when_on(self):
        cw, *_ = make(enabled=True)
        s = cw.status()
        self.assertEqual((s["address_name"], s["address_ip"]), ("http://eternalos.local:8731", "http://192.168.1.23:8731"))
        self.assertEqual(s["addresses"], "http://eternalos.local:8731 or http://192.168.1.23:8731")
        self.assertEqual((s["port"], s["name"], s["address"]), (8731, "eternalos.local", "192.168.1.23"))

    def test_no_wifi_address(self):
        cw, _, _, _, addrs = make(enabled=True)
        addrs["wlan0"] = None
        s = cw.status()
        self.assertEqual((s["address_name"], s["address_ip"], s["address"]), ("Not on Wi-Fi", "Not on Wi-Fi", None))

    def test_it_never_says_anything_secret(self):
        cw, _, _, d, _ = make(enabled=True)
        pw = cw.password()["password"]
        blob = json.dumps(cw.status())
        for secret in (pw, state(d)["key"], state(d)["salt"]):
            self.assertNotIn(secret, blob)


class UsbLink(unittest.TestCase):
    """The same server also listens on the USB network (usb0), on by default, and tells the WebUSB page where to open Connect."""
    def test_on_by_default_so_the_unit_runs_with_the_wifi_setting_off(self):
        cw, st, s, d, _ = make(usb=True)
        cw.reconcile()
        self.assertFalse(cw.enabled())
        self.assertIn(["start", "eternalos-connect.service"], s.units())
        self.assertTrue(os.path.exists(d + "/run/enabled"))
        stt = state(d)
        self.assertEqual((stt["enabled"], stt["usb"], stt["usb_iface"]), (False, True, "usb0"))
        self.assertNotIn("key", stt)                                  # no password is needed or made for the USB link

    def test_profile_can_turn_the_usb_listener_off(self):
        cw, _, s, d, _ = make(usb=False)
        cw.reconcile()
        self.assertEqual(s.units(), [["stop", "eternalos-connect.service"]])
        self.assertFalse(state(d)["usb"])

    def test_wifi_off_with_usb_on_keeps_the_unit_but_marks_wifi_off(self):
        cw, st, s, d, _ = make(usb=True, enabled=True)
        s.calls.clear()
        st.set("connect.wifi", False)
        cw.reconcile()
        self.assertNotIn(["stop", "eternalos-connect.service"], s.units())   # still wanted for usb0
        self.assertIn(["restart", "eternalos-connect.service"], s.units())   # restarted so the Wi-Fi sessions and listener go
        self.assertFalse(state(d)["enabled"])

    def test_status_names_the_usb_address(self):
        cw, *_ = make(usb=True)
        cw.reconcile()
        s = cw.status()
        self.assertEqual((s["usb"], s["usb_address"], s["usb_url"]), (True, "169.254.170.2", "http://169.254.170.2:8731"))

    def test_manage_urls_per_link(self):
        addrs = {"wlan0": "192.168.1.23", "usb0": "169.254.170.2"}
        st = {"enabled": True, "usb": True, "port": 8731, "name": "eternalos", "usb_iface": "usb0", "iface": "wlan0"}
        self.assertEqual(C.manage_urls(st, "usb", addrs.get), ["http://eternalos.local:8731/", "http://169.254.170.2:8731/"])
        self.assertEqual(C.manage_urls(st, "wifi", addrs.get), ["http://eternalos.local:8731/", "http://192.168.1.23:8731/"])

    def test_manage_urls_are_empty_where_nothing_is_served(self):
        addrs = {"wlan0": "192.168.1.23", "usb0": None}
        st = {"enabled": False, "usb": True, "port": 8731, "name": "eternalos", "usb_iface": "usb0", "iface": "wlan0"}
        self.assertEqual(C.manage_urls(st, "wifi", addrs.get), [])                     # setting off
        self.assertEqual(C.manage_urls(st, "usb", addrs.get), [])                      # cable not plugged / no address yet
        self.assertEqual(C.manage_urls({}, "usb", addrs.get), [])
        self.assertEqual(C.manage_urls(dict(st, usb=False), "usb", {"usb0": "1.2.3.4"}.get), [])

    def test_manage_fn_reads_the_state_file_live(self):
        cw, st, s, d, addrs = make(usb=True)
        cw.reconcile()
        fn = C.manage_fn(d + "/connect", "usb", lambda i: addrs.get(i))
        self.assertEqual(fn(), ["http://eternalos.local:8731/", "http://169.254.170.2:8731/"])
        addrs["usb0"] = None
        self.assertEqual(fn(), [])
        self.assertEqual(C.manage_fn(d + "/nowhere", "usb", lambda i: "1.2.3.4")(), [])

    def test_the_usb_network_is_found_from_the_profile(self):
        self.assertEqual(C.usb_iface({}), "usb0")
        self.assertEqual(C.usb_iface({"dev": {"usb": {"iface": "usb1"}}}), "usb1")

    def test_iface_network_parses_ip_output(self):
        out = "5: usb0    inet 169.254.170.2/16 brd 169.254.255.255 scope link usb0\n"
        self.assertEqual(str(C.iface_network("usb0", lambda argv: out)), "169.254.0.0/16")
        self.assertIsNone(C.iface_network("usb0", lambda argv: ""))
        self.assertIsNone(C.iface_network("", lambda argv: out))


class Wire(unittest.TestCase):
    def setUp(self):
        self.cw, self.store, self.sys, self.d, _ = make()
        self.path = self.d + "/s.sock"
        report = {"dir": self.d + "/reports", "units": [], "files": []}
        os.makedirs(self.d + "/logs")
        self.bridge = Bridge(FakeWifi({}), store=self.store, connect=self.cw, clock=NoHost(), power=NoHost(), report=report, profile={"name": "t"})
        self.srv = make_server(self.path, self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def test_setting_it_starts_the_unit_and_clearing_it_stops_it(self):
        self.assertTrue(self.call("settings.set", key="connect.wifi", value=True)["ok"])
        self.assertIn(["start", "eternalos-connect.service"], self.sys.units())
        self.assertEqual(self.call("settings.set", key="connect.wifi", value="yes")["error"], "bad_value")
        self.assertTrue(self.call("settings.set", key="connect.wifi", value=False)["ok"])
        self.assertEqual(self.sys.units()[-1], ["stop", "eternalos-connect.service"])

    def test_status_password_and_new_password(self):
        self.call("settings.set", key="connect.wifi", value=True)
        r = self.call("connect.status")["result"]
        self.assertEqual((r["enabled"], r["address_ip"]), (True, "http://192.168.1.23:8731"))
        pw = self.call("connect.password")["result"]["password"]
        self.assertTrue(can_login(self.d, pw))
        new = self.call("connect.password.new")["result"]["password"]
        self.assertTrue(can_login(self.d, new) and not can_login(self.d, pw))

    def test_the_password_is_nowhere_else(self):
        self.call("settings.set", key="connect.wifi", value=True)
        pw = self.call("connect.password")["result"]["password"]
        for cmd in ("settings.all", "settings.schema", "hello", "connect.status"):
            self.assertNotIn(pw, json.dumps(self.call(cmd)))
        self.assertNotIn(pw, open(self.d + "/settings.json").read())

    def test_password_never_logged_or_on_a_command_line(self):
        out, err = io.StringIO(), io.StringIO()
        self.call("settings.set", key="connect.wifi", value=True)
        with redirect_stdout(out), redirect_stderr(err):
            pw = self.call("connect.password")["result"]["password"]
            new = self.call("connect.password.new")["result"]["password"]
        for text in (out.getvalue(), err.getvalue()):
            self.assertNotIn(pw, text)
            self.assertNotIn(new, text)
        self.assertFalse(any(new in " ".join(c) or pw in " ".join(c) for c in self.sys.calls))


if __name__ == "__main__":
    unittest.main()
