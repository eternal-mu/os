"""The Wi-Fi link gate (melonds/eternalos/wifi_gate.h, host-tested by wifi_gate_test.cpp) must be fed by the sysbridge poll thread, and patch 0008 must put it in
front of every place the emulated access point answers: the DS one (WifiAP) and the DSi one (DSi_NWifi: scan, connect, send, receive).
python3 -m unittest discover -s tests/melonds"""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "melonds")


def read(*p):
    return open(os.path.join(ROOT, *p)).read()


def hunks(patch):
    """{file: added lines} of the 0008 patch."""
    out, cur = {}, None
    for line in patch.splitlines():
        if line.startswith("+++ b/"):
            cur = line[6:]
            out[cur] = []
        elif cur and line.startswith("+") and not line.startswith("+++"):
            out[cur].append(line[1:])
    return {k: "\n".join(v) for k, v in out.items()}


class Wired(unittest.TestCase):
    def setUp(self):
        self.p = hunks(read("patches", "0008-eternalos-wifi-gate.patch"))

    def test_the_poll_thread_feeds_the_gate_from_wifi_status(self):
        s = read("eternalos", "eternalos_hooks.cpp")
        m = re.search(r"WifiLinkGate\(\)\.Poll\(.*?\);", s, re.S)
        self.assertTrue(m, "PollLoop polls the gate")
        self.assertIn('"cmd":"wifi.status"', m.group(0))
        self.assertIn('#include "wifi_gate.h"', s)

    def test_the_ds_access_point_goes_quiet_both_ways(self):
        w = self.p["src/WifiAP.cpp"]
        self.assertEqual(w.count("EternalOS_WifiLinked("), 2, "SendPacket and RecvPacket")
        self.assertIn("ClientStatus = 0", w, "an association made before the link dropped is gone")

    def test_the_dsi_access_point_is_gated_at_scan_connect_send_receive(self):
        d = self.p["src/DSi_NWifi.cpp"]
        self.assertEqual(d.count("EternalOS_WifiLinked("), 4)
        for fn in ("WMI_ConnectToNetwork", "WMI_SendPacket", "SendWMIBSSInfo", "CheckRX"):
            self.assertIn("DSi_NWifi::" + fn, read("patches", "0008-eternalos-wifi-gate.patch"))

    def test_the_platform_hook_reads_the_gate_and_never_a_socket(self):
        f = self.p["src/frontend/qt_sdl/Platform.cpp"]
        self.assertIn("WifiLinkGate().Linked(", f)
        self.assertNotIn("SbRoundTrip", f)
        self.assertIn("bool EternalOS_WifiLinked(void* userdata);", self.p["src/Platform.h"])


if __name__ == "__main__":
    unittest.main()
