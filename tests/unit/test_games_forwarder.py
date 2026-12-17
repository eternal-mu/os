"""games/forwarder.py: one 3DS HOME tile per DS/DSi/.3dsx game. Title ids, the patched template (SMDH, title id, game id, hashes), and sync
(add, rebuild, remove). Removing a forwarder is destructive: those tests came first and every path fails safe. Synthetic content only (fwdhelp.py, mkcart.py)."""
import hashlib, json, os, shutil, struct, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "guest")); sys.path.insert(0, HERE)
import fwdhelp as T  # noqa: E402
import mkcart  # noqa: E402
from games import forwarder as F, fmt, install as I  # noqa: E402
from games.library import Library  # noqa: E402

Z = "0" * 32
GID = "0123456789abcdef"


def titles_conf():
    kv = {}
    for line in open(os.path.join(HERE, "..", "..", "settings-app", "titles.conf")):
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1); kv[k.strip()] = v.strip()
    return kv


def entry(gid, system="ds", title="Tiny", path=None, homebrew=True, icon=None):
    return {"id": gid, "system": system, "path": path or "%s/%s.nds" % (system, gid), "title": title, "icon": icon, "homebrew": homebrew}


class TitleIds(unittest.TestCase):
    def test_range_is_the_one_titles_conf_documents(self):
        kv = titles_conf()
        self.assertEqual((F.LOW_FIRST, F.LOW_LAST), (int(kv["forwarder_unique_first"], 16) << 8, (int(kv["forwarder_unique_last"], 16) << 8) | 0xFF))
        self.assertEqual(kv["high"], F.HI)
        applets = (int(kv["unique_first"], 16), int(kv["unique_last"], 16))
        self.assertGreater(int(kv["forwarder_unique_first"], 16), applets[1])         # never overlaps the applets' range

    def test_stable_in_range_and_application_titles(self):
        a = F.title_id(GID)
        self.assertEqual(a, F.title_id(GID))
        self.assertRegex(a, r"^0004000000D5[CDEF][0-9A-F]{3}$")
        self.assertTrue(F.in_range(a))
        self.assertNotEqual(F.title_id(GID), F.title_id("fedcba9876543210"))

    def test_collision_probes_to_a_free_id_and_stays_stable_for_the_taker(self):
        a = F.title_id(GID)
        b = F.title_id(GID, taken={a})
        self.assertNotEqual(a, b)
        self.assertTrue(F.in_range(b))

    def test_full_range_raises(self):
        taken = {"0004000000%06X" % n for n in range(F.LOW_FIRST, F.LOW_LAST + 1)}
        with self.assertRaises(F.ForwarderError):
            F.title_id(GID, taken=taken)

    def test_in_range_rejects_everything_else(self):
        for t in ("0004000000D5B100", "0004000000D5B1FF", "00040000000DD001", "0004001000D5C000", "0004000000D60000", "", "zz", None, "0004000000d5c000"):
            self.assertFalse(F.in_range(t), t)


