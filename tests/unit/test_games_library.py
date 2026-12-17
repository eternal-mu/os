"""games/: the index (scan, ids, cache, diff, atomic save), title/icon from headers, and the sync that installs 3DS games and removes their
sources once verified. Synthetic homebrew only (tests/guest/mkcart.py, ciahelp.py)."""
import json, os, shutil, struct, sys, tempfile, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "guest"))
sys.path.insert(0, HERE)
import mkcart  # noqa: E402
from ciahelp import make_cia  # noqa: E402
from games import fmt, index as X, install as I  # noqa: E402
from games.library import Library  # noqa: E402

TID = 0x0004000000DD0001
Z = "0" * 32


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.storage, self.user = os.path.join(self.t, "eternalos"), os.path.join(self.t, "azahar")
        for s in ("3ds", "ds", "dsi"):
            os.makedirs(os.path.join(self.storage, "games", s))
        self.clock = [1000.0]
        self.lib = Library(self.storage, self.user, now=lambda: self.clock[0], settle=0, log=lambda m: None)

    def tearDown(self):
        shutil.rmtree(self.t)

    def put(self, rel, data):
        p = os.path.join(self.storage, "games", rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def exists(self, rel):
        return os.path.exists(os.path.join(self.storage, "games", rel))

    def title_content(self, tid="0004000000dd0001"):
        return os.path.join(self.user, "sdmc", "Nintendo 3DS", Z, Z, "title", tid[:8], tid[8:], "content")


class Fmt(unittest.TestCase):
    def test_3ds_cart_title_and_icon(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.3ds"); open(p, "wb").write(mkcart.cart(TID, "Tiny Hello"))
            r = fmt.inspect(p, "3ds")
            self.assertEqual(r["title"], "Tiny Hello")
            self.assertEqual(r["icon"][:8], b"\x89PNG\r\n\x1a\n")
        finally:
            shutil.rmtree(d)

    def test_nds_banner_title_and_icon_and_fallbacks(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.nds"); open(p, "wb").write(mkcart.nds("Ds Hello"))
            r = fmt.inspect(p, "ds")
            self.assertEqual(r["title"], "Ds Hello")                       # the first banner line only
            self.assertEqual(r["icon"][:4], b"\x89PNG")
            q = os.path.join(d, "plain.nds"); open(q, "wb").write(b"\0" * 0x300)  # no banner, no header name: the file name
            self.assertEqual(fmt.inspect(q, "ds"), {"title": "plain", "icon": None, "homebrew": True})
            z = os.path.join(d, "empty.3ds"); open(z, "wb").write(b"")
            self.assertEqual(fmt.inspect(z, "3ds"), {"title": "empty", "icon": None, "homebrew": False})
            self.assertEqual(fmt.inspect(os.path.join(d, "missing.3ds"), "3ds")["title"], "missing")
        finally:
            shutil.rmtree(d)

    def test_cia_content_icon(self):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "x.cia"); open(p, "wb").write(make_cia("0004000000dd0003", mkcart.ncch(0x0004000000DD0003, "Cia Hello")))
            self.assertEqual(fmt.inspect(p, "3ds")["title"], "Cia Hello")
        finally:
            shutil.rmtree(d)


class Homebrew(unittest.TestCase):
    """The homebrew flag: rule in games/fmt.py."""
    def hb(self, name, data, system):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, name); open(p, "wb").write(data)
            return fmt.inspect(p, system)["homebrew"]
        finally:
            shutil.rmtree(d)

    def retail_cart(self, tid=0x0004000000012300):
        c = bytearray(mkcart.cart(tid)); c[0x200 + 0x110:0x200 + 0x112] = b"01"; c[0x200 + 0x150:0x200 + 0x160] = b"CTR-P-ABCD".ljust(16, b"\0")
        return bytes(c)

    def test_3dsx_is_always_homebrew(self):
        self.assertTrue(self.hb("a.3dsx", b"3DSX" + b"\0" * 64, "3ds"))
        self.assertTrue(self.hb("junk.3dsx", b"", "3ds"))

    def test_3ds_cart_rules(self):
        self.assertTrue(self.hb("a.3ds", mkcart.cart(TID), "3ds"))                 # maker code empty
        self.assertFalse(self.hb("b.3ds", self.retail_cart(), "3ds"))               # maker 01, CTR- product code, ordinary unique id
        self.assertTrue(self.hb("c.3ds", self.retail_cart(0x000400000FF3FF00), "3ds"))   # dev/test unique id range
        c = bytearray(self.retail_cart()); c[0x200 + 0x150:0x200 + 0x154] = b"HBRW"
        self.assertTrue(self.hb("d.3ds", bytes(c), "3ds"))                          # not a CTR- product code
        c = bytearray(self.retail_cart()); c[0x200 + 0x110:0x200 + 0x112] = b"00"
        self.assertTrue(self.hb("e.3ds", bytes(c), "3ds"))

    def test_cia_by_content_header_or_tmd_id(self):
        self.assertFalse(self.hb("a.cia", make_cia("0004000000012300", self.retail_cart()[0x200:]), "3ds"))
        self.assertTrue(self.hb("b.cia", make_cia("0004000000012300", mkcart.ncch(0x0004000000012300, "x")), "3ds"))      # maker empty
        self.assertTrue(self.hb("c.cia", make_cia("000400000ff3ff00", b"not an ncch"), "3ds"))                          # TMD id in the test range
        self.assertFalse(self.hb("d.cia", make_cia("0004000000012300", b"not an ncch"), "3ds"))

    def test_nds_rules(self):
        self.assertTrue(self.hb("a.nds", mkcart.nds("x"), "ds"))                    # maker "00"
        r = bytearray(mkcart.nds("x")); r[0x10:0x12] = b"01"; r[0x0C:0x10] = b"ABCD"
        self.assertFalse(self.hb("b.nds", bytes(r), "ds"))
        r[0x0C:0x10] = b"####"
        self.assertTrue(self.hb("c.nds", bytes(r), "ds"))
        r[0x0C:0x10] = b"\0\0\0\0"
        self.assertTrue(self.hb("d.nds", bytes(r), "ds"))
        self.assertFalse(self.hb("tiny.nds", b"\0" * 0x300, "dsi") is None)


class Index(Base):
    def test_id_is_content_not_name_or_place(self):
        a, b = self.put("ds/a.nds", mkcart.nds("One")), self.put("dsi/other-name.nds", mkcart.nds("One"))
        self.assertEqual(X.game_id(a), X.game_id(b))
        self.assertNotEqual(X.game_id(a), X.game_id(self.put("ds/c.nds", mkcart.nds("Two"))))
        self.assertRegex(X.game_id(a), r"^[0-9a-f]{16}$")

    def test_big_files_are_sampled_and_a_changed_sample_changes_the_id(self):
        p = os.path.join(self.t, "big.bin"); size = (8 << 20) + 12345
        with open(p, "wb") as f: f.truncate(size)
        a = X.game_id(p)
        with open(p, "r+b") as f: f.seek(size - 100); f.write(b"x")          # inside the last MiB
        self.assertNotEqual(a, X.game_id(p))
        b = X.game_id(p)
        with open(p, "r+b") as f: f.seek(5000000); f.write(b"x")             # between samples: documented blind spot, install verifies the full hash
        self.assertEqual(b, X.game_id(p))

    def test_scan_lists_games_per_system_and_ignores_the_rest(self):
        self.put("3ds/a.3ds", mkcart.cart(TID)); self.put("ds/b.nds", mkcart.nds("B")); self.put("dsi/c.dsi", mkcart.nds("C"))
        self.put("3ds/readme.txt", b"hi"); self.put("3ds/.hidden.3ds", b"x"); self.put("3ds/x.3ds.part", b"x"); self.put("ds/sub/d.srl", mkcart.nds("D"))
        os.symlink(os.path.join(self.storage, "games", "ds", "b.nds"), os.path.join(self.storage, "games", "ds", "link.nds"))
        g = X.scan(os.path.join(self.storage, "games"), {}, 5.0)
        self.assertEqual(sorted((e["system"], e["path"], e["title"]) for e in g.values()),
                         [("3ds", "3ds/a.3ds", "Eternalos Test"), ("ds", "ds/b.nds", "B"), ("ds", "ds/sub/d.srl", "D"), ("dsi", "dsi/c.dsi", "C")])
        self.assertTrue(all(e["added"] == 5.0 and e["played"] is None for e in g.values()))

    def test_scan_drops_misplaced_dsi_games_from_an_existing_index(self):
        misplaced = self.put("ds/sub/misplaced.DSI", mkcart.nds("Misplaced"))
        self.put("dsi/correct.dsi", mkcart.nds("Correct"))
        root = os.path.join(self.storage, "games")
        gid = X.game_id(misplaced)
        old = {gid: {"id": gid, "system": "ds", "path": "ds/sub/misplaced.DSI",
                     "size": os.stat(misplaced).st_size, "mtime_ns": os.stat(misplaced).st_mtime_ns,
                     "added": 1.0, "played": None}}
        self.assertEqual([e["path"] for e in X.scan(root, old, 5.0).values()], ["dsi/correct.dsi"])
        self.assertTrue(os.path.isfile(misplaced))

    def test_unchanged_files_are_not_read_again(self):
        self.put("ds/b.nds", mkcart.nds("B"))
        root = os.path.join(self.storage, "games")
        old = X.scan(root, {}, 1.0)
        orig, calls = X.game_id, []
        X.game_id = lambda *a, **k: calls.append(a) or orig(*a, **k)
        try:
            new = X.scan(root, old, 2.0)
        finally:
            X.game_id = orig
        self.assertEqual(calls, [])
        self.assertEqual(new, old)

    def test_added_and_played_survive_a_rescan_and_a_move(self):
        self.put("ds/b.nds", mkcart.nds("B"))
        root = os.path.join(self.storage, "games")
        old = X.scan(root, {}, 1.0); gid = next(iter(old)); old[gid]["played"] = 7.0
        os.rename(os.path.join(root, "ds", "b.nds"), os.path.join(root, "ds", "renamed.nds"))
        new = X.scan(root, old, 9.0)
        self.assertEqual((new[gid]["added"], new[gid]["played"], new[gid]["path"]), (1.0, 7.0, "ds/renamed.nds"))

    def test_settle_skips_files_still_being_copied(self):
        p = self.put("ds/b.nds", mkcart.nds("B"))
        os.utime(p, (time.time(), time.time()))
        self.assertEqual(X.scan(os.path.join(self.storage, "games"), {}, time.time(), settle=5.0), {})
        self.assertEqual(len(X.scan(os.path.join(self.storage, "games"), {}, time.time() + 10, settle=5.0)), 1)

    def test_duplicate_content_keeps_one_entry_and_notes_the_other(self):
        self.put("ds/a.nds", mkcart.nds("Z")); self.put("dsi/a2.nds", mkcart.nds("Z"))
        g = X.scan(os.path.join(self.storage, "games"), {}, 1.0)
        self.assertEqual(len(g), 1)
        self.assertEqual(next(iter(g.values()))["dupes"], ["dsi/a2.nds"])

    def test_diff(self):
        a = {"1": {"id": "1", "path": "x", "added": 1, "played": None, "mtime_ns": 1}, "2": {"id": "2", "path": "y", "added": 1}}
        b = {"2": {"id": "2", "path": "z", "added": 1}, "3": {"id": "3", "path": "w"}, "1": {"id": "1", "path": "x", "added": 9, "played": 3, "mtime_ns": 2}}
        self.assertEqual(X.diff(a, b), {"added": ["3"], "removed": [], "changed": ["2"]})
        self.assertEqual(X.diff(b, {"3": b["3"]}), {"added": [], "removed": ["1", "2"], "changed": []})
        self.assertEqual(X.diff({}, {}), {"added": [], "removed": [], "changed": []})

    def test_save_is_atomic_and_load_survives_junk(self):
        p = os.path.join(self.storage, "state", "games.json")
        X.save(p, {"a": {"id": "a"}})
        self.assertEqual(X.load(p), {"a": {"id": "a"}})
        self.assertEqual([n for n in os.listdir(os.path.dirname(p)) if n.startswith(".tmp")], [])
        for junk in (b"", b"{", b"[]", b'{"schema": 2, "games": {}}', b'{"schema": 1, "games": {"a": {"id": "b"}}}'):
            open(p, "wb").write(junk)
            self.assertEqual(X.load(p), {})
        self.assertEqual(X.load(os.path.join(self.t, "nope.json")), {})


class Sync(Base):
    def test_cart_is_installed_indexed_and_its_source_removed(self):
        self.put("3ds/a.3ds", mkcart.cart(TID, "Tiny Hello"))
        r = self.lib.sync()
        gid = r["added"][0]
        self.assertEqual(r["installed"], [gid]); self.assertEqual(r["errors"], {})
        self.assertFalse(self.exists("3ds/a.3ds"))
        e = self.lib.games()[gid]
        self.assertEqual((e["system"], e["title"], e["path"], e["install"]["state"], e["install"]["title_id"]), ("3ds", "Tiny Hello", None, "installed", "0004000000DD0001"))
        self.assertTrue(e["homebrew"])
        self.assertTrue(os.path.exists(os.path.join(self.storage, "state", e["icon"])))
        self.assertTrue(os.path.exists(os.path.join(self.title_content(), "00000000.app")))
        r2 = self.lib.sync()                                              # steady state: nothing to do, the installed game stays listed
        self.assertEqual((r2["added"], r2["removed"], r2["changed"], r2["installed"]), ([], [], [], []))
        self.assertIn(gid, self.lib.games())

    def test_cia_installs_directly(self):
        self.put("3ds/b.cia", make_cia("0004000000dd0002", mkcart.ncch(0x0004000000DD0002, "Cia Hello")))
        r = self.lib.sync()
        self.assertEqual(len(r["installed"]), 1)
        self.assertFalse(self.exists("3ds/b.cia"))
        self.assertEqual(self.lib.games()[r["installed"][0]]["title"], "Cia Hello")

    def test_encrypted_is_kept_and_reported_and_not_retried(self):
        enc = bytearray(mkcart.cart(TID)); enc[0x200 + 0x188 + 7] = 0
        self.put("3ds/e.3ds", bytes(enc))
        r = self.lib.sync()
        gid = r["added"][0]
        self.assertEqual(r["errors"], {gid: "encrypted"}); self.assertTrue(self.exists("3ds/e.3ds"))
        calls = []
        orig = I.install
        I.install = lambda *a, **k: calls.append(1) or orig(*a, **k)
        try:
            self.assertEqual(self.lib.sync()["errors"], {gid: "encrypted"})
        finally:
            I.install = orig
        self.assertEqual(calls, [])                                        # unchanged file: not even tried again

    def test_ds_and_unsupported_files_are_indexed_and_never_touched(self):
        self.put("ds/n.nds", mkcart.nds("N")); self.put("3ds/h.3dsx", b"3DSX" + b"\0" * 100)
        r = self.lib.sync()
        self.assertEqual(r["installed"], []); self.assertEqual(len(r["added"]), 2)
        self.assertTrue(self.exists("ds/n.nds") and self.exists("3ds/h.3dsx"))
        g = {e["path"]: e for e in self.lib.games().values()}
        self.assertTrue(g["3ds/h.3dsx"]["homebrew"] and g["3ds/h.3dsx"]["install"]["state"] == "unsupported" and g["ds/n.nds"]["homebrew"])
        self.assertFalse(os.path.exists(os.path.join(self.user, "sdmc")))

    def test_file_removed_before_install_finishes_just_leaves_the_index(self):
        p = self.put("ds/n.nds", mkcart.nds("N")); self.lib.sync()
        os.unlink(p)
        r = self.lib.sync()
        self.assertEqual((len(r["removed"]), self.lib.games()), (1, {}))

    def test_missing_azahar_title_drops_the_installed_entry(self):
        self.put("3ds/a.3ds", mkcart.cart(TID)); gid = self.lib.sync()["added"][0]
        shutil.rmtree(os.path.join(self.user, "sdmc"))
        r = self.lib.sync()
        self.assertEqual(r["removed"], [gid])

    def test_crash_after_install_before_delete_finishes_on_the_next_sync(self):
        self.put("3ds/a.3ds", mkcart.cart(TID))
        real = I.delete_source
        I.delete_source = lambda *a, **k: False                           # the delete did not happen
        try:
            gid = self.lib.sync()["added"][0]
        finally:
            I.delete_source = real
        self.assertTrue(self.exists("3ds/a.3ds"))
        e = self.lib.games()[gid]
        self.assertEqual((e["path"], e["install"]["state"]), ("3ds/a.3ds", "installed"))
        r = self.lib.sync()
        self.assertEqual(r["installed"], [])                                # not installed twice
        self.assertFalse(self.exists("3ds/a.3ds"))

    def test_source_that_grew_during_install_is_kept(self):
        p = self.put("3ds/a.3ds", mkcart.cart(TID))
        real = I.install
        def racing(az, src, owned):
            rec = real(az, src, owned)
            with open(src, "ab") as f: f.write(b"\0" * 16)               # something is still writing it
            return rec
        I.install = racing
        try:
            self.lib.sync()
        finally:
            I.install = real
        self.assertTrue(os.path.exists(p))

    def test_remove_uninstalls_only_what_the_index_installed_and_keeps_saves(self):
        self.put("3ds/a.3ds", mkcart.cart(TID)); gid = self.lib.sync()["added"][0]
        save = os.path.join(os.path.dirname(self.title_content()), "data"); os.makedirs(save); open(os.path.join(save, "s.sav"), "wb").write(b"1")
        other = os.path.join(self.user, "sdmc", "Nintendo 3DS", Z, Z, "title", "00040000", "00d5b100", "content"); os.makedirs(other)
        open(os.path.join(other, "00000000.app"), "wb").write(b"settings applet stand-in")
        self.assertFalse(self.lib.remove("nope")); self.assertFalse(self.lib.remove(""))
        self.assertTrue(self.lib.remove(gid))
        self.assertFalse(os.path.exists(self.title_content()))
        self.assertTrue(os.path.exists(os.path.join(save, "s.sav")) and os.path.exists(os.path.join(other, "00000000.app")))
        self.assertEqual(self.lib.games(), {})
        self.put("3ds/a.3ds", mkcart.cart(TID)); self.lib.sync()           # copy it again: the save is there
        self.assertEqual(open(os.path.join(save, "s.sav"), "rb").read(), b"1")

    def test_new_version_of_an_installed_title_replaces_it(self):
        self.put("3ds/a.3ds", mkcart.cart(TID)); first = self.lib.sync()["added"][0]
        self.put("3ds/a2.3ds", mkcart.cart(TID, payload=b"\x09" * 0x400)); r = self.lib.sync()
        self.assertEqual(len(r["installed"]), 1)
        g = self.lib.games()
        self.assertEqual(list(g), r["installed"]); self.assertNotIn(first, g)

    def test_mark_played(self):
        self.put("ds/n.nds", mkcart.nds("N")); gid = self.lib.sync()["added"][0]
        self.clock[0] = 2000.0
        self.assertTrue(self.lib.mark_played(gid)); self.assertFalse(self.lib.mark_played("nope"))
        self.assertEqual(self.lib.games()[gid]["played"], 2000.0)
        self.assertEqual(self.lib.sync()["changed"], [])                   # a play time alone is not a change


class UsbbridgeHook(unittest.TestCase):
    def test_put_and_delete_call_on_change(self):
        from usbbridge.files import FileService
        from usbbridge.wire import crc32
        t = tempfile.mkdtemp()
        try:
            os.makedirs(os.path.join(t, "games"))
            seen = []
            svc = FileService({"games": {"path": os.path.join(t, "games")}}, on_change=lambda *a: seen.append(a))
            data = b"hello"
            h, _ = svc.put_begin("games", "ds/a.bin", len(data), crc32(data))
            svc.put_chunk(h, 0, data); svc.put_end(h)
            svc.delete("games", "ds/a.bin")
            self.assertEqual(seen, [("games", "ds/a.bin", "put"), ("games", "ds/a.bin", "delete")])
            boom = FileService({"games": {"path": os.path.join(t, "games")}}, on_change=lambda *a: 1 / 0)
            h, _ = boom.put_begin("games", "ds/b.bin", len(data), crc32(data)); boom.put_chunk(h, 0, data); boom.put_end(h)   # a failing hook never fails the put
            self.assertTrue(os.path.exists(os.path.join(t, "games", "ds", "b.bin")))
        finally:
            shutil.rmtree(t)


class ConnectEndToEnd(Base):
    """The Connect path on this host: a put through FileService (with the real game checks) triggers usbd.GamesSync, which installs the cart,
    deletes the source and lets a re-copy keep the save. What the VM check does on the device, minus Azahar's HOME."""
    def wait(self, hook):
        for _ in range(1200):
            with hook.lock:
                if not hook.running:
                    return
            time.sleep(0.05)
        self.fail("sync did not finish")

    def put(self, svc, path, data):
        from usbbridge.wire import crc32
        h, _ = svc.put_begin("games", path, len(data), crc32(data))
        for o in range(0, len(data), 4096):
            svc.put_chunk(h, o, data[o:o + 4096])
        svc.put_end(h)

    def test_copy_install_delete_save_survives_reinstall(self):
        from usbbridge.files import FileService
        from usbbridge.gamecheck import GAME_CHECKS
        from usbbridge.usbd import GamesSync
        logs = []
        hook = GamesSync(Library(self.storage, self.user, settle=2.0, log=lambda m: None), logs.append)   # the real default settle: the hook passes 0
        svc = FileService({"games": {"path": os.path.join(self.storage, "games")}}, checks=GAME_CHECKS, on_change=hook)
        cart = mkcart.cart(TID, "Tiny Hello")
        self.put(svc, "3ds/tiny.3ds", cart); self.wait(hook)
        self.assertFalse(self.exists("3ds/tiny.3ds"), logs)
        g = hook.library.games()
        self.assertEqual([(e["title"], e["install"]["state"]) for e in g.values()], [("Tiny Hello", "installed")])
        save = os.path.join(os.path.dirname(self.title_content()), "data"); os.makedirs(save)
        with open(os.path.join(save, "s.sav"), "wb") as f: f.write(b"save")
        gid = next(iter(g)); self.assertTrue(hook.library.remove(gid))
        self.put(svc, "3ds/tiny.3ds", cart); self.wait(hook)                  # copied again
        self.assertFalse(self.exists("3ds/tiny.3ds"))
        with open(os.path.join(save, "s.sav"), "rb") as f: self.assertEqual(f.read(), b"save")
        self.assertTrue(os.path.exists(os.path.join(self.title_content(), "00000000.app")))

    def test_encrypted_copy_is_refused_at_the_door(self):
        from usbbridge.files import FileService
        from usbbridge.gamecheck import GAME_CHECKS
        from usbbridge.wire import ProtocolError
        enc = bytearray(mkcart.cart(TID)); enc[0x200 + 0x188 + 7] = 0
        svc = FileService({"games": {"path": os.path.join(self.storage, "games")}}, checks=GAME_CHECKS)
        with self.assertRaises(ProtocolError):
            self.put(svc, "3ds/e.3ds", bytes(enc))
        self.assertFalse(self.exists("3ds/e.3ds"))


if __name__ == "__main__":
    unittest.main()
