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


def make(enabled=False, addr="192.168.1.23", profile=None, avahi=False):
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
        self.assertEqual(len(pw), 8)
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
        self.assertEqual(len(cw.password()["password"]), 8)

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