class Icons(unittest.TestCase):
    def test_png_roundtrip_of_our_own_writer(self):
        px = bytes([10, 20, 30, 255] * 4)
        self.assertEqual(F.png_rgba(fmt.png(2, 2, px)), (2, 2, px))
        self.assertIsNone(F.png_rgba(b"not a png"))
        self.assertIsNone(F.png_rgba(b""))

    def test_smdh_patch_sets_every_language_and_the_icon(self):
        red = fmt.png(32, 32, bytes([255, 0, 0, 255]) * 1024)
        out = F.smdh_patch(T.smdh(), "My Game", red)
        self.assertEqual(len(out), 0x36C0)
        self.assertEqual(out[:4], b"SMDH")
        title, icon = fmt.smdh_info(out)
        self.assertEqual(title, "My Game")
        w, h, px = F.png_rgba(icon)
        self.assertEqual((w, h), (48, 48))
        self.assertEqual(px[(24 * 48 + 24) * 4:(24 * 48 + 24) * 4 + 4], bytes([255, 0, 0, 255]))     # centre: the game's red
        self.assertEqual(px[0:4], bytes([255, 255, 255, 255]))                                         # the 8 px margin around a 32x32 icon is white
        for lang in range(16):
            b = 8 + lang * 0x200
            self.assertEqual(out[b + 0x180:b + 0x200].decode("utf-16-le").rstrip("\0"), "EternalOS")      # publisher
            self.assertEqual(out[b:b + 0x80].decode("utf-16-le").rstrip("\0"), "My Game")
        small = struct.unpack_from("<2H", out, 0x2040 + 24 * 24 * 2 // 2)[0]
        self.assertTrue(small >> 11 > 25)                                                              # the small icon is red too

    def test_no_icon_keeps_the_templates_icon_and_titles_are_clipped(self):
        out = F.smdh_patch(T.smdh(), "x" * 200, None)
        self.assertEqual(out[0x24C0:], T.smdh()[0x24C0:])
        self.assertEqual(len(out), 0x36C0)
        t = out[8:8 + 0x80].decode("utf-16-le").rstrip("\0")
        self.assertEqual(len(t), 0x3F)          # 0x80 bytes hold 64 UTF-16 units; the last is the terminator
        self.assertEqual(fmt.smdh_info(F.smdh_patch(T.smdh(), "a\nb", None))[0], "a b")   # a title is one line

    def test_transparent_pixels_become_white(self):
        px = bytes([0, 0, 0, 0] * 1024)
        out = F.smdh_patch(T.smdh(), "t", fmt.png(32, 32, px))
        _, _, p = F.png_rgba(fmt.smdh_info(out)[1])
        self.assertEqual(p[(24 * 48 + 24) * 4:(24 * 48 + 24) * 4 + 4], bytes([255, 255, 255, 255]))


class Build(unittest.TestCase):
    def build(self, tmpl=None, **kw):
        a = dict(tid="0004000000D5C123", gid=GID, mode="dsi", title="Tiny", icon_png=None)
        a.update(kw)
        return F.build(T.template() if tmpl is None else tmpl, a["tid"], a["gid"], a["mode"], a["title"], a["icon_png"])

    def test_title_ids_and_the_exheader_follow_the_new_id(self):
        out = self.build()
        h, ex, files, ef = T.files(out)
        want = int("0004000000D5C123", 16)
        self.assertEqual(struct.unpack_from("<Q", h, 0x108)[0], want)
        self.assertEqual(struct.unpack_from("<Q", h, 0x118)[0], want)
        self.assertEqual(struct.unpack_from("<Q", ex, 0x1C8)[0], want)
        self.assertEqual(struct.unpack_from("<Q", ex, 0x200)[0], want)
        self.assertEqual(h[0x160:0x180], T.sha(ex[:0x400]))

    def test_game_id_and_mode_are_in_the_marker_and_nothing_else_moved(self):
        t = T.template()
        out = self.build(t)
        self.assertEqual(len(out), len(t))
        code = T.files(out)[2][".code"]
        self.assertEqual(code.count(b"DSFWD001" + GID.encode() + b"dsi\0\0\0\0\0"), 1)
        self.assertEqual(code.count(b"?" * 16), 0)
        a = T.files(t)[2][".code"]
        self.assertEqual(sum(1 for x, y in zip(a, code) if x != y) <= 24, True)

    def test_hashes_stay_consistent(self):
        out = self.build(icon_png=fmt.png(32, 32, bytes([0, 0, 255, 255]) * 1024))
        h, ex, files, ef = T.files(out)
        for i, n in enumerate((".code", "banner", "icon")):
            self.assertEqual(ef[0xC0 + 0x20 * (9 - i):0xC0 + 0x20 * (10 - i)], T.sha(files[n]), n)
        self.assertEqual(h[0x1C0:0x1E0], T.sha(ef))

    def test_result_is_an_installable_title_with_our_name_and_icon(self):
        out = self.build(title="Tiny Tile", icon_png=fmt.png(32, 32, bytes([0, 0, 255, 255]) * 1024))
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "f.cxi"); open(p, "wb").write(out)
            pl = I.plan(p)
            self.assertEqual(pl["tid"].hex().upper(), "0004000000D5C123")
            info = fmt.inspect(p, "3ds")
            self.assertEqual(info["title"], "Tiny Tile")
        finally:
            shutil.rmtree(d)

    def test_refuses_what_it_cannot_patch(self):
        for why, t in (("no marker", T.template(marks=0)), ("two markers", T.template(marks=2)), ("encrypted", T.template(nocrypto=False)),
                       ("no icon file", T.template(with_icon=False)), ("not an NCCH", b"\0" * 0x1000), ("empty", b"")):
            with self.assertRaises(F.ForwarderError, msg=why):
                self.build(t)

    def test_refuses_bad_arguments(self):
        for kw in ({"tid": "0004000000D5B100"}, {"tid": "nope"}, {"gid": "short"}, {"gid": "Z" * 16}, {"mode": "psp"}, {"mode": ""}):
            with self.assertRaises(F.ForwarderError, msg=str(kw)):
                self.build(**kw)


