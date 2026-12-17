"""tools/fetch_pinned.py: the one download helper of the CI/card builds (retries, mirrors, sha256 on every path). A fake fetcher stands in for the network."""
import hashlib, os, sys, tempfile, unittest

REPO = os.path.realpath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools"))
import fetch_pinned as fp

GOOD = b"the pinned bytes"
SHA = hashlib.sha256(GOOD).hexdigest()


class Fake:
    """script: {url: [outcome, ...]}; an outcome is bytes (served) or an Exception (raised); the last one repeats."""
    def __init__(self, script): self.script, self.calls, self.sleeps = script, [], []
    def __call__(self, url, part, timeout):
        self.calls.append(url); seq = self.script[url]; o = seq.pop(0) if len(seq) > 1 else seq[0]
        if isinstance(o, Exception): raise o
        with open(part, "wb") as f: f.write(o)
    def sleep(self, s): self.sleeps.append(s)


class FetchPinned(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.dest = os.path.join(self.d, "out.bin")
        self.addCleanup(lambda: [os.remove(os.path.join(self.d, f)) for f in os.listdir(self.d)] and os.rmdir(self.d))

    def run_fetch(self, fake, urls, **kw):
        return fp.fetch(self.dest, SHA, urls, fetcher=fake, sleep=fake.sleep, **kw)

    def test_times_out_twice_then_succeeds(self):
        f = Fake({"u": [TimeoutError("t"), TimeoutError("t"), GOOD]})
        self.run_fetch(f, ["u"])
        self.assertEqual(f.calls, ["u"] * 3); self.assertEqual(open(self.dest, "rb").read(), GOOD)
        self.assertEqual(f.sleeps, [2, 4]); self.assertEqual(os.listdir(self.d), ["out.bin"])   # backoff grows, no .part left

    def test_wrong_bytes_fail_hard_without_retry_or_mirror(self):
        f = Fake({"u": [b"tampered"], "m": [GOOD]})
        with self.assertRaises(fp.ShaMismatch): self.run_fetch(f, ["u", "m"])
        self.assertEqual(f.calls, ["u"]); self.assertEqual(os.listdir(self.d), [])

    def test_primary_down_falls_back_to_the_mirror(self):
        f = Fake({"u": [OSError("down")], "m": [GOOD]})
        self.run_fetch(f, ["u", "m"], tries=3)
        self.assertEqual(f.calls, ["u"] * 3 + ["m"]); self.assertEqual(open(self.dest, "rb").read(), GOOD)

    def test_mirror_bytes_are_sha_checked_too(self):
        f = Fake({"u": [OSError("down")], "m": [b"evil mirror"]})
        with self.assertRaises(fp.ShaMismatch): self.run_fetch(f, ["u", "m"], tries=2)
        self.assertFalse(os.path.exists(self.dest)); self.assertEqual(os.listdir(self.d), [])

    def test_all_sources_down_fails_after_the_budget(self):
        f = Fake({"u": [OSError("a")], "m": [OSError("b")]})
        with self.assertRaises(fp.FetchFailed): self.run_fetch(f, ["u", "m"], tries=4)
        self.assertEqual(len(f.calls), 8); self.assertEqual(os.listdir(self.d), [])

    def test_a_cached_file_with_the_right_sha_is_not_fetched(self):
        open(self.dest, "wb").write(GOOD); f = Fake({"u": [OSError("x")]})
        self.run_fetch(f, ["u"]); self.assertEqual(f.calls, [])

    def test_a_cached_file_with_the_wrong_sha_is_replaced(self):
        open(self.dest, "wb").write(b"stale"); f = Fake({"u": [GOOD]})
        self.run_fetch(f, ["u"]); self.assertEqual(open(self.dest, "rb").read(), GOOD)

    def test_cli_requires_a_url_and_a_sha(self):
        self.assertEqual(fp.main(["x"]), 2)


if __name__ == "__main__": unittest.main()
