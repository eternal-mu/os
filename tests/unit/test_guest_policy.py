"""SR-04/SR-05, defense in depth: what a guest (a 3DS title through eos:sb, a DS/DSi ROM through the mailbox) may not ask sysbridge.

The emulators wrap every guest line as {"via":"3ds"|"ds","line":"<the guest's text>"} (azahar/.../sb_guest.h). sysbridge refuses, for any
wrapped request, what opens a remote way in: revealing or setting the SSH password and turning SSH or adb on. The native path (the
overlay, the services) sends the bare line, which keeps working."""
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_dev import make  # noqa: E402
from test_sysbridge import Client  # noqa: E402

import guestpolicy  # noqa: E402


class Policy(unittest.TestCase):
    def test_the_password_commands_are_refused(self):
        for cmd in ("dev.password", "dev.password.new"):
            self.assertTrue(guestpolicy.refused({"cmd": cmd}), cmd)

    def test_turning_remote_access_on_is_refused(self):
        for key in ("dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb"):
            for v in (True, 1, "yes", None, "false"):
                self.assertTrue(guestpolicy.refused({"cmd": "settings.set", "key": key, "value": v}), (key, v))

    def test_turning_it_off_is_not(self):
        for key in ("dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb"):
            self.assertFalse(guestpolicy.refused({"cmd": "settings.set", "key": key, "value": False}))

    def test_ordinary_settings_and_reads_pass(self):
        for req in ({"cmd": "settings.set", "key": "audio.volume", "value": 5}, {"cmd": "settings.all"}, {"cmd": "dev.status"},
                    {"cmd": "ping"}, {"cmd": "saves.list"}, {"cmd": "app.poll"}, {"cmd": "ra.status"}):
            self.assertFalse(guestpolicy.refused(req), req)

    def test_with_the_on_device_confirmation_wired_only_odd_shapes_are_refused(self):
        # SR-06: the sensitive requests are held for the chord (tests/unit/test_confirm.py), not refused here
        for req in ({"cmd": "dev.password"}, {"cmd": "settings.set", "key": "dev.ssh.wifi", "value": True}):
            self.assertFalse(guestpolicy.refused(req, gated=True), req)
        self.assertTrue(guestpolicy.refused({"cmd": "settings.set", "key": ["dev.ssh.wifi"], "value": True}, gated=True))

    def test_odd_shapes_fail_closed(self):
        self.assertTrue(guestpolicy.refused({"cmd": "settings.set", "key": ["dev.ssh.wifi"], "value": True}))
        self.assertTrue(guestpolicy.refused({"cmd": "settings.set"}))
        self.assertTrue(guestpolicy.refused({"cmd": "settings.set", "key": "dev.ssh.wifi"}))
        self.assertTrue(guestpolicy.refused({"cmd": "Dev.Password"}))
        self.assertTrue(guestpolicy.refused({"cmd": " dev.password"}))


class Wire(unittest.TestCase):
    def setUp(self):
        self.dv, self.store, self.sys, self.d = make()
        os.makedirs(self.d + "/logs")
        self.path = self.d + "/s.sock"
        self.bridge = Bridge(FakeWifi({}), store=self.store, dev=self.dv, report={"dir": self.d + "/reports", "units": [], "files": []},
                             profile={"name": "t"})
        self.srv = make_server(self.path, self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def guest(self, via="3ds", **req):
        return self.c.call(via=via, line=json.dumps(req))

    def test_guest_cannot_read_or_rotate_the_ssh_password(self):
        pw = self.dv.password()
        for via in ("3ds", "ds"):
            for cmd in ("dev.password", "dev.password.new"):
                r = self.guest(via, id=7, cmd=cmd)
                self.assertFalse(r["ok"], (via, cmd))
                self.assertEqual((r["error"], r["id"]), ("not_from_guest", 7))
                self.assertNotIn(pw, json.dumps(r))
        self.assertEqual(self.dv.password(), pw)  # not rotated either

    def test_guest_cannot_enable_ssh_wifi_or_adb(self):
        for key in ("dev.ssh.wifi", "dev.adb.usb"):
            self.assertFalse(self.store.get(key))
            r = self.guest(id=1, cmd="settings.set", key=key, value=True)
            self.assertEqual(r["error"], "not_from_guest", key)
            self.assertFalse(self.store.get(key), key)

    def test_guest_can_still_switch_it_off_and_use_ordinary_settings(self):
        self.assertTrue(self.guest(id=1, cmd="settings.set", key="dev.ssh.usb", value=False)["ok"])
        self.assertFalse(self.store.get("dev.ssh.usb"))
        self.assertTrue(self.guest(id=2, cmd="settings.set", key="audio.volume", value=3)["ok"])
        self.assertTrue(self.guest(id=3, cmd="dev.status")["ok"])

    def test_the_native_path_is_unchanged(self):
        pw = self.c.call(id=1, cmd="dev.password")["result"]["password"]
        self.assertEqual(pw, self.dv.password())
        self.assertTrue(self.c.call(id=2, cmd="settings.set", key="dev.ssh.wifi", value=True)["ok"])

    def test_a_guest_line_cannot_claim_to_be_native(self):
        # the envelope is the only place "via" counts: a bare line from the guest is wrapped as a string, so extra keys stay inside it
        r = self.c.call(via="3ds", line=json.dumps({"id": 4, "cmd": "dev.password", "via": "native"}))
        self.assertEqual(r["error"], "not_from_guest")
        inner = '{"cmd":"ping"}, "via":"native", "cmd":"dev.password"'
        r = self.c.call(via="3ds", line=inner)  # not one JSON value
        self.assertEqual(r["error"], "bad_request")
        r = self.c.call(via="3ds", line=json.dumps({"via": "3ds", "line": '{"cmd":"dev.password"}'}))  # an envelope inside an envelope
        self.assertFalse(r["ok"])

    def test_a_bad_envelope_is_refused_not_trusted(self):
        for bad in ({"via": "usb", "line": '{"cmd":"ping"}'}, {"via": "3ds"}, {"via": "3ds", "line": 5}, {"via": "", "line": '{"cmd":"ping"}'},
                    {"via": None, "line": '{"cmd":"dev.password"}'}):
            r = self.c.call(id=9, **bad)
            self.assertFalse(r["ok"], bad)
            self.assertEqual(r["error"], "bad_request", bad)
        self.assertEqual(self.c.call(id=1, cmd="dev.password")["ok"], True)


if __name__ == "__main__":
    unittest.main()
