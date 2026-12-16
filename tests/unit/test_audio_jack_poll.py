"""sysbridge used ~1.6 CPU-minutes in the first 14 minutes on the RG DS (device check 2). The audio thread polls the headset jack every 0.3 s and
EvdevJack.read globbed and opened every /sys/class/input/input*/name on every poll (about twenty nodes there): the node is now found once and kept."""
import glob as _glob
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import audio  # noqa: E402


def sysfs(t, n=20, jack="rk817_ext Headphones"):
    s, d = os.path.join(t, "sys"), os.path.join(t, "dev")
    os.makedirs(d)
    for i in range(n):
        p = os.path.join(s, "input%d" % i)
        os.makedirs(os.path.join(p, "event%d" % i))
        open(os.path.join(p, "name"), "w").write((jack if i == n - 1 else "other%d" % i) + "\n")
        open(os.path.join(d, "event%d" % i), "w").close()
    return s, d


class JackPoll(unittest.TestCase):
    def count_globs(self, jack, polls=20, **kw):
        calls = []
        real = _glob.glob
        with mock.patch.object(audio.glob, "glob", side_effect=lambda *a, **k: calls.append(a) or real(*a, **k)):
            for _ in range(polls): jack.read()
        return len(calls)

    def test_a_found_node_is_looked_up_once(self):
        with tempfile.TemporaryDirectory() as t:
            s, d = sysfs(t)
            j = audio.EvdevJack(name="Headphones", sysfs=s, dev=d)
            self.assertLessEqual(self.count_globs(j), 22)   # one scan: 1 glob of names + the event glob of the match
            self.assertEqual(j._find(), os.path.join(d, "event19"))
            self.assertEqual(self.count_globs(j), 0)

    def test_a_missing_node_is_not_rescanned_every_poll(self):
        with tempfile.TemporaryDirectory() as t:
            s, d = sysfs(t, jack="nothing like it")
            now = [100.0]
            j = audio.EvdevJack(name="eternalos-test-jack", sysfs=s, dev=d, now=lambda: now[0])
            self.assertIsNone(j.read())
            self.assertEqual(self.count_globs(j), 0)   # 20 more polls in the same instant: no scan
            now[0] += 6
            self.assertEqual(self.count_globs(j, polls=1), 1)   # a node that appears later is still found

    def test_a_node_that_goes_away_is_looked_up_again(self):
        with tempfile.TemporaryDirectory() as t:
            s, d = sysfs(t)
            j = audio.EvdevJack(name="Headphones", sysfs=s, dev=d)
            j.read()
            os.unlink(os.path.join(d, "event19"))
            j.read()
            self.assertIsNone(j._path)


if __name__ == "__main__":
    unittest.main()
