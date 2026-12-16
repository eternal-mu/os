"""tools/dsi_import.py: the DSi Menu tile importer. The NAND half (melonDS --eternalos-dsi-nand) is replaced by a fake that keeps
the title set in a JSON file next to the NAND copy and logs every call, so these tests cover the destructive paths
(working copy, overwrite, remove, refusals) without Nintendo files. The real NAND half is proven by the headless run in
docs/ds-dsi-applets.md section 1."""
import hashlib, json, os, stat, sys, tempfile, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "tools"))
import dsi_import as di  # noqa: E402

FAKE = r'''#!/usr/bin/env python3
import hashlib, json, os, sys
a = sys.argv[1:]; assert a[0] == "--eternalos-dsi-nand"
cmd, nand = a[1], a[a.index("--nand") + 1]; arg = a[-1]
open(os.path.join(os.path.dirname(nand), "calls.log"), "a").write(" ".join(a[1:2] + [arg]) + "\n")
st = os.path.join(os.path.dirname(nand), "fake-titles.json")
t = json.load(open(st)) if os.path.exists(st) else {}
if cmd == "import":
    d = open(arg, "rb").read(); lo = d[0x0C:0x10].hex(); sha = hashlib.sha1(d).hexdigest()
    if t.get(lo) == sha: print("unchanged", lo)
    else: t[lo] = sha; print("imported", lo)
elif cmd == "remove": t.pop(arg, None); print("removed", arg)
elif cmd == "list": print("".join(f"{k}\t{v}\n" for k, v in t.items()), end="")
json.dump(t, open(st, "w"))
'''


def dsi_nds(code=b"####"):
    h = bytearray(0x1000 + 64)
    h[0:12] = b"ETERNLTEST\0\0"; h[0x0C:0x10] = code; h[0x12] = 3
    return bytes(h)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "system/dsi"))
        self.user_nand = os.path.join(self.root, "system/dsi/nand.bin")
        with open(self.user_nand, "wb") as f: f.truncate(di.MIN_NAND + 4096)
        self.user_sum = hashlib.sha1(open(self.user_nand, "rb").read()).hexdigest()
        open(os.path.join(self.root, "system/dsi/bios7i.bin"), "wb").write(b"\0" * 16)
        self.fake = os.path.join(self.root, "fake-melonds")
        open(self.fake, "w").write(FAKE); os.chmod(self.fake, 0o755)
        self.src = os.path.join(self.root, "applet.nds"); open(self.src, "wb").write(dsi_nds())
        self.c = di.Ctx(self.root, self.fake)

    def tearDown(self):
        # the user's own NAND is never written by any test
        self.assertEqual(hashlib.sha1(open(self.user_nand, "rb").read()).hexdigest(), self.user_sum)
        self.tmp.cleanup()

    def calls(self):
        p = os.path.join(self.c.state, "calls.log")
        return open(p).read().splitlines() if os.path.exists(p) else []


class TileCopy(unittest.TestCase):
    def test_header_gets_eternalos_id_and_valid_crc(self):
        d = di.tile_copy(dsi_nds(), "ZDSA")
        self.assertEqual(d[0x0C:0x10], b"ZDSA")
        self.assertEqual(d[0x230:0x234], b"ASDZ")
        self.assertEqual(int.from_bytes(d[0x234:0x238], "little"), 0x00030004)
        self.assertEqual(int.from_bytes(d[0x15E:0x160], "little"), di.crc16(d[:0x15E]))
        self.assertEqual(d[0x1000:], dsi_nds()[0x1000:])

    def test_refuses_non_dsi_and_out_of_range(self):
        with self.assertRaises(di.ImportError_): di.tile_copy(dsi_nds()[:0x200], "ZDSA")       # NTR header only
        nds = bytearray(dsi_nds()); nds[0x12] = 0
        with self.assertRaises(di.ImportError_): di.tile_copy(bytes(nds), "ZDSA")              # DS-mode unit code
        for bad in ("KABC", "ZD", "ZDsa", "HNAE", ""):
            with self.assertRaises(di.ImportError_): di.code_to_lo(bad)


