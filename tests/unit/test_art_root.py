"""The art root (<storage>/art/<game id>/{icon.png,banner.png}): what fills a game's missing art, the bridge's ART verb (which games lack which slot)
and the write rules for a put into the `art` root. Dummy files only. Design: docs/usb-bridge.md (ART), docs/classic-consoles.md (Art slot)."""
import json, os, shutil, struct, sys, tempfile, unittest, zlib

HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("..", "../guest", "."):
    sys.path.insert(0, os.path.join(HERE, p))
import fwdhelp as T  # noqa: E402
import mkcart  # noqa: E402
from games import art as A, fmt, forwarder as F, install as I, index as X  # noqa: E402
from games.library import Library  # noqa: E402
from usbbridge.artcheck import ART_CHECKS  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge, ProtocolError  # noqa: E402
from usbbridge.wire import CMD, ERR  # noqa: E402

GID = "a" * 16
ROOT = os.path.join(HERE, "..", "..")


def solid(w, h, ct=6, filt=0):
    """A valid 8-bit PNG (RGBA ct 6 or RGB ct 2), every row with PNG filter `filt` (0 none, 1 sub, 2 up) over a flat colour."""
    bpp = 4 if ct == 6 else 3
    raw = b""
    prev = bytes(w * bpp)
    for y in range(h):
        row = bytes([(10 + x) % 256 for x in range(w * bpp)])
        if filt == 0:
            enc = row
        elif filt == 1:
            enc = bytes((row[i] - (row[i - bpp] if i >= bpp else 0)) % 256 for i in range(len(row)))
        else:
            enc = bytes((row[i] - prev[i]) % 256 for i in range(len(row)))
        raw += bytes([filt]) + enc
        prev = row

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, ct, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return path