class ThreeDsxInfo(unittest.TestCase):
    """A .3dsx carries its SMDH after the header (3dbrew 3DSX: extended header: SMDH offset and size at 0x20 and 0x24): the tile gets its title and icon."""
    def make(self, smdh_bytes, ext=True):
        hdr = struct.pack("<4sHHIIIIII", b"3DSX", 0x2C if ext else 0x20, 0x24, 0, 0, 16, 0, 0, 0)[:0x20]
        hdr = hdr.ljust(0x20, b"\0") + (struct.pack("<III", 0x2C, len(smdh_bytes), 0) if ext else b"")
        return hdr + smdh_bytes + b"\0" * 64

    def inspect(self, data):
        d = tempfile.mkdtemp()
        try:
            p = os.path.join(d, "Hello World.3dsx"); open(p, "wb").write(data)
            return fmt.inspect(p, "3ds")
        finally:
            shutil.rmtree(d)

    def test_title_and_icon_come_from_the_smdh(self):
        info = self.inspect(self.make(mkcart.smdh("Hello Brew", 0x001F)))
        self.assertEqual((info["title"], info["homebrew"]), ("Hello Brew", True))
        self.assertEqual(F.png_rgba(info["icon"])[2][:4], bytes([0, 0, 255, 255]))

    def test_without_an_smdh_or_with_a_damaged_one_it_is_the_file_name(self):
        for data in (self.make(b"", ext=False), self.make(b"\0" * 100), self.make(mkcart.smdh("x")[:0x100]), b"3DSX", b"3DSX" + b"\xff" * 40):
            info = self.inspect(data)
            self.assertEqual((info["title"], info["icon"], info["homebrew"]), ("Hello World", None, True))


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.storage, self.user = os.path.join(self.t, "eternalos"), os.path.join(self.t, "azahar")
        for s in ("3ds", "ds", "dsi"):
            os.makedirs(os.path.join(self.storage, "games", s))
        self.template = os.path.join(self.t, "forwarder.cxi")
        open(self.template, "wb").write(T.template())
        self.az = I.Azahar(self.user)
        self.logs = []
        self.fw = F.Forwarders(self.storage, self.az, self.template, log=self.logs.append)

    def tearDown(self):
        shutil.rmtree(self.t)

    def state(self):
        return json.load(open(os.path.join(self.storage, "state", "forwarders.json")))

    def tid_of(self, gid):
        return self.state()["forwarders"][gid]["title_id"]

    def installed(self, tid):
        return os.path.exists(os.path.join(self.az.content_dir(tid), "00000000.app"))

    def sync(self, games, roots_ok=True):
        return self.fw.sync({e["id"]: e for e in games}, roots_ok=roots_ok)


