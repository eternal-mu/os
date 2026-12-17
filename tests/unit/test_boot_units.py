"""docs/performance.md 5.6: HOME does not wait for the network. NetworkManager.service sat on kiosk.service's critical path (+2.35 s of a 9.2 s boot) two ways:
systemd-user-sessions.service (kiosk's After=) is ordered after network.target, and sysbridge.service (Before=kiosk.service) was ordered after NetworkManager.service.
These tests parse the shipped units and drop-ins, not a running systemd."""
import glob
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
UNITS = os.path.join(ROOT, "stage", "overlay", "etc", "systemd", "system")
NET = re.compile(r"^(network(-online|-pre)?\.target|NetworkManager(-wait-online)?\.service|systemd-networkd(-wait-online)?\.service)$")


ORDER_KEYS = ("After", "Before", "Wants", "Requires", "BindsTo", "Requisite", "PartOf", "Conflicts", "Upholds")


def effective(name):
    """The unit's own file, then its .d drop-ins in name order; systemd list semantics: values split on whitespace, an empty assignment resets the list."""
    out = {}
    for p in [os.path.join(UNITS, name)] + sorted(glob.glob(os.path.join(UNITS, name + ".d", "*.conf"))):
        if not os.path.exists(p):
            continue
        for line in open(p):
            line = line.strip()
            if not line or line[0] in "#;[":
                continue
            k, _, v = line.partition("=")
            if k.strip() in ORDER_KEYS:
                lst = out.setdefault(k.strip(), [])
                if not v.strip():
                    lst.clear()
                lst.extend(v.split())
    return out


def shipped():
    return sorted(os.path.basename(p) for p in glob.glob(os.path.join(UNITS, "*.service")))


class KioskDoesNotWaitForTheNetwork(unittest.TestCase):
    def test_kiosk_has_no_network_ordering_or_dependency(self):
        u = effective("kiosk.service")
        for key, vals in u.items():
            self.assertEqual([v for v in vals if NET.match(v)], [], f"kiosk.service {key}=")

    def test_nothing_ordered_before_kiosk_waits_for_the_network(self):
        before = [n for n in shipped() if "kiosk.service" in effective(n).get("Before", [])]
        self.assertIn("sysbridge.service", before)
        for n in before:
            for key in ("After", "Wants", "Requires", "BindsTo"):
                self.assertEqual([v for v in effective(n).get(key, []) if NET.match(v)], [], f"{n} {key}=")

    def test_user_sessions_no_longer_wait_for_network_target(self):
        """kiosk is After=systemd-user-sessions.service (it logs in through PAM, which /run/nologin blocks until then); the stock unit adds After=network.target."""
        u = effective("systemd-user-sessions.service")
        self.assertTrue(u, "drop-in for systemd-user-sessions.service missing")
        self.assertEqual([v for v in u.get("After", []) if NET.match(v)], [])
        for keep in ("remote-fs.target", "nss-user-lookup.target"):   # the rest of the stock ordering stays
            self.assertIn(keep, u["After"])
        self.assertIn("systemd-user-sessions.service", effective("kiosk.service")["After"])

    def test_the_network_is_still_started_and_not_waited_for_online(self):
        text = open(os.path.join(ROOT, "image", "build-system.sh")).read()
        enable = next(l for l in text.splitlines() if "systemctl enable" in l and "sysbridge.service" in l)
        self.assertIn("NetworkManager.service", enable)
        self.assertIn("NetworkManager-wait-online.service", next(l for l in text.splitlines() if "systemctl mask" in l))


class FirstBootWifiWaitsForNetworkManager(unittest.TestCase):
    """sysbridge starts before NetworkManager now: the Wi-Fi the user entered in the home's own first-boot settings is retried, not dropped."""

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
        from backends import FakeWifi, WifiError
        from sysbridge import Bridge
        self.WifiError = WifiError

        class Flaky(FakeWifi):
            def __init__(s, fails):
                super().__init__({}); s.fails, s.log = fails, []
            def slot_set(s, slot, ssid, security, passphrase):
                if s.fails:
                    s.fails -= 1
                    raise WifiError("failed")
                s.log.append(("slot_set", slot, ssid))
                super().slot_set(slot, ssid, security, passphrase)
            def connect(s, slot):
                s.log.append(("connect", slot))
        self.Flaky, self.Bridge = Flaky, Bridge

    def bridge(self, fails):
        w = self.Flaky(fails)
        b = self.Bridge(w)
        self.slept = []
        b._sleep = self.slept.append
        return b, w

    def test_slot_set_is_retried_until_networkmanager_answers(self):
        b, w = self.bridge(fails=3)
        b._onboard_wifi_now("Home", "wpa2", "secret123")
        self.assertEqual(w.log, [("slot_set", 1, "Home"), ("connect", 1)])
        self.assertEqual(len(self.slept), 3)

    def test_gives_up_after_the_wait_and_never_raises(self):
        b, w = self.bridge(fails=10 ** 6)
        b._onboard_wifi_now("Home", "wpa2", "secret123")
        self.assertEqual(w.log, [])
        self.assertGreaterEqual(sum(self.slept), 30)

    def test_unsupported_security_is_skipped_at_once(self):
        b, w = self.bridge(fails=0)
        b._onboard_wifi_now("Home", "wpa3", "x")
        self.assertEqual(w.log, [])

    def test_other_errors_are_not_retried(self):
        b, w = self.bridge(fails=0)
        def bad(*a): raise self.WifiError("unsupported")
        w.slot_set = bad
        b._onboard_wifi_now("Home", "wpa2", "x")
        self.assertEqual(self.slept, [])


if __name__ == "__main__":
    unittest.main()
