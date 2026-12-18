"""The maintainer is "the maintainer" in public text, comments and fixtures: the owner's first name appears in no tracked file or path."""
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NAME = "ky" + "le"  # in pieces so this file does not spell it
# Exact paths whose matching lines are copyright or author lines. None today.
ALLOW = set()


class NoOwnerName(unittest.TestCase):
    def test_no_tracked_file_names_the_owner(self):
        out = subprocess.run(["git", "grep", "-nIi", NAME], cwd=ROOT, capture_output=True, text=True)
        hits = [l for l in out.stdout.splitlines() if l.split(":", 1)[0] not in ALLOW]
        self.assertEqual(hits, [], "say 'the maintainer' (or 'you' in user docs), not a first name:\n"
                         + "\n".join(h[:200] for h in hits))

    def test_no_tracked_path_names_the_owner(self):
        out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
        hits = [p for p in out.stdout.splitlines() if NAME in p.lower() and p not in ALLOW]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