class Wanted(Base):
    def test_which_entries_get_a_tile_and_which_folder(self):
        games = {
            "a": entry("a", "ds"), "b": entry("b", "dsi"),
            "c": entry("c", "3ds", path="3ds/x.3dsx"),
            "d": dict(entry("d", "3ds", path="3ds/y.3ds"), install={"state": "installed", "title_id": "0004000000DD0001"}),
            "e": dict(entry("e", "ds"), path=None),                                # no file: nothing to run
        }
        w = F.wanted(games)
        self.assertEqual({k: (v["mode"], v["folder"]) for k, v in w.items()}, {"a": ("ds", "DS"), "b": ("dsi", "DS"), "c": ("3ds", "Homebrew")})
        self.assertEqual(F.homebrew_titles(games), {"0004000000DD0001": "Homebrew"} if games["d"]["homebrew"] else {})


class Sync(Base):
    def test_install_keeps_preexisting_files_in_the_legacy_staging_folder(self):
        old = os.path.join(self.user, "eternalos-fwd")
        os.makedirs(old)
        note = os.path.join(old, "my notes.txt")
        with open(note, "w") as f:
            f.write("keep")

        gid = "a" * 16
        self.assertEqual(self.sync([entry(gid, "ds")])["added"], [gid])
        with open(note) as f:
            self.assertEqual(f.read(), "keep")
        self.assertEqual(os.listdir(self.user).count("eternalos-fwd"), 1)

    def test_ds_dsi_and_3dsx_each_get_an_installed_forwarder(self):
        r = self.sync([entry("a" * 16, "ds", "Alpha"), entry("b" * 16, "dsi", "Beta"), entry("c" * 16, "3ds", "Gamma", path="3ds/g.3dsx")])
        self.assertEqual(sorted(r["added"]), ["a" * 16, "b" * 16, "c" * 16])
        tids = {g: self.tid_of(g) for g in r["added"]}
        self.assertEqual(len(set(tids.values())), 3)
        for g, t in tids.items():
            self.assertTrue(F.in_range(t))
            self.assertTrue(self.installed(t), g)
            self.assertTrue(I.verify(self.az, self.state()["forwarders"][g]["install"]))
            self.assertTrue(self.az.ticket_names(t))
        app = lambda g: open(os.path.join(self.az.content_dir(tids[g * 16]), "00000000.app"), "rb").read()
        self.assertIn(b"DSFWD001" + b"b" * 16 + b"dsi\0\0\0\0\0", app("b"))
        self.assertIn(b"DSFWD001" + b"c" * 16 + b"3ds\0\0\0\0\0", app("c"))
        self.assertIn(b"DSFWD001" + b"a" * 16 + b"ds\0\0\0\0\0\0", app("a"))
        self.assertEqual({k: v["folder"] for k, v in self.fw.tiles().items()}, {tids["a" * 16]: "DS", tids["b" * 16]: "DS", tids["c" * 16]: "Homebrew"})

    def test_steady_state_does_nothing_and_keeps_the_title_id(self):
        g = [entry("a" * 16, "ds", "Alpha")]
        t = self.sync(g)["added"] and self.tid_of("a" * 16)
        r = self.sync(g)
        self.assertEqual((r["added"], r["removed"], r["errors"]), ([], [], {}))
        self.assertEqual(self.tid_of("a" * 16), t)

    def test_a_changed_title_rebuilds_the_same_title_in_place(self):
        self.sync([entry("a" * 16, "ds", "Alpha")])
        t = self.tid_of("a" * 16)
        r = self.sync([entry("a" * 16, "ds", "Alpha Two")])
        self.assertEqual((r["added"], r["updated"]), ([], ["a" * 16]))
        self.assertEqual(self.tid_of("a" * 16), t)
        self.assertTrue(I.verify(self.az, self.state()["forwarders"]["a" * 16]["install"]))

    def test_saves_of_nothing_are_ever_touched_the_data_dir_stays(self):
        self.sync([entry("a" * 16, "ds")])
        t = self.tid_of("a" * 16)
        d = os.path.join(self.az.title_dir(t), "data"); os.makedirs(d); open(os.path.join(d, "s"), "w").write("x")
        self.sync([])
        self.assertFalse(self.installed(t))
        self.assertTrue(os.path.exists(os.path.join(d, "s")))

    def test_removed_game_removes_its_forwarder_and_ticket_and_record(self):
        self.sync([entry("a" * 16, "ds"), entry("b" * 16, "ds")])
        ta, tb = self.tid_of("a" * 16), self.tid_of("b" * 16)
        r = self.sync([entry("b" * 16, "ds")])
        self.assertEqual(r["removed"], ["a" * 16])
        self.assertFalse(self.installed(ta)); self.assertEqual(self.az.ticket_names(ta), [])
        self.assertTrue(self.installed(tb))
        self.assertNotIn("a" * 16, self.state()["forwarders"])

    def test_title_ids_do_not_collide_with_an_installed_title(self):
        first = F.title_id("a" * 16)
        os.makedirs(self.az.content_dir(first))          # some other title already sits on our first choice
        open(os.path.join(self.az.content_dir(first), "00000000.app"), "wb").write(b"theirs")
        r = self.sync([entry("a" * 16, "ds")])
        self.assertEqual(r["added"], ["a" * 16])
        self.assertNotEqual(self.tid_of("a" * 16), first)
        self.assertEqual(open(os.path.join(self.az.content_dir(first), "00000000.app"), "rb").read(), b"theirs")

    def test_over_the_home_limit_new_forwarders_are_skipped_and_recorded(self):
        fw = F.Forwarders(self.storage, self.az, self.template, log=self.logs.append, capacity=lambda: 2)
        g = {e["id"]: e for e in (entry("a" * 16, "ds"), entry("b" * 16, "ds"), entry("c" * 16, "ds"))}
        r = fw.sync(g, roots_ok=True)
        self.assertEqual(len(r["added"]), 2)
        self.assertEqual(r["over_limit"], ["c" * 16])
        self.assertEqual(self.state()["over_limit"], ["c" * 16])
        r2 = fw.sync(g, roots_ok=True)                    # still over: still recorded, nothing added
        self.assertEqual((r2["added"], r2["over_limit"]), ([], ["c" * 16]))
        g.pop("a" * 16)                                   # room again: the skipped one gets its tile
        r3 = fw.sync(g, roots_ok=True)
        self.assertEqual((r3["removed"], r3["added"], r3["over_limit"]), (["a" * 16], ["c" * 16], []))

    def test_a_template_that_cannot_be_patched_is_an_error_not_a_crash(self):
        open(self.template, "wb").write(T.template(marks=0))
        r = self.sync([entry("a" * 16, "ds")])
        self.assertEqual((r["added"], list(r["errors"])), ([], ["a" * 16]))

    def test_no_template_means_no_forwarders_and_no_removals(self):
        self.sync([entry("a" * 16, "ds")]); t = self.tid_of("a" * 16)
        fw = F.Forwarders(self.storage, self.az, os.path.join(self.t, "missing.cxi"), log=self.logs.append)
        r = fw.sync({}, roots_ok=True)
        self.assertEqual((r["added"], r["errors"]), ([], {}))
        self.assertEqual(r["removed"], ["a" * 16])          # removal never needs the template
        self.assertFalse(self.installed(t))


