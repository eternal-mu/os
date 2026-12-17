"""SR-04 (docs/security-review.md): only our own titles may use eos:sb. The C++ policy (azahar/overlay/.../eternalos_sb_policy.h, host-tested by
tests/azahar/eternalos_sb_policy_test.cpp) must cover exactly the applet and forwarder ranges of settings-app/titles.conf, and the service must ask it."""
import os
import re
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
SB = os.path.join(ROOT, "azahar", "overlay", "src", "core", "hle", "service", "eternalos")


def conf():
    d = {}
    for ln in open(os.path.join(ROOT, "settings-app", "titles.conf")):
        m = re.match(r"^(\w+)\s*=\s*(\S+)", ln)
        if m:
            d[m.group(1)] = m.group(2)
    return d


class Policy(unittest.TestCase):
    def test_range_is_the_applets_and_forwarders_of_titles_conf(self):
        c = conf()
        tid = lambda unique, var: int(c["high"] + unique.zfill(6) + var, 16)   # <high word 8><unique id 6><variation 2>
        first, last = tid(c["unique_first"], "00"), tid(c["forwarder_unique_last"], "FF")
        self.assertEqual(tid(c["unique_last"], "FF") + 1, tid(c["forwarder_unique_first"], "00"), "the ranges are adjacent")
        h = open(os.path.join(SB, "eternalos_sb_policy.h")).read()
        self.assertEqual(int(re.search(r"kFirstOwnTitle = 0x([0-9A-Fa-f]+)", h).group(1), 16), first)
        self.assertEqual(int(re.search(r"kLastOwnTitle = 0x([0-9A-Fa-f]+)", h).group(1), 16), last)

    def test_the_service_asks_the_policy_before_it_reads_the_request(self):
        s = open(os.path.join(SB, "eternalos_sb.cpp")).read()
        self.assertIn('#include "core/hle/service/eternalos/eternalos_sb_policy.h"', s)
        ask = s.index("TitleMayUseSysbridge(")
        self.assertLess(ask, s.index("in.Read("), "the title is checked before any request bytes are read")
        self.assertLess(ask, s.index("SbRoundTrip("))
        self.assertIn("owner_process", s)

    def test_the_line_goes_to_sysbridge_as_a_guests_line(self):
        """Defense in depth (sysbridge/guestpolicy.py): the guest's text is wrapped, never sent bare."""
        s = open(os.path.join(SB, "eternalos_sb.cpp")).read()
        self.assertIn('#include "core/eternalos/sb_guest.h"', s)
        self.assertRegex(s, r'SbRoundTrip\(\s*EternalOS::GuestEnvelope\("3ds", a->request\)')
        self.assertNotRegex(s, r'SbRoundTrip\(a->request')


if __name__ == "__main__":
    unittest.main()
