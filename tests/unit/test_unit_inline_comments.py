"""systemd does not strip inline comments: `Key=value   # note` makes the value "value   # note", which systemd rejects and ignores.
kiosk.service had `StartLimitIntervalSec=0   # ...`, so the never-give-up crash loop setting was silently dropped (found 2026-12-16)."""
import os, re, unittest

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
EXT = (".service", ".socket", ".timer", ".mount", ".path", ".target", ".slice")


def unit_files():
    for top in ("stage", "devices", "image"):
        for d, dirs, files in os.walk(os.path.join(ROOT, top)):
            dirs[:] = [x for x in dirs if x not in ("node_modules", "out", "build")]
            for f in files:
                p = os.path.join(d, f)
                if f.endswith(EXT) or (f.endswith(".conf") and ".d" + os.sep in p.replace("\\", "/") + os.sep and "systemd" in p):
                    yield p


class NoInlineComments(unittest.TestCase):
    def test_no_inline_comment_after_a_value(self):
        bad = []
        for p in unit_files():
            for n, ln in enumerate(open(p, encoding="utf-8", errors="replace"), 1):
                if re.match(r"\s*[A-Za-z][A-Za-z0-9]*\s*=.*\s#", ln) and not ln.lstrip().startswith(("#", ";")):
                    bad.append(f"{os.path.relpath(p, ROOT)}:{n}: {ln.strip()}")
        self.assertEqual(bad, [])

    def test_kiosk_never_gives_up(self):
        t = open(os.path.join(ROOT, "stage/overlay/etc/systemd/system/kiosk.service")).read()
        self.assertRegex(t, r"(?m)^StartLimitIntervalSec=0$")


if __name__ == "__main__":
    unittest.main()