class RemoveFailsSafe(Base):
    """The destructive side: only a record of our own, in our range, whose content still matches, is ever removed."""
    def setUp(self):
        super().setUp()
        self.sync([entry("a" * 16, "ds")])
        self.t_a = self.tid_of("a" * 16)

    def test_empty_card_listing_is_not_a_reason_to_remove_when_the_folders_are_missing(self):
        r = self.sync([], roots_ok=False)                  # card not mounted: the scan saw nothing
        self.assertEqual(r["removed"], [])
        self.assertTrue(self.installed(self.t_a))

    def test_corrupt_or_foreign_state_removes_nothing(self):
        p = os.path.join(self.storage, "state", "forwarders.json")
        for junk in (b"", b"{", b"[]", b'{"schema": 9, "forwarders": {}}', b'{"schema": 1, "forwarders": []}', b'{"schema": 1, "forwarders": {"a": 5}}'):
            open(p, "wb").write(junk)
            self.assertEqual(self.sync([])["removed"], [], junk)
            self.assertTrue(self.installed(self.t_a), junk)

    def test_a_record_pointing_outside_our_range_is_never_removed(self):
        other = "0004000000DD0001"                           # an installed 3DS game's title id
        installed = os.path.join(self.t, "g.3ds"); open(installed, "wb").write(mkcart.cart(0x0004000000DD0001, "Other"))
        rec = I.install(self.az, installed, {})
        st = self.state(); st["forwarders"]["b" * 16] = {"title_id": other, "mode": "ds", "folder": "DS", "title": "x", "sig": "x", "install": dict(rec, state="installed")}
        json.dump(st, open(os.path.join(self.storage, "state", "forwarders.json"), "w"))
        r = self.sync([entry("a" * 16, "ds")])
        self.assertEqual(r["removed"], [])
        self.assertTrue(os.path.exists(os.path.join(self.az.content_dir(other), "00000000.app")))
        self.assertTrue(self.az.ticket_names(other))

    def test_content_that_no_longer_matches_is_kept(self):
        open(os.path.join(self.az.content_dir(self.t_a), "00000000.app"), "ab").write(b"changed")
        r = self.sync([])
        self.assertEqual(r["removed"], [])
        self.assertTrue(self.installed(self.t_a))
        self.assertIn("a" * 16, self.state()["forwarders"])  # kept on record: retried when it matches again

    def test_a_record_whose_id_differs_from_the_titles_own_is_kept(self):
        st = self.state(); st["forwarders"]["a" * 16]["install"]["title_id"] = "0004000000D5C7FF"
        json.dump(st, open(os.path.join(self.storage, "state", "forwarders.json"), "w"))
        self.assertEqual(self.sync([])["removed"], [])
        self.assertTrue(self.installed(self.t_a))


