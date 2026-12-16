"""docs/performance.md round 2 (proposals 5.2, 5.3, 5.5-5.8): the cheaper polling paths. One class per item."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
from backends import FakeWifi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge  # noqa: E402


class SettingsRev(unittest.TestCase):
    """5.2: Azahar's NetBridge polls `settings.rev` (an in-memory read) and fetches `settings.all` only when it moved."""

    def bridge(self):
        return Bridge(FakeWifi({}), store=Store(None))

    def test_rev_starts_at_a_number_and_every_set_bumps_it(self):
        b = self.bridge()
        r0 = b.handle({"cmd": "settings.rev"})["rev"]
        self.assertIsInstance(r0, int)
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 33})
        r1 = b.handle({"cmd": "settings.rev"})["rev"]
        self.assertGreater(r1, r0)
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 34})
        self.assertGreater(b.handle({"cmd": "settings.rev"})["rev"], r1)

    def test_a_rejected_set_does_not_bump_it(self):
        b = self.bridge()
        r0 = b.handle({"cmd": "settings.rev"})["rev"]
        with self.assertRaises(ValueError):
            b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 9999})
        self.assertEqual(b.handle({"cmd": "settings.rev"})["rev"], r0)

    def test_reads_do_not_bump_it(self):
        b = self.bridge()
        r0 = b.handle({"cmd": "settings.rev"})["rev"]
        b.handle({"cmd": "settings.all"}); b.handle({"cmd": "settings.get", "key": "audio.volume"})
        self.assertEqual(b.handle({"cmd": "settings.rev"})["rev"], r0)

    def test_settings_all_carries_the_rev_it_was_read_at(self):
        b = self.bridge()
        b.handle({"cmd": "settings.set", "key": "audio.volume", "value": 21})
        res = b.handle({"cmd": "settings.all"})
        self.assertEqual(res["rev"], b.handle({"cmd": "settings.rev"})["rev"])
        self.assertEqual(res["values"]["audio.volume"], 21)


if __name__ == "__main__":
    unittest.main()
