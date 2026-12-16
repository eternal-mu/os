"""Developer access: SSH defaults, binds follow the settings and addresses, password rotate/show, host key, no leaks."""
import io
import json
import os
import re
import sys
import tarfile
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backends import FakeWifi  # noqa: E402
from dev import Dev, new_password, iface_addr, ALPHABET  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_sysbridge import Client  # noqa: E402

FP = "SHA256:abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG"


class Sys:
    """Fake system: records commands, answers dropbearkey, tracks interface addresses."""
    def __init__(self):
        self.calls, self.stdin, self.addrs = [], [], {"usb0": "169.254.170.2", "wlan0": "192.168.1.23"}
        self.fail_systemctl = False

    def run(self, argv, input=None):
        self.calls.append(list(argv))
        if input is not None:
            self.stdin.append((argv[0], input))
        if argv[0] == "dropbearkey" and argv[1] == "-t":
            open(argv[-1], "w").write("key")
        if argv[0] == "dropbearkey" and argv[1] == "-y":
            return 0, "Public key portion is:\nssh-ed25519 AAAA root@x\nFingerprint: %s\n" % FP
        if argv[0] == "systemctl" and self.fail_systemctl:
            return 1, ""
        return 0, ""

    def systemctl(self):
        return [c[1:] for c in self.calls if c[0] == "systemctl"]


def make(tmp=None, usb=True, wifi=False, sysf=None, profile=None):
    d = tmp or tempfile.mkdtemp()
    sysf = sysf or Sys()
    st = Store(d + "/settings.json")
    if st.get("dev.ssh.usb") != usb:
        st.set("dev.ssh.usb", usb)
    if wifi:
        st.set("dev.ssh.wifi", True)
    dv = Dev(st, profile, dev_dir=d + "/dev", run_dir=d + "/run", runner=sysf.run, addr=lambda i: sysf.addrs.get(i), keys_src=())
    return dv, st, sysf, d


class Defaults(unittest.TestCase):
    def test_usb_on_wifi_off_out_of_the_box(self):
        st = Store(tempfile.mkdtemp() + "/s.json")
        self.assertIs(st.get("dev.ssh.usb"), True)
        self.assertIs(st.get("dev.ssh.wifi"), False)

    def test_developer_page_is_in_the_schema(self):
        from schema import PAGES, META
        p = [x for x in PAGES if x["id"] == "developer"][0]
        self.assertEqual([r.get("key") or r["label"] for r in p["rows"]],
                         ["dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb", "adb", "Addresses", "Show password", "New password", "Host key", "Connect over Wi-Fi", "localplay.enabled", "Nearby"])
        self.assertEqual(META["dev.ssh.usb"]["page"], "developer")


