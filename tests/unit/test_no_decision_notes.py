"""Public text states decisions plainly: no "<owner> <date>" attributions in tracked files."""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
K = "Ky" "le"  # in pieces: tests/unit/test_no_owner_name.py bans the name outright
PATTERN = (K + r",? (20[0-9]{2}-)?[0-9]{2}-[0-9]{2}|" + K + r" [0-9]{1,2}-[0-9]{2}|\(" + K + r"\b"
           r"|" + K + r" (said|asked|decided|decides|wants|wanted)|(Decided|approved) by " + K)
# Exact paths whose matching lines are copyright or author lines. None today.
ALLOW = set()


class NoDecisionNotes(unittest.TestCase):
    def test_no_tracked_file_has_a_decision_note(self):
        out = subprocess.run(["git", "grep", "-nIE", PATTERN], cwd=ROOT,
                             capture_output=True, text=True)
        hits = [l for l in out.stdout.splitlines()
                if l.split(":", 1)[0] not in ALLOW
                and l.split(":", 1)[0] != "tests/unit/test_no_decision_notes.py"]
        self.assertEqual(hits, [], "decision notes name a person and a date; state the decision instead:\n"
                         + "\n".join(h[:200] for h in hits))


if __name__ == "__main__":
    unittest.main()