class Card(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.storage, self.user = os.path.join(self.t, "eternalos"), os.path.join(self.t, "azahar")
        for s in ("3ds", "ds", "dsi"):
            os.makedirs(os.path.join(self.storage, "games", s))
        self.lib = Library(self.storage, self.user, settle=0, log=lambda m: None, forwarder_template=self.tpl())

    def tpl(self):
        p = os.path.join(self.t, "f.cxi")
        write(p, T.template())
        return p

    def tearDown(self):
        shutil.rmtree(self.t)

    def game(self, rel, data):
        return write(os.path.join(self.storage, "games", rel), data)

    def art(self, gid, name, data):
        return write(os.path.join(self.storage, "art", gid, name), data)

    def one(self):
        return next(iter(self.lib.games().values()))


class ArtModule(unittest.TestCase):
    def test_png_dims_per_slot(self):
        self.assertTrue(A.valid("icon", solid(48, 48)))
        self.assertTrue(A.valid("icon", solid(32, 32, ct=2)))
        self.assertFalse(A.valid("icon", solid(49, 48)))
        self.assertFalse(A.valid("icon", solid(0, 0)[:30]))
        self.assertTrue(A.valid("banner", solid(256, 128)))
        self.assertFalse(A.valid("banner", solid(255, 128)))
        self.assertFalse(A.valid("icon", b"GIF89a" + b"\0" * 60))
        self.assertFalse(A.valid("poster", solid(48, 48)))

    def test_a_filtered_png_from_a_browser_decodes(self):
        for f in (1, 2):
            for ct in (6, 2):
                px = F.png_rgba(solid(8, 8, ct, f))
                self.assertIsNotNone(px, (f, ct))
                self.assertEqual(px[:2], (8, 8))
                self.assertEqual(px[2][:4], bytes([10, 11, 12, 13]) if ct == 6 else bytes([10, 11, 12, 255]))


class IndexAndTiles(Card):
    def test_a_game_with_no_icon_of_its_own_takes_the_art_icon_on_its_tile(self):
        spec = {"mode": "ds", "folder": "DS", "title": "x", "icon": None}
        fw = self.lib.fw
        self.assertIsNone(fw._icon(spec, GID))
        self.art(GID, "icon.png", solid(48, 48))
        self.assertEqual(fw._icon(spec, GID), solid(48, 48))
        self.assertEqual(fw._icon(dict(spec, mode="3ds"), GID), solid(48, 48))

    def test_a_games_own_icon_always_wins_over_art(self):
        write(os.path.join(self.storage, "state", "games-icons/x.png"), solid(48, 48, 6, 0))
        self.art(GID, "icon.png", solid(32, 32))
        spec = {"mode": "ds", "folder": "DS", "title": "x", "icon": "games-icons/x.png"}
        self.assertEqual(self.lib.fw._icon(spec, GID), solid(48, 48, 6, 0))

    def test_an_art_banner_is_used_only_where_there_is_no_own_icon(self):
        self.art(GID, "banner.png", solid(256, 128))
        self.assertEqual(self.lib.fw._banner({"mode": "ds", "icon": None}, GID)[:2], (256, 128))
        self.assertIsNone(self.lib.fw._banner({"mode": "ds", "icon": "games-icons/x.png"}, GID))

    def test_the_index_records_which_art_slots_are_filled_and_notices_arrival(self):
        self.game("ds/t.nds", mkcart.nds("Tiny Nds"))
        self.lib.sync()
        e = self.one()
        self.assertEqual(e.get("art") or [], [])
        old = self.lib.games()
        self.art(e["id"], "icon.png", solid(48, 48))
        self.art(e["id"], "banner.png", solid(255, 128))      # wrong size: not counted
        r = self.lib.sync()
        self.assertEqual(self.one()["art"], ["icon"])
        self.assertEqual(r["changed"], [e["id"]])
        self.assertEqual(X.diff(old, self.lib.games())["changed"], [e["id"]])

    def test_an_art_icon_rebuilds_the_forwarder_of_an_iconless_game(self):
        self.game("3ds/h.3dsx", b"3DSX" + b"\0" * 60)         # homebrew without an icon
        self.lib.sync()
        e = self.one()
        if e.get("icon"):
            self.skipTest("fixture has an icon")
        before = self.lib.fw.load().get(e["id"], {}).get("sig")
        self.art(e["id"], "icon.png", solid(48, 48))
        r = self.lib.sync()
        after = self.lib.fw.load().get(e["id"], {}).get("sig")
        self.assertNotEqual(before, after)
        self.assertIn(e["id"], r["forwarders"]["updated"] + r["forwarders"]["added"])

    def test_art_dir_can_be_set_apart_from_the_storage(self):
        lib = Library(self.storage, self.user, settle=0, log=lambda m: None, forwarder_template=self.tpl(), art_dir=os.path.join(self.t, "elsewhere"))
        write(os.path.join(self.t, "elsewhere", GID, "icon.png"), solid(48, 48))
        self.assertEqual(lib.fw._icon({"mode": "ds", "icon": None}, GID), solid(48, 48))


class Listing(Card):
    def test_lists_ids_system_title_and_missing_slots(self):
        self.game("ds/t.nds", mkcart.nds("Tiny Nds"))
        self.game("3ds/h.3dsx", b"3DSX" + b"\0" * 60)
        self.lib.sync()
        out = self.lib.art_status()
        self.assertEqual(out["total"], len(out["games"]))
        self.assertEqual(out["slots"]["icon"], {"file": "icon.png", "max_w": 48, "max_h": 48})
        self.assertEqual(out["slots"]["banner"], {"file": "banner.png", "w": 256, "h": 128})
        for g in out["games"]:
            self.assertEqual(sorted(g), ["id", "missing", "system", "title"])
            self.assertRegex(g["id"], r"^[0-9a-f]{16}$")

    def test_own_art_means_nothing_missing_and_art_fills_the_gap(self):
        self.game("ds/t.nds", mkcart.nds("Tiny Nds"))
        self.game("3ds/h.3dsx", b"3DSX" + b"\0" * 60)
        self.lib.sync()
        games = self.lib.games()
        own = [g for g in games.values() if g.get("icon")]
        bare = [g for g in games.values() if not g.get("icon")]
        listed = {g["id"]: g["missing"] for g in self.lib.art_status(include_all=True)["games"]}
        for g in own:
            self.assertEqual(listed[g["id"]], [])
        for g in bare:
            self.assertEqual(listed[g["id"]], ["icon", "banner"])
            self.art(g["id"], "icon.png", solid(48, 48))
        self.lib.sync()
        listed = {g["id"]: g["missing"] for g in self.lib.art_status(include_all=True)["games"]}
        for g in bare:
            self.assertEqual(listed[g["id"]], ["banner"])

    def test_by_default_only_games_with_something_missing_and_paging(self):
        for i in range(5):
            self.game("3ds/h%d.3dsx" % i, b"3DSX" + bytes([i]) * 60)
        self.lib.sync()
        full = self.lib.art_status()
        if not full["games"]:
            self.skipTest("fixture has icons")
        self.assertTrue(all(g["missing"] for g in full["games"]))
        page = self.lib.art_status(offset=1, limit=2)
        self.assertEqual([g["id"] for g in page["games"]], [g["id"] for g in full["games"][1:3]])
        self.assertEqual(page["total"], full["total"])

    def test_the_bridge_verb(self):
        self.assertEqual(CMD["ART"], 0x24)
        self.assertEqual(len(set(CMD.values())), len(CMD))
        seen = []
        b = Bridge(FileService({}), lambda: {}, art_fn=lambda **kw: seen.append(kw) or {"games": [], "total": 0, "slots": {}})
        self.assertEqual(json.loads(b.handle(CMD["ART"], b"{}"))["total"], 0)
        self.assertEqual(seen[-1], {"offset": 0, "limit": 200, "include_all": False})
        b.handle(CMD["ART"], json.dumps({"offset": 3, "limit": 7, "all": True}).encode())
        self.assertEqual(seen[-1], {"offset": 3, "limit": 7, "include_all": True})
        self.assertTrue(json.loads(b.handle(CMD["INFO"], b""))["art"])

    def test_the_verb_refuses_bad_requests_and_is_unsupported_without_art(self):
        b = Bridge(FileService({}), lambda: {}, art_fn=lambda **kw: {})
        for bad in (b"[]", b'{"limit":0}', b'{"limit":501}', b'{"offset":-1}', b'{"all":"yes"}', b'{"limit":true}'):
            with self.assertRaises(ProtocolError, msg=bad) as e:
                b.handle(CMD["ART"], bad)
            self.assertEqual(e.exception.code, ERR["BAD_REQUEST"], bad)
        none = Bridge(FileService({}), lambda: {})
        with self.assertRaises(ProtocolError) as e:
            none.handle(CMD["ART"], b"{}")
        self.assertEqual(e.exception.code, ERR["UNSUPPORTED"])
        self.assertFalse(json.loads(none.handle(CMD["INFO"], b""))["art"])


class Hook(unittest.TestCase):
    def test_a_copy_into_the_art_root_triggers_a_games_sync(self):
        import threading
        from usbbridge.usbd import GamesSync
        ran = threading.Event()

        class Lib:
            def sync(self, settle=None):
                ran.set()
                return {}
        h = GamesSync(Lib(), lambda m: None)
        h("music", "x", "put")
        self.assertFalse(ran.wait(0.2))
        h("art", GID + "/icon.png", "put")
        self.assertTrue(ran.wait(2))


class Writes(unittest.TestCase):
    """A put into the `art` root: <game id>/<slot>.png only, a real PNG of the slot's size, 1 MiB at most; everything else refused (GAME_REFUSED, nothing left behind)."""
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.root = os.path.join(self.t, "art")
        os.makedirs(self.root)                      # first boot creates it (sysbridge/firstboot.py TREE)
        self.fs = FileService({"art": {"path": self.root}}, checks=ART_CHECKS)

    def tearDown(self):
        shutil.rmtree(self.t)

    def put(self, path, data, size=None):
        h, _ = self.fs.put_begin("art", path, len(data) if size is None else size, zlib.crc32(data))
        try:
            self.fs.put_chunk(h, 0, data)
            self.fs.put_end(h)
        except ProtocolError:
            raise

    def refused(self, path, data, size=None, code="GAME_REFUSED"):
        with self.assertRaises(ProtocolError) as e:
            self.put(path, data, size)
        self.assertEqual(e.exception.code, ERR[code], path)
        left = [os.path.join(d, n) for d, _, ns in os.walk(self.root) for n in ns]
        self.assertEqual(left, [], "nothing may remain: %s" % left)

    def test_the_two_slots_are_accepted(self):
        self.put(GID + "/icon.png", solid(48, 48))
        self.put(GID + "/banner.png", solid(256, 128))
        self.assertEqual(open(os.path.join(self.root, GID, "icon.png"), "rb").read(), solid(48, 48))

    def test_a_replacement_needs_overwrite_like_any_put(self):
        self.put(GID + "/icon.png", solid(48, 48))
        with self.assertRaises(ProtocolError) as e:
            self.put(GID + "/icon.png", solid(32, 32))
        self.assertEqual(e.exception.code, ERR["EXISTS"])

    def test_refuses_paths_outside_id_slash_slot(self):
        for p in ("icon.png", GID + "/other.png", GID + "/icon.jpg", GID + "/icon.png/x", GID + "/sub/icon.png", "a/b/c/icon.png",
                  "ABCDEF0123456789/icon.png", "a" * 15 + "/icon.png", "a" * 17 + "/icon.png", "g" * 16 + "/icon.png", GID + "/ICON.PNG", GID + "/.icon.png"):
            self.refused(p, solid(48, 48))

    def test_traversal_never_reaches_the_check_or_the_disk(self):
        for p in ("../icon.png", GID + "/../icon.png", "/" + GID + "/icon.png", "..", GID + "/..", GID + "/./icon.png", ""):
            with self.assertRaises(ProtocolError) as e:
                self.put(p, solid(48, 48))
            self.assertIn(e.exception.code, (ERR["BAD_PATH"], ERR["GAME_REFUSED"]), p)
        self.assertFalse(os.path.exists(os.path.join(self.t, "icon.png")))

    def test_refuses_what_is_not_a_png_of_the_slot_size(self):
        self.refused(GID + "/icon.png", b"not a png at all, just text" * 4)
        self.refused(GID + "/icon.png", b"GIF89a" + b"\0" * 80)
        self.refused(GID + "/icon.png", solid(49, 48))
        self.refused(GID + "/icon.png", solid(48, 100))
        self.refused(GID + "/banner.png", solid(48, 48))
        self.refused(GID + "/banner.png", solid(256, 129))
        self.refused(GID + "/icon.png", b"")
        self.refused(GID + "/icon.png", solid(48, 48)[:20])

    def test_refuses_an_interlaced_or_16_bit_png(self):
        def hdr(depth, ct, inter):
            b = bytearray(solid(48, 48))
            b[24], b[25], b[28] = depth, ct, inter
            return bytes(b)
        self.refused(GID + "/icon.png", hdr(16, 6, 0))
        self.refused(GID + "/icon.png", hdr(8, 3, 0))
        self.refused(GID + "/icon.png", hdr(8, 6, 1))

    def test_refuses_over_one_mebibyte_before_any_data(self):
        self.refused(GID + "/icon.png", b"", size=(1 << 20) + 1)

    def test_a_delete_of_a_slot_works_and_stays_inside(self):
        self.put(GID + "/icon.png", solid(48, 48))
        self.fs.delete("art", GID + "/icon.png")
        self.assertFalse(os.path.exists(os.path.join(self.root, GID, "icon.png")))
        with self.assertRaises(ProtocolError):
            self.fs.delete("art", "../x")


class Profiles(unittest.TestCase):
    def test_every_profile_has_the_art_root(self):
        for rel, key in (("stage/overlay/etc/eternalos/device.json", None), ("devices/rgds/device.json", None), ("devices/rgds/usb-bridge.json", None)):
            with open(os.path.join(ROOT, rel)) as f:
                roots = json.load(f)["usb_bridge"]["roots"]
            self.assertEqual(roots.get("art"), {"path": "/storage/eternalos/art"}, rel)

    def test_first_boot_creates_the_folder(self):
        sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
        import firstboot as fb
        self.assertIn("art", fb.TREE)


if __name__ == "__main__":
    unittest.main()