class Binds(unittest.TestCase):
    def test_usb_only_by_default(self):
        dv, st, s, d = make()
        self.assertTrue(dv.reconcile())
        self.assertEqual(open(d + "/run/env").read(), "ETERNALOS_SSH_BIND=-p 169.254.170.2:22\nETERNALOS_SSH_KEY=%s/dev/host_ed25519\n" % d)
        self.assertEqual(s.systemctl()[-1], ["restart", "eternalos-ssh.service"])
        st_ = dv.status()
        self.assertTrue(st_["running"] and st_["usb"]["listening"] and not st_["wifi"]["listening"])

    def test_wifi_bind_refused_until_enabled(self):
        dv, st, s, d = make()
        dv.reconcile()
        self.assertNotIn("192.168.1.23", open(d + "/run/env").read())
        st.set("dev.ssh.wifi", True)
        self.assertTrue(dv.reconcile())
        self.assertEqual(open(d + "/run/env").read().splitlines()[0], "ETERNALOS_SSH_BIND=-p 169.254.170.2:22 -p 192.168.1.23:22")
        st.set("dev.ssh.wifi", False)
        dv.reconcile()
        self.assertNotIn("192.168.1.23", open(d + "/run/env").read())

    def test_usb_off_stops_when_nothing_else(self):
        dv, st, s, d = make()
        dv.reconcile()
        st.set("dev.ssh.usb", False)
        dv.reconcile()
        self.assertEqual(s.systemctl()[-1], ["stop", "eternalos-ssh.service"])
        self.assertFalse(dv.status()["running"])

    def test_no_restart_when_nothing_changed_and_follows_address_change(self):
        dv, st, s, d = make()
        dv.reconcile()
        n = len(s.systemctl())
        self.assertFalse(dv.reconcile())
        self.assertEqual(len(s.systemctl()), n)
        s.addrs["usb0"] = "169.254.9.9"  # link came up with another address
        self.assertTrue(dv.reconcile())
        self.assertIn("169.254.9.9:22", open(d + "/run/env").read())

    def test_waits_for_the_address(self):
        dv, st, s, d = make()
        del s.addrs["usb0"]
        dv.reconcile()
        self.assertFalse(dv.status()["running"])
        s.addrs["usb0"] = "169.254.170.2"
        self.assertTrue(dv.reconcile())
        self.assertTrue(dv.status()["running"])

    def test_failed_start_is_retried(self):
        dv, st, s, d = make()
        s.fail_systemctl = True
        dv.reconcile()
        self.assertFalse(dv.status()["running"])
        s.fail_systemctl = False
        self.assertTrue(dv.reconcile())
        self.assertTrue(dv.status()["running"])

    def test_authorized_keys_are_merged(self):
        d = tempfile.mkdtemp()
        open(d + "/storage_keys", "w").write("ssh-ed25519 AAA one\n")
        s = Sys()
        st = Store(d + "/s.json")
        dv = Dev(st, None, dev_dir=d + "/dev", run_dir=d + "/run", runner=s.run, addr=lambda i: s.addrs.get(i), keys_src=(d + "/storage_keys",))
        open(d + "/dev/authorized_keys", "w").write("ssh-ed25519 BBB two\n")
        dv.reconcile()
        self.assertEqual(open(d + "/run/keys/authorized_keys").read(), "ssh-ed25519 AAA one\nssh-ed25519 BBB two\n")
        self.assertEqual(oct(os.stat(d + "/run/keys/authorized_keys").st_mode & 0o777), "0o600")

    def test_iface_addr_parses_ip_output(self):
        out = "3: usb0    inet 169.254.170.2/16 brd 169.254.255.255 scope link usb0\\       valid_lft forever"
        self.assertEqual(iface_addr("usb0", runner=lambda a: out), "169.254.170.2")
        self.assertIsNone(iface_addr("usb0", runner=lambda a: ""))
        self.assertIsNone(iface_addr(None))


class Credentials(unittest.TestCase):
    def test_first_boot_generates_a_random_password_and_applies_it(self):
        dv, st, s, d = make()
        pw = dv.password()
        self.assertEqual(len(pw), 12)
        self.assertTrue(all(c in ALPHABET for c in pw))
        self.assertEqual(oct(os.stat(d + "/dev/password").st_mode & 0o777), "0o600")
        self.assertEqual(s.stdin, [("chpasswd", "root:%s\n" % pw)])      # stdin, never argv
        self.assertFalse(any(pw in " ".join(c) for c in s.calls))

    def test_each_device_gets_its_own(self):
        self.assertNotEqual(make()[0].password(), make()[0].password())
        self.assertNotEqual(new_password(), new_password())

    def test_password_survives_a_restart(self):
        dv, st, s, d = make()
        pw = dv.password()
        dv2, _, s2, _ = make(tmp=d)
        self.assertEqual(dv2.password(), pw)
        self.assertEqual(s2.stdin, [("chpasswd", "root:%s\n" % pw)])  # re-applied: /etc may be a fresh overlay each boot

    def test_rotate_invalidates_the_old_one(self):
        dv, st, s, d = make()
        old = dv.password()
        new = dv.rotate()
        self.assertNotEqual(old, new)
        self.assertEqual(dv.password(), new)
        self.assertEqual(open(d + "/dev/password").read().strip(), new)
        self.assertEqual(s.stdin[-1], ("chpasswd", "root:%s\n" % new))

    def test_host_key_generated_once_and_kept(self):
        dv, st, s, d = make()
        self.assertEqual(dv.fingerprint(), FP)
        gen = [c for c in s.calls if c[:2] == ["dropbearkey", "-t"]]
        self.assertEqual(len(gen), 1)
        dv2, _, s2, _ = make(tmp=d)  # a reboot / OTA: the key is on the data partition
        self.assertEqual([c for c in s2.calls if c[:2] == ["dropbearkey", "-t"]], [])
        self.assertEqual(dv2.fingerprint(), FP)

    def test_in_memory_mode_touches_nothing(self):
        st = Store()
        dv = Dev(st)
        self.assertEqual(len(dv.password()), 12)
        self.assertTrue(dv.reconcile() in (True, False))
        self.assertEqual(dv.fingerprint(), "-")


