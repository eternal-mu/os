"""The pure logic of the virtual-handheld run: card references, the install-page pin rewrite, the report table and its exit code, the GPT reader."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
from tests import tmpsandbox  # noqa: E402

tmpsandbox.install()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "e2e", "vh"))
import json  # noqa: E402
import struct  # noqa: E402
import tempfile  # noqa: E402

import vh_card as card  # noqa: E402
import vh_report as report  # noqa: E402
import vh_steps as steps  # noqa: E402
import vh_vm as vm  # noqa: E402

PAGE = ('<a href="https://github.com/eternal-mu/docs/releases/download/v0.0.0-fulltest.9/rgds-card-0.0.0-fulltest.9.img.xz">x</a>'
        '<code id="image-sha">' + "a" * 64 + "</code>")


class Steps(unittest.TestCase):
    def test_card_refs(self):
        self.assertEqual(steps.parse_card_ref("v0.0.0-fulltest.14"), ("tag", "v0.0.0-fulltest.14"))
        self.assertEqual(steps.parse_card_ref("0.1.2"), ("tag", "v0.1.2"))
        self.assertEqual(steps.parse_card_ref("/x/rgds-card-1.img.xz"), ("path", "/x/rgds-card-1.img.xz"))
        for bad in ("", None, "latest", "v1", "x y"):
            with self.assertRaises(ValueError):
                steps.parse_card_ref(bad)

    def test_pin_rewrite_only_in_the_scratch_copy_it_is_given(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "os", "install"))
        p = os.path.join(d, "os", "install", "index.html")
        open(p, "w").write(PAGE)
        self.assertEqual(steps.find_pin(d)[1], "v0.0.0-fulltest.9")
        url, changed = steps.rewrite_pin(d, "eternal-mu/docs", "v0.0.0-fulltest.14", "rgds-card-0.0.0-fulltest.14.img.xz", "b" * 64)
        self.assertTrue(changed)
        self.assertTrue(url.endswith("/v0.0.0-fulltest.14/rgds-card-0.0.0-fulltest.14.img.xz"))
        self.assertEqual(steps.find_pin(d), ("eternal-mu/docs", "v0.0.0-fulltest.14", "rgds-card-0.0.0-fulltest.14.img.xz", "b" * 64))
        self.assertFalse(steps.rewrite_pin(d, "eternal-mu/docs", "v0.0.0-fulltest.14", "rgds-card-0.0.0-fulltest.14.img.xz", "b" * 64)[1])

    def test_home_enabled(self):
        r = {"homes": [{"id": "ds", "enabled": True}, {"id": "3ds", "enabled": False}]}
        self.assertTrue(steps.home_enabled(r, "ds"))
        self.assertFalse(steps.home_enabled(r, "3ds"))
        self.assertFalse(steps.home_enabled(None, "ds"))


class Report(unittest.TestCase):
    def test_exit_code_is_1_on_any_fail_and_skips_and_info_are_not_red(self):
        r = report.Report()
        r.add("p", "a", report.PASS)
        r.add("p", "b", report.SKIP)
        r.add("p", "c", report.INFO)
        self.assertEqual(r.exit_code, 0)
        r.check("p", "d", False, "why")
        self.assertEqual(r.exit_code, 1)
        self.assertEqual(r.counts()["FAIL"], 1)
        self.assertIn("| FAIL", r.markdown().replace("| **FAIL**", "| FAIL")) if "| FAIL" in r.markdown() or "FAIL" in r.markdown() else self.fail("no FAIL row")

    def test_browser_steps_are_rows_and_a_missing_file_is_one_red_row(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "s.json")
        json.dump({"steps": [{"id": "x", "ok": True}, {"id": "y", "ok": False, "detail": "boom"}]}, open(p, "w"))
        r = report.Report()
        r.from_browser("b", p)
        self.assertEqual([x["status"] for x in r.rows], ["PASS", "FAIL"])
        r2 = report.Report()
        r2.from_browser("b", os.path.join(d, "none.json"))
        self.assertEqual(r2.exit_code, 1)


class Card(unittest.TestCase):
    def test_gpt_reader(self):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "g.img")
        h = bytearray(92)
        h[:8] = b"EFI PART"
        struct.pack_into("<Q", h, 72, 2)
        struct.pack_into("<II", h, 80, 2, 128)
        e = bytearray(128)
        e[:16] = b"\x01" * 16
        struct.pack_into("<QQ", e, 32, 13074432, 15171583)
        e[56:56 + 12] = "games".encode("utf-16le")
        with open(p, "wb") as f:
            f.write(bytes(512) + bytes(h) + bytes(512 - 92))
            f.write(bytes(e) + bytes(128))
        self.assertEqual(card.gpt(p), [{"n": 1, "start": 13074432, "sectors": 2097152, "name": "games"}])
        open(p, "wb").write(bytes(2048))
        with self.assertRaises(ValueError):
            card.gpt(p)

    def test_grown(self):
        self.assertTrue(vm.grown({"start": 13074432, "size": 2550535, "disk": 15625000}))
        self.assertFalse(vm.grown({"start": 13074432, "size": 2097152, "disk": 15625000}))


if __name__ == "__main__":
    unittest.main()
