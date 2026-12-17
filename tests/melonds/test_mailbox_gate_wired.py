"""SR-05 (docs/security-review.md): the C++ gate (melonds/eternalos/mailbox_gate.h, host-tested by gate_test.cpp) must stand in front of everything the mailbox does,
and what is forwarded must be wrapped as a guest's line (sysbridge/guestpolicy.py).
python3 -m unittest discover -s tests/melonds"""
import os
import re
import unittest

D = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "melonds", "eternalos")


def pump():
    s = open(os.path.join(D, "eternalos_hooks.cpp")).read()
    i = s.index("void PumpMailbox(")
    return s[i:s.index("// ====", i)]


class Wired(unittest.TestCase):
    def test_the_gate_comes_before_ra_and_before_sysbridge(self):
        body = pump()
        gate = body.index("MailboxAllowed(")
        self.assertLess(gate, body.index("ra->Mailbox("), "ra.* is for our apps too")
        self.assertLess(gate, body.index("SbRoundTrip("))

    def test_forwarded_lines_are_wrapped_as_a_guests(self):
        body = pump()
        self.assertRegex(body, r'SbRoundTrip\(\s*GuestEnvelope\("ds", req\)')
        self.assertNotRegex(body, r"SbRoundTrip\(req")
        self.assertIn('#include "core/eternalos/sb_guest.h"', open(os.path.join(D, "eternalos_hooks.cpp")).read())

    def test_the_gate_names_the_rom_from_launch_json_and_the_applet_folder(self):
        s = open(os.path.join(D, "eternalos_hooks.cpp")).read()
        m = re.search(r"bool MailboxAllowed\(.*?\n    \}", s, re.S)
        self.assertTrue(m, "MailboxAllowed is defined")
        self.assertIn('LaunchField("game")', m.group(0))
        self.assertIn("RomMayUseSysbridge(", m.group(0))
        self.assertIn("/usr/share/eternalos/applets", s)

    def test_the_dsi_menu_tile_is_covered(self):
        """The DSi Menu boots our applet through eternalosBootROM without launch.json naming it: dsi_launch.cpp records it, the gate asks."""
        h = open(os.path.join(D, "dsi_launch.h")).read()
        self.assertIn("BootedOwnTitle", h)
        m = re.search(r"bool MailboxAllowed\(.*?\n    \}", open(os.path.join(D, "eternalos_hooks.cpp")).read(), re.S).group(0)
        self.assertIn("BootedOwnTitle(", m)
        c = open(os.path.join(D, "dsi_launch.cpp")).read()
        self.assertLess(c.index("eternalosBootROM("), c.index("bootedFor = "), "recorded after the boot succeeded")


if __name__ == "__main__":
    unittest.main()