class Add(Base):
    def test_first_use_creates_working_copy_and_map(self):
        out = self.c.add(self.src, "ZDSA", "Settings")
        self.assertIn("imported 5a445341", out)
        self.assertTrue(os.path.exists(self.c.nand))
        rows = di.read_map(self.c.map)
        self.assertEqual([(r["lo"], r["name"]) for r in rows], [("5a445341", "Settings")])
        self.assertEqual(rows[0]["sha1"], hashlib.sha1(open(rows[0]["path"], "rb").read()).hexdigest())

    def test_rerun_is_idempotent(self):
        self.c.add(self.src, "ZDSA", "Settings")
        before = open(self.c.map).read()
        self.assertIn("unchanged", self.c.add(self.src, "ZDSA", "Settings"))
        self.assertEqual(open(self.c.map).read(), before)

    def test_new_build_replaces_entry(self):
        self.c.add(self.src, "ZDSA", "Settings")
        open(self.src, "ab").write(b"v2")
        self.c.add(self.src, "ZDSA", "Settings")
        rows = di.read_map(self.c.map)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sha1"], hashlib.sha1(di.tile_copy(open(self.src, "rb").read(), "ZDSA")).hexdigest())

    def test_existing_working_copy_is_kept(self):
        self.c.add(self.src, "ZDSA", "Settings")
        with open(self.c.nand, "r+b") as f: f.write(b"MARK")
        self.c.add(self.src, "ZD01", "Test")
        self.assertEqual(open(self.c.nand, "rb").read(4), b"MARK")

    def test_fail_safe_on_missing_or_empty_nand(self):
        os.remove(self.user_nand); open(self.user_nand, "wb").close(); self.user_sum = hashlib.sha1(b"").hexdigest()
        with self.assertRaises(di.ImportError_): self.c.add(self.src, "ZDSA", "x")
        self.assertFalse(os.path.exists(self.c.nand))
        self.assertEqual(self.calls(), [])

    def test_fail_safe_on_empty_working_copy(self):
        os.makedirs(self.c.state); open(self.c.nand, "wb").close()
        with self.assertRaises(di.ImportError_): self.c.add(self.src, "ZDSA", "x")
        self.assertEqual(os.path.getsize(self.c.nand), 0)
        self.assertEqual(self.calls(), [])

    def test_never_edits_users_nand(self):
        self.c.nand = self.user_nand
        with self.assertRaises(di.ImportError_): self.c.nand_cli("remove", "5a445341")
        self.assertEqual(self.calls(), [])

    def test_out_of_range_never_reaches_nand(self):
        with self.assertRaises(di.ImportError_): self.c.add(self.src, "KABE", "x")
        with self.assertRaises(di.ImportError_): self.c.remove("HNAE")
        self.assertEqual(self.calls(), [])


class Remove(Base):
    def test_remove_drops_entry_file_and_title(self):
        self.c.add(self.src, "ZDSA", "Settings"); self.c.add(self.src, "ZD01", "Test")
        self.c.remove("ZDSA")
        self.assertEqual([r["lo"] for r in di.read_map(self.c.map)], ["5a443031"])
        self.assertFalse(os.path.exists(os.path.join(self.c.titles, "ZDSA.nds")))
        self.assertNotIn("5a445341", self.c.list())

    def test_remove_without_working_copy_changes_nothing(self):
        with self.assertRaises(di.ImportError_): self.c.remove("ZDSA")
        self.assertFalse(os.path.exists(self.c.state))


class Cli(Base):
    def test_main_exit_codes(self):
        self.assertEqual(di.main(["--root", self.root, "--melonds", self.fake, "add", self.src, "--code", "ZDSA"]), 0)
        self.assertEqual(di.main(["--root", self.root, "--melonds", self.fake, "remove", "KABE"]), 2)


if __name__ == "__main__":
    unittest.main()