class LibraryIntegration(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.storage, self.user = os.path.join(self.t, "eternalos"), os.path.join(self.t, "azahar")
        for s in ("3ds", "ds", "dsi"):
            os.makedirs(os.path.join(self.storage, "games", s))
        self.template = os.path.join(self.t, "forwarder.cxi"); open(self.template, "wb").write(T.template())
        self.lib = Library(self.storage, self.user, settle=0, log=lambda m: None, forwarder_template=self.template)
        self.az = I.Azahar(self.user)

    def tearDown(self):
        shutil.rmtree(self.t)

    def test_copying_a_nds_creates_a_forwarder_and_deleting_it_removes_it(self):
        p = os.path.join(self.storage, "games", "ds", "t.nds"); open(p, "wb").write(mkcart.nds("Tiny Nds"))
        r = self.lib.sync()
        gid = r["added"][0]
        self.assertEqual(r["forwarders"]["added"], [gid])
        st = json.load(open(os.path.join(self.storage, "state", "forwarders.json")))
        tid = st["forwarders"][gid]["title_id"]
        self.assertTrue(os.path.exists(os.path.join(self.az.content_dir(tid), "00000000.app")))
        self.assertTrue(os.path.exists(p))                    # a DS game's file is never touched
        app = os.path.join(self.t, "app.cxi"); shutil.copy(os.path.join(self.az.content_dir(tid), "00000000.app"), app)
        self.assertEqual(fmt.inspect(app, "3ds")["title"], "Tiny Nds")           # the tile carries the game's own title
        os.unlink(p)
        r2 = self.lib.sync()
        self.assertEqual(r2["forwarders"]["removed"], [gid])
        self.assertFalse(os.path.exists(os.path.join(self.az.content_dir(tid), "00000000.app")))

    def test_layout_tiles_are_the_forwarders_and_installed_homebrew_by_folder(self):
        open(os.path.join(self.storage, "games", "ds", "t.nds"), "wb").write(mkcart.nds("Tiny Nds"))
        open(os.path.join(self.storage, "games", "3ds", "c.3ds"), "wb").write(mkcart.cart(0x0004000000DD0001, "Tiny Hello"))
        self.lib.sync()
        tiles = self.lib.layout_tiles()
        st = json.load(open(os.path.join(self.storage, "state", "forwarders.json")))
        (ftid,) = [r["title_id"] for r in st["forwarders"].values()]
        self.assertEqual(tiles, {int(ftid, 16): "DS", 0x0004000000DD0001: "Homebrew"})

    def test_cli_folders_once_files_the_listed_tiles(self):
        sys.path.insert(0, os.path.join(HERE, "..", "..", "tools"))
        import home_layout as hl
        from games import __main__ as cli
        hl.FILE_INTO_FOLDERS = True; self.addCleanup(setattr, hl, "FILE_INTO_FOLDERS", False)
        open(os.path.join(self.storage, "games", "ds", "t.nds"), "wb").write(mkcart.nds("Tiny Nds"))
        self.lib.sync()
        (ftid,) = [int(r["title_id"], 16) for r in json.load(open(os.path.join(self.storage, "state", "forwarders.json")))["forwarders"].values()]
        z = "0" * 32
        sp = os.path.join(self.user, "sdmc", "Nintendo 3DS", z, z, "extdata", "00000000", "0000008F", "user")
        lp = os.path.join(self.user, "nand", "data", z, "sysdata", "0002008F", "00000000")
        os.makedirs(sp); os.makedirs(lp)
        from test_home_layout import fsave, flauncher, SYS
        open(os.path.join(sp, "SaveData.dat"), "wb").write(fsave([ftid], [6]))
        open(os.path.join(lp, "Launcher.dat"), "wb").write(flauncher(SYS, [0, 2, 3, 4, 5]))
        self.assertEqual(cli.main(["--storage", self.storage, "--azahar", self.user, "folders", "--once"]), 0)
        self.assertEqual(len(hl.folders(open(os.path.join(lp, "Launcher.dat"), "rb").read())), 1)

    def test_an_unmounted_card_does_not_remove_forwarders(self):
        p = os.path.join(self.storage, "games", "ds", "t.nds"); open(p, "wb").write(mkcart.nds("Tiny Nds"))
        self.lib.sync()
        shutil.rmtree(os.path.join(self.storage, "games"))     # the tree is gone (card not mounted)
        r = self.lib.sync()
        self.assertEqual(r["forwarders"]["removed"], [])

    def test_without_a_template_the_library_works_as_before(self):
        lib = Library(self.storage, self.user, settle=0, log=lambda m: None, forwarder_template=os.path.join(self.t, "none.cxi"))
        open(os.path.join(self.storage, "games", "ds", "t.nds"), "wb").write(mkcart.nds("Tiny Nds"))
        r = lib.sync()
        self.assertEqual(len(r["added"]), 1)
        self.assertEqual(r["forwarders"]["added"], [])


class Wiring(unittest.TestCase):
    REPO = os.path.join(HERE, "..", "..")

    def read(self, *p):
        with open(os.path.join(self.REPO, *p)) as f:
            return f.read()

    def test_the_folder_service_runs_the_cli_after_home_and_is_enabled(self):
        unit = self.read("stage", "overlay", "etc", "systemd", "system", "eternalos-games-folders.service")
        self.assertIn("-m games --storage /storage/eternalos --azahar /home/kiosk/.local/share/azahar-emu folders", unit)
        self.assertIn("After=kiosk.service", unit)
        self.assertIn("eternalos-games-folders.service", self.read("stage", "customize.sh"))

    def test_the_image_ships_the_template_where_the_library_looks(self):
        b = self.read("image", "build-system.sh")
        self.assertIn("/usr/share/eternalos/forwarder", b)
        self.assertEqual(F.DEFAULT_TEMPLATE, "/usr/share/eternalos/forwarder/forwarder.tpl")
        self.assertIn("forwarder.tpl", b)

    def test_the_marker_the_app_carries_is_the_one_the_patcher_looks_for(self):
        c = self.read("forwarder", "source", "main.c")
        self.assertIn('"%s' % F.MAGIC.decode() + '?' * 24 + '"', c)
        self.assertEqual(F.MARK_LEN, 32)


if __name__ == "__main__":
    unittest.main()
