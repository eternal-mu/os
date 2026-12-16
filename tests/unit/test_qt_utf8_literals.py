"""QStringLiteral is a UTF-16 literal: "\\xC2\\xB7" in it is two characters U+00C2 U+00B7 and shows as "Â·" (seen on the RG DS overlay's save-state
list, 2026-12-16: "Slot 1 Â· Empty"). Hand-written UTF-8 bytes belong in QString::fromUtf8 or std::string; in QStringLiteral write \\u00B7."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = [p for d in ("azahar", "melonds") for p in (ROOT / d).rglob("*") if p.suffix in (".cpp", ".h", ".cc")]


class QtLiterals(unittest.TestCase):
    def test_no_utf8_byte_escapes_inside_QStringLiteral(self):
        bad = []
        for p in SRC:
            for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
                for m in re.finditer(r'QStringLiteral\(\s*"((?:[^"\\]|\\.)*)"', line):
                    if re.search(r"\\x[C-Fc-f][0-9A-Fa-f]", m.group(1)):
                        bad.append("%s:%d" % (p.relative_to(ROOT), n))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