class Wire(unittest.TestCase):
    def setUp(self):
        self.dv, self.store, self.sys, self.d = make()
        os.makedirs(self.d + "/logs")
        report = {"dir": self.d + "/reports", "units": [], "files": []}
        self.path = self.d + "/s.sock"
        self.bridge = Bridge(FakeWifi({}), store=self.store, dev=self.dv, report=report, profile={"name": "t"})
        self.srv = make_server(self.path, self.bridge)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.c = Client(self.path)

    def tearDown(self):
        self.srv.shutdown(); self.srv.server_close()

    def call(self, cmd, **kw):
        return self.c.call(id=1, cmd=cmd, **kw)

    def test_boot_reconciles(self):
        self.assertIn("ETERNALOS_SSH_BIND=-p 169.254.170.2:22", open(self.d + "/run/env").read())

    def test_status_has_no_password(self):
        r = self.call("dev.status")["result"]
        self.assertEqual((r["usb"]["address"], r["wifi"]["address"], r["fingerprint"], r["user"], r["port"]), ("169.254.170.2", "192.168.1.23", FP, "root", 22))
        self.assertEqual(r["addresses"], "169.254.170.2, 192.168.1.23")
        self.assertNotIn(self.dv.password(), json.dumps(r))

    def test_settings_set_rebinds(self):
        self.assertTrue(self.call("settings.set", key="dev.ssh.wifi", value=True)["ok"])
        self.assertIn("-p 192.168.1.23:22", open(self.d + "/run/env").read())
        self.assertEqual(self.call("settings.set", key="dev.ssh.usb", value="yes")["error"], "bad_value")
        self.assertTrue(self.call("settings.set", key="dev.ssh.usb", value=False)["ok"])
        self.assertEqual(open(self.d + "/run/env").read().splitlines()[0], "ETERNALOS_SSH_BIND=-p 192.168.1.23:22")

    def test_show_and_new_password(self):
        pw = self.call("dev.password")["result"]["password"]
        self.assertEqual(pw, self.dv.password())
        new = self.call("dev.password.new")["result"]["password"]
        self.assertNotEqual(pw, new)
        self.assertEqual(self.call("dev.password")["result"]["password"], new)

    def test_password_is_not_in_settings_values_or_schema(self):
        pw = self.dv.password()
        for cmd in ("settings.all", "settings.schema", "hello", "dev.status"):
            self.assertNotIn(pw, json.dumps(self.call(cmd)))
        self.assertNotIn(pw, open(self.d + "/settings.json").read())

    def test_password_never_logged(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            pw = self.call("dev.password")["result"]["password"]
            new = self.call("dev.password.new")["result"]["password"]
            self.call("dev.status")
        for text in (out.getvalue(), err.getvalue()):
            self.assertNotIn(pw, text)
            self.assertNotIn(new, text)
        self.assertFalse(any(new in " ".join(c) for c in self.sys.calls))  # nor on any command line

    def test_password_never_in_a_report_bundle(self):
        pw = self.call("dev.password")["result"]["password"]
        r = self.call("report.collect")["result"]
        with tarfile.open(r["path"]) as t:
            for m in t.getmembers():
                f = t.extractfile(m)
                if f:
                    self.assertNotIn(pw.encode(), f.read(), m.name)
                self.assertNotIn("password", os.path.basename(m.name))


if __name__ == "__main__":
    unittest.main()
