"""Older-console games (docs/classic-consoles.md): detection by extension plus a header field check, the index entries, the generated icons and
titles, the forwarder tiles and their per-console folders, and Connect's copy check. Dummy files only (tests/guest/mkclassic.py); no game names."""
import json, os, shutil, struct, sys, tempfile, unittest, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("..", "../guest", "."):
    sys.path.insert(0, os.path.join(HERE, p))
import mkclassic as M  # noqa: E402
import fwdhelp as T  # noqa: E402
from games import consoles as C, fmt, index as X, forwarder as F, install as I  # noqa: E402
from games.library import Library  # noqa: E402
from usbbridge import gamecheck as GC  # noqa: E402


def write(d, name, data):
    p = os.path.join(d, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f:
        f.write(data)
    return p


class Detect(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def det(self, name, data):
        return C.detect(write(self.d, name, data))

    def test_each_system_by_extension_and_header(self):
        cases = [("a.nes", M.nes(), "nes"), ("a.gb", M.gb(), "gb"), ("a.gbc", M.gb(True), "gbc"), ("a.gba", M.gba(), "gba"),
                 ("a.sfc", M.snes(), "snes"), ("a.smc", M.snes(hirom=True), "snes"), ("a.md", M.md(), "md"), ("a.gen", M.md(), "md"),
                 ("a.pce", M.pce(), "pce"),
                 ("a.cso", M.cso(), "psp"), ("a.iso", M.disc(), "ps1"), ("b.iso", M.disc(raw=True), "ps1"), ("c.iso", M.disc(b"PSP GAME"), "psp"),
                 ("a.iso", M.sega_disc(), "saturn"), ("b.bin", M.sega_disc(raw=True), "saturn"), ("a.gdi", M.gdi(), None),
                 ("d.iso", M.sega_disc(b"SEGA SEGAKATANA "), None), ("a.cdi", b"\0" * (2 << 20), None)]   # Dreamcast is hidden in the beta (below)
        for name, data, want in cases:
            self.assertEqual(self.det(name, data), want, name)

    def test_psp_pbp_is_a_psp_game_but_a_ps1_pbp_is_not(self):
        self.assertEqual(self.det("EBOOT.PBP", M.pbp("psp")), "psp")
        self.assertEqual(self.det("g.pbp", M.pbp("psn")), "psp")
        self.assertIsNone(self.det("ps1.pbp", M.pbp("ps1")))
        self.assertIsNone(self.det("bad.pbp", M.pbp("bad")))
        self.assertIsNone(self.det("short.pbp", b"\0PBP\0\0\1\0" + bytes(8)))
        self.assertIsNone(self.det("empty.pbp", b""))
        self.assertIsNone(self.det("wrong.pbp", b"\x7fELF" + bytes(4096)))
        self.assertIn("pbp", C.ALL_EXTS)
        self.assertIn("pbp", GC.CLASSIC_EXT)

    def test_psp_pbp_with_the_psar_beyond_the_header_read(self):
        big = M.pbp("psn", 1 << 20)
        big = big[:36] + struct.pack("<I", (1 << 20) - 64) + big[40:(1 << 20) - 64] + b"NPUMDIMG" + bytes(56)
        self.assertEqual(self.det("big.pbp", big), "psp")
        ps1 = big[:(1 << 20) - 64] + b"PSISOIMG" + bytes(56)
        self.assertIsNone(self.det("big1.pbp", ps1))

    def test_light_cartridges_and_disc(self):
        cases = {
            "sms": ("sms", b"".ljust(0x7ff0, b"1") + b"TMR SEGA" + bytes(8)),
            "gg": ("gg", b"".ljust(0x1ff0, b"1") + b"TMR SEGA" + bytes(8)),
            "sg": ("sg1000", bytes(16384)), "a26": ("a26", bytes(4096)),
            "a78": ("a78", b"1ATARI7800" + bytes(16502)), "lnx": ("lynx", b"LYNX" + bytes(8192)),
            "ngp": ("ngp", b" COPYRIGHT BY SNK CORPORATION" + bytes(512)),
            "ngc": ("ngpc", b" LICENSED BY SNK CORPORATION" + bytes(7) + b"\x10" + bytes(512)),
            "ws": ("ws", bytes(131072)), "wsc": ("wsc", bytes(524288)),
            "col": ("coleco", bytes.fromhex("aa55") + bytes(8190)),
            "min": ("pokemini", bytes(0x2100) + b"MN" + bytes(32)),
            "mx1": ("msx", b"AB" + bytes(16382)), "int": ("intv", bytes(8192)),
            "iso": ("segacd", M.sega_disc(b"SEGADISCSYSTEM  ")),
        }
        for ext, (system, data) in cases.items():
            self.assertIn(ext, GC.CLASSIC_EXT)
            path = write(self.d, "Game." + ext.upper(), data)
            self.assertEqual(C._detect(path), system, ext)
            self.assertEqual(C.detect(path), system if system in C.SHOWN else None)
            self.assertIsNone(C._detect(write(self.d, "bad." + ext, b"junk")), ext)
        for ext in ("sms", "gg", "a78", "lnx", "ngp", "ngc", "min", "col", "mx1"):
            self.assertIsNone(C._detect(write(self.d, "bad." + ext, bytes(32768))), ext)

    def test_sega_cd_track_is_not_a_genesis_cartridge(self):
        raw = bytearray(M.sega_disc(b"SEGADISCSYSTEM  ", raw=True))
        raw[0x100:0x104] = b"SEGA"
        self.assertIsNone(C._detect(write(self.d, "disc.bin", raw)))
        cue = write(self.d, "disc.cue", b'FILE "disc.bin" BINARY\n TRACK 01 MODE1/2352\n')
        self.assertEqual(C._detect(cue), "segacd")

    def test_color_and_mono_pocket_headers_cannot_bypass_the_beta_gate(self):
        cart = bytearray(b" LICENSED BY SNK CORPORATION" + bytes(512))
        self.assertIsNone(self.det("mono.ngc", cart))
        cart[0x23] = 0x10
        self.assertEqual(self.det("color.ngpc", cart), "ngpc")

    def test_n64_is_hidden_in_the_beta_so_its_files_are_not_games(self):
        # mupen64plus' Rice plugin is desktop GL and segfaults on the RG DS (docs/classic-consoles.md, "Beta status"): the system stays in the table, nothing finds its files
        self.assertEqual(C.HIDDEN, {"n64", "lynx", "ngp", "coleco", "intv", "msx", "segacd", "dc"})
        for name, data in (("a.z64", M.n64()), ("a.v64", M.n64("v64")), ("a.n64", M.n64("n64"))):
            self.assertIsNone(self.det(name, data), name)
        self.assertEqual(C.SHOWN, tuple(s for s in C.SYSTEMS if s not in C.HIDDEN))

    def test_snes_copier_header_and_hirom_and_a_bin_that_is_a_megadrive_dump(self):
        self.assertEqual(self.det("a.smc", M.snes(copier=True)), "snes")
        self.assertEqual(self.det("a.sfc", M.snes(hirom=True, size=0x40000)), "snes")
        self.assertEqual(self.det("a.bin", M.md()), "md")                           # .bin needs the console-name field to be believed
        self.assertIsNone(self.det("b.bin", b"\0" * 0x20000))

    def test_wrong_headers_are_ignored(self):
        bad_gb = bytearray(M.gb()); bad_gb[0x14D] ^= 0xFF
        bad_gba = bytearray(M.gba()); bad_gba[0xBD] ^= 0xFF
        for name, data in (("a.nes", b"NOPE" + b"\0" * 100), ("a.nes", b""), ("a.gb", bytes(bad_gb)), ("a.gba", bytes(bad_gba)),
                           ("a.sfc", b"\0" * 0x20000), ("a.md", b"\0" * 0x20000), ("a.gb", b"short")):
            self.assertIsNone(self.det(name, data), name)

    def test_the_header_check_reads_fields_not_a_logo(self):
        src = open(os.path.join(HERE, "..", "..", "games", "consoles.py")).read()
        for needle in ("\\xce\\xed\\x66", "\\x24\\xff\\xae", "0xCEED"):                  # first bytes of the cartridge logo bitmaps: never embedded
            self.assertNotIn(needle, src)

    def test_the_dummy_gba_starts_with_the_entry_branch_the_core_needs(self):
        # found in the arm64 VM: mGBA's loader refuses a file whose first word is not the ARM entry branch (the header fields alone are not enough)
        self.assertEqual(M.gba()[:4], bytes([0x2E, 0, 0, 0xEA]))

    def test_the_dummy_gb_is_a_file_mgba_accepts(self):
        # found in the host RetroArch run (2026-12-16): mGBA's GBIsROM needs the first 4 logo bytes at 0x104; without them the load fails, RetroArch starts its own
        # dummy core and the top panel stays black while `pgrep retroarch` still passes: not a compositor or video-driver problem. Only those 4 bytes, not the logo.
        for color in (False, True):
            self.assertEqual(M.gb(color)[0x104:0x108], bytes([0xCE, 0xED, 0x66, 0x66]))

    def test_the_dummy_gb_shows_a_picture(self):
        # the VM check measures the viewport (Fit / Fill / Integer scale) from a screenshot: the dummy must draw something. Program at 0x150:
        # BGP = 0 (every shade white), LCDC = 0x91 (LCD and background on), then jr -2.
        b = M.gb()
        self.assertEqual(b[0x100:0x104], bytes([0x00, 0xC3, 0x50, 0x01]))
        self.assertEqual(b[0x150:0x15A], bytes([0x3E, 0x00, 0xE0, 0x47, 0x3E, 0x91, 0xE0, 0x40, 0x18, 0xFE]))

    def test_unknown_extension_and_missing_file(self):
        self.assertIsNone(self.det("a.txt", M.nes()))
        self.assertIsNone(C.detect(os.path.join(self.d, "nope.nes")))

    def test_zip_with_exactly_one_supported_file(self):
        self.assertEqual(self.det("z.zip", M.zipped("inner.nes", M.nes())), "nes")
        self.assertEqual(self.det("z2.zip", M.zipped("dir/inner.gba", M.gba())), "gba")

    def test_zip_with_two_files_or_a_bad_inner_header_or_garbage_is_ignored(self):
        self.assertIsNone(self.det("z.zip", M.zipped("a.nes", M.nes(), extra=[("b.nes", M.nes())])))
        self.assertIsNone(self.det("z.zip", M.zipped("a.nes", b"junk")))
        self.assertIsNone(self.det("z.zip", M.zipped("a.txt", b"hello")))
        self.assertIsNone(self.det("z.zip", b"not a zip at all"))
        self.assertEqual(self.det("z.zip", M.zipped("a.nes", M.nes(), extra=[("readme.txt", b"hi")])), "nes")   # a note beside it is not a game

    def test_zip_detection_reads_a_bounded_amount(self):
        big = M.zipped("a.nes", M.nes(prg=2) + b"\0" * (80 << 20))                     # inflates to ~80 MiB: only the header is needed
        p = write(self.d, "big.zip", big)
        self.assertEqual(C.detect(p), "nes")

    def test_a_symlink_and_a_directory_are_not_games(self):
        real = write(self.d, "real.nes", M.nes())
        os.symlink(real, os.path.join(self.d, "link.nes"))
        os.makedirs(os.path.join(self.d, "dir.nes"))
        self.assertIsNone(C.detect(os.path.join(self.d, "link.nes")))
        self.assertIsNone(C.detect(os.path.join(self.d, "dir.nes")))


class Discs(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def test_a_cue_sheet_is_followed_to_its_image(self):
        write(self.d, "g.bin", M.disc(raw=True))
        self.assertEqual(C.detect(write(self.d, "g.cue", M.cue("g.bin"))), "ps1")
        write(self.d, "s.bin", M.sega_disc(raw=True))
        self.assertEqual(C.detect(write(self.d, "s.cue", M.cue("s.bin"))), "saturn")

    def test_a_cue_sheet_pointing_elsewhere_or_nowhere_is_ignored(self):
        self.assertIsNone(C.detect(write(self.d, "a.cue", M.cue("missing.bin"))))
        self.assertIsNone(C.detect(write(self.d, "b.cue", M.cue("../up.bin"))))
        self.assertIsNone(C.detect(write(self.d, "c.cue", b"not a sheet")))

    def test_an_unknown_iso_is_ignored(self):
        self.assertIsNone(C.detect(write(self.d, "a.iso", b"\0" * 0x60000)))
        self.assertIsNone(C.detect(write(self.d, "b.iso", M.disc(b"SOMETHING ELSE"))))


class Bios(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def put(self, system, name, data):
        write(C.bios_dir(self.d, system), name, data)

    def test_which_systems_need_one(self):
        self.assertEqual({s for s in C.SYSTEMS if C.needs_bios(s)}, {"ps1", "saturn", "lynx", "intv", "coleco"})
        self.assertTrue(C.bios_present(self.d, "nes"))

    def test_msx_rejects_a_same_size_file_without_the_catalog_signature(self):
        self.put("msx", "MSX.rom", bytes(32768))
        self.assertEqual(C.bios_found(self.d, "msx"), [])

    def test_new_bios_slots(self):
        for system, names in (("lynx", ["lynxboot.img"]), ("coleco", ["colecovision.rom"]), ("intv", ["exec.bin", "grom.bin"])):
            self.assertEqual(C.bios_names(system), names)
            self.assertFalse(C.bios_present(self.d, system))
        for system, name, size in (("a78", "7800 BIOS (U).rom", 4096), ("coleco", "colecovision.rom", 8192), ("lynx", "lynxboot.img", 512)):
            write(C.bios_dir(self.d, system), name, bytes(size))
            self.assertEqual(C.bios_found(self.d, system), [])
        for system in ("a78", "pokemini", "msx"):
            self.assertTrue(C.BIOS[system]["optional"])
            self.assertTrue(C.bios_present(self.d, system))

    def test_dreamcast_and_gba_take_a_bios_but_run_without(self):
        # The upstream catalog: Flycast boots on its own HLE BIOS, mGBA on its built-in one; a real dump is read when it is there
        for s in ("dc", "gba"):
            self.assertTrue(C.BIOS[s].get("optional"), s)
            self.assertFalse(C.needs_bios(s), s)
            self.assertTrue(C.bios_present(self.d, s), s)
        self.assertEqual(C.bios_names("gba"), ["gba_bios.bin"])

    def test_the_ps1_and_saturn_names_are_the_ones_the_catalog_lists(self):
        self.assertEqual(C.bios_names("ps1"), ["scph5500.bin", "scph5501.bin", "scph5502.bin", "scph1001.bin", "scph7001.bin", "scph101.bin"])
        self.assertEqual(C.bios_names("saturn"), ["saturn_bios.bin", "sega_101.bin", "mpr-17933.bin"])

    def test_a_row_without_a_known_digest_is_checked_by_size_only(self):
        self.put("saturn", "saturn_bios.bin", b"\1" * 100)
        self.assertEqual(C.bios_found(self.d, "saturn"), [])               # wrong size
        self.put("saturn", "saturn_bios.bin", b"\1" * 524288)
        self.assertEqual(C.bios_found(self.d, "saturn"), ["saturn_bios.bin"])
        self.assertTrue(C.bios_present(self.d, "saturn"))

    def test_absent_wrong_size_and_wrong_content_are_not_present(self):
        self.assertFalse(C.bios_present(self.d, "ps1"))
        self.put("ps1", "scph5501.bin", b"\0" * 100)
        self.assertFalse(C.bios_present(self.d, "ps1"))
        self.put("ps1", "scph5501.bin", b"\0" * 524288)                  # right size, not the documented file
        self.assertEqual(C.bios_found(self.d, "ps1"), [])

    def test_a_file_matching_size_and_digest_is_present(self):
        real = os.path.join(self.d, "r.bin")
        data = bytes(range(256)) * 2048
        import hashlib
        row = ("scph5501.bin", len(data), hashlib.md5(data).hexdigest())
        old = C.BIOS["ps1"]["any"]
        C.BIOS["ps1"]["any"] = [row]
        try:
            self.put("ps1", "scph5501.bin", data)
            self.assertEqual(C.bios_found(self.d, "ps1"), ["scph5501.bin"])
            self.assertTrue(C.bios_present(self.d, "ps1"))
        finally:
            C.BIOS["ps1"]["any"] = old

    def test_dreamcast_needs_every_listed_file(self):
        self.assertEqual(C.bios_names("dc"), ["dc_boot.bin", "dc_flash.bin"])
        self.assertTrue(C.bios_present(self.d, "dc"))                    # optional: HLE BIOS
        self.put("dc", "dc_boot.bin", b"\0" * 2097152)
        self.assertEqual(C.bios_found(self.d, "dc"), ["dc_boot.bin"])


class Titles(unittest.TestCase):
    def test_title_from_the_file_name_without_tags_or_underscores(self):
        for stem, want in (("Dummy_Game", "Dummy Game"), ("Dummy Game (World) [!]", "Dummy Game"), ("  x  ", "x"), ("(only tag)", "(only tag)"), ("", "Untitled")):
            self.assertEqual(C.title_of(stem + ".nes"), want, stem)

    def test_long_titles_are_cut_at_the_smdh_limit(self):
        self.assertLessEqual(len(C.title_of("a" * 300 + ".nes")), 64)


class Icons(unittest.TestCase):
    def test_every_system_has_its_own_drawn_icon_a_valid_48px_png(self):
        seen = set()
        for s in C.SYSTEMS:
            png = C.icon(s)
            w, h, px = F.png_rgba(png)
            self.assertEqual((w, h), (48, 48), s)
            seen.add(png)
        self.assertEqual(len(seen), len(C.SYSTEMS))                                     # one per console (GBC is its own)

    def test_the_icon_is_not_a_blank_tile(self):
        w, h, px = F.png_rgba(C.icon("snes"))
        self.assertGreater(len({px[i:i + 4] for i in range(0, len(px), 4)}), 3)

    def test_icons_are_deterministic(self):
        self.assertEqual(C.icon("nes"), C.icon("nes"))


class Table(unittest.TestCase):
    def test_folders_are_short_console_names(self):
        from tools.home_layout import FOLDER_NAME_MAX
        for system in C.SYSTEMS:
            self.assertLessEqual(len(C.folder(system)), FOLDER_NAME_MAX, system)
        self.assertEqual({C.folder(s) for s in C.SYSTEMS}, {"NES", "SNES", "Game Boy", "GBA", "Genesis", "PC Engine", "N64", "PlayStation", "PSP", "Saturn", "Dreamcast", "Game Boy Color", "Master System", "Game Gear", "SG-1000", "Atari 2600", "Atari 7800", "Atari Lynx", "Neo Geo Pocket", "NGP Color", "WonderSwan", "WonderSwan Color", "ColecoVision", "Pokémon mini", "Intellivision", "MSX", "Sega CD"})
        self.assertEqual(C.folder("gbc"), "Game Boy Color")
        self.assertEqual(set(C.SYSTEMS), {"nes", "snes", "gb", "gbc", "gba", "md", "pce", "n64", "ps1", "psp", "saturn", "dc", "sms", "gg", "sg1000", "a26", "a78", "lynx", "ngp", "ngpc", "ws", "wsc", "coleco", "pokemini", "intv", "msx", "segacd"})

    def test_lcd_look_only_for_the_handhelds(self):
        self.assertEqual({s for s in C.SYSTEMS if C.has_lcd(s)}, {"gb", "gbc", "gba"})


class Inspect(unittest.TestCase):
    def test_inspect_gives_the_file_name_title_and_the_console_icon(self):
        d = tempfile.mkdtemp()
        try:
            p = write(d, "Some_Dummy (Rev A).nes", M.nes())
            r = fmt.inspect(p, "nes")
            self.assertEqual((r["title"], r["homebrew"]), ("Some Dummy", False))
            self.assertEqual(r["icon"], C.icon("nes"))
        finally:
            shutil.rmtree(d)


class IndexScan(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.root = os.path.join(self.d, "games")
        for s in ("3ds", "ds", "dsi"):
            os.makedirs(os.path.join(self.root, s))
        self.icons = {}

    def tearDown(self):
        shutil.rmtree(self.d)

    def scan(self, old=None):
        return X.scan(self.root, old or {}, 100.0, 0.0, lambda gid, png: self.icons.setdefault(gid, "games-icons/%s.png" % gid))

    def test_files_in_classic_anywhere_outside_the_three_system_folders_become_entries(self):
        write(self.root, "classic/One.nes", M.nes())
        write(self.root, "Two.gba", M.gba())
        write(self.root, "deep/er/Three.gbc", M.gb(True))
        r = self.scan()
        by = {e["path"]: e for e in r.values()}
        self.assertEqual({p: e["system"] for p, e in by.items()}, {"classic/One.nes": "nes", "Two.gba": "gba", "deep/er/Three.gbc": "gbc"})
        e = by["classic/One.nes"]
        self.assertEqual((e["title"], e["homebrew"]), ("One", False))
        self.assertTrue(e["icon"])
        self.assertNotIn("install", e)

    def test_a_hidden_system_is_not_indexed_and_a_cached_entry_of_one_is_dropped(self):
        write(self.root, "classic/Sixty.z64", M.n64())
        write(self.root, "classic/One.nes", M.nes())
        r = self.scan()
        self.assertEqual({e["path"] for e in r.values()}, {"classic/One.nes"})
        st = os.stat(os.path.join(self.root, "classic/Sixty.z64"))
        stale = {"x" * 16: {"id": "x" * 16, "system": "n64", "path": "classic/Sixty.z64", "size": st.st_size, "mtime_ns": st.st_mtime_ns, "title": "S", "icon": None,
                            "homebrew": False, "added": 1, "played": None}}
        self.assertEqual({e["path"] for e in self.scan(stale).values()}, {"classic/One.nes"})

    def test_a_hidden_system_gets_no_forwarder_tile(self):
        games = {"a": {"id": "a", "system": "n64", "path": "classic/a.z64", "title": "A"}, "b": {"id": "b", "system": "nes", "path": "classic/b.nes", "title": "B"}}
        self.assertEqual(set(F.wanted(games)), {"b"})

    def test_unsupported_files_are_left_out_without_a_trace(self):
        write(self.root, "classic/bad.nes", b"x" * 100)
        write(self.root, "classic/readme.txt", b"hello")
        write(self.root, "classic/.hidden.nes", M.nes())
        self.assertEqual(self.scan(), {})

    def test_the_ds_and_3ds_folders_are_not_scanned_for_classic_files(self):
        write(self.root, "ds/stray.nes", M.nes())
        write(self.root, "3ds/stray.gba", M.gba())
        self.assertEqual(self.scan(), {})

    def test_systems_constant_still_names_the_three_folders(self):
        self.assertEqual(set(X.SYSTEMS), {"3ds", "ds", "dsi"})

    def test_cached_entries_survive_a_rescan_and_a_changed_file_is_reread(self):
        p = write(self.root, "classic/a.nes", M.nes())
        r1 = self.scan()
        r2 = self.scan(r1)
        self.assertEqual(r1, r2)
        write(self.root, "classic/a.nes", M.nes(prg=4))
        r3 = self.scan(r1)
        self.assertNotEqual(set(r3), set(r1))

    def test_same_content_twice_is_one_game_with_a_dupe(self):
        write(self.root, "classic/a.nes", M.nes())
        write(self.root, "classic/b.nes", M.nes())
        r = self.scan()
        self.assertEqual(len(r), 1)
        self.assertEqual(len(next(iter(r.values()))["dupes"]), 1)

    def test_no_game_name_path_or_hash_reaches_the_log(self):
        write(self.root, "classic/Secret Name.nes", b"junk")
        logs = []
        lib = Library(self.d, os.path.join(self.d, "az"), settle=0, log=logs.append)
        lib.sync()
        self.assertFalse([m for m in logs if "Secret" in m or "classic/" in m])


class Tiles(unittest.TestCase):
    def entry(self, gid, system, path, title="Dummy"):
        return {"id": gid, "system": system, "path": path, "title": title, "icon": None, "homebrew": False}

    def test_wanted_gives_retro_games_a_tile_in_their_console_folder(self):
        games = {"a" * 16: self.entry("a" * 16, "nes", "classic/a.nes"), "b" * 16: self.entry("b" * 16, "gbc", "classic/b.gbc"),
                 "c" * 16: self.entry("c" * 16, "gb", "classic/c.gb"), "d" * 16: self.entry("d" * 16, "md", "d.md"),
                 "e" * 16: dict(self.entry("e" * 16, "snes", None))}
        w = F.wanted(games)
        self.assertEqual({k[0]: (v["mode"], v["folder"]) for k, v in w.items()},
                         {"a": ("retro", "NES"), "b": ("retro", "Game Boy Color"), "c": ("retro", "Game Boy"), "d": ("retro", "Genesis")})

    def test_forwarder_build_accepts_the_retro_mode_and_nothing_else_new(self):
        tpl = T.template()
        out = F.build(tpl, "0004000000D5C123", "0123456789abcdef", "retro", "Dummy", C.icon("nes"))
        self.assertIn(b"0123456789abcdef" + b"retro".ljust(8, b"\0"), out)
        with self.assertRaises(F.ForwarderError):
            F.build(tpl, "0004000000D5C123", "0123456789abcdef", "snes", "Dummy", None)

    def test_the_tile_app_source_accepts_the_retro_mode(self):
        src = open(os.path.join(HERE, "..", "..", "forwarder", "source", "main.c")).read()
        self.assertIn('strcmp(mode, "retro")', src)
        self.assertIn("This console needs its BIOS file.", src)
        self.assertIn('"bios_missing"', src)

    def test_end_to_end_a_copied_nes_file_becomes_a_tile_and_going_away_removes_it(self):
        d = tempfile.mkdtemp()
        try:
            storage, user = os.path.join(d, "eternalos"), os.path.join(d, "azahar")
            for s in ("3ds", "ds", "dsi"):
                os.makedirs(os.path.join(storage, "games", s))
            tpl = os.path.join(d, "forwarder.cxi"); open(tpl, "wb").write(T.template())
            lib = Library(storage, user, settle=0, log=lambda m: None, forwarder_template=tpl)
            p = write(os.path.join(storage, "games"), "classic/Dummy.nes", M.nes())
            r = lib.sync()
            self.assertEqual(len(r["forwarders"]["added"]), 1)
            gid = r["forwarders"]["added"][0]
            rec = json.load(open(os.path.join(storage, "state", "forwarders.json")))["forwarders"][gid]
            self.assertEqual((rec["mode"], rec["folder"]), ("retro", "NES"))
            os.unlink(p)
            r = lib.sync()
            self.assertEqual(r["forwarders"]["removed"], [gid])
        finally:
            shutil.rmtree(d)


class ConnectCheck(unittest.TestCase):
    def test_classic_extensions_are_accepted_by_name(self):
        for n in ("a.nes", "a.sfc", "a.smc", "a.gb", "a.gbc", "a.gba", "a.md", "a.gen", "a.bin", "a.pce", "a.zip"):
            GC.check_name(["classic", n], 1000)

    def test_unknown_names_are_still_refused(self):
        with self.assertRaises(GC.Refusal):
            GC.check_name(["classic", "a.exe"], 1000)

    def test_header_check_refuses_a_nes_file_without_its_magic_and_accepts_a_real_one(self):
        def rd(data):
            return lambda off, n: data[off:off + n]
        self.assertIsNone(GC.check_header("nes", rd(M.nes()), len(M.nes())))
        with self.assertRaises(GC.Refusal):
            GC.check_header("nes", rd(b"x" * 64), 64)


if __name__ == "__main__":
    unittest.main()


class ArtSlot(unittest.TestCase):
    """<storage>/art/<game id>/{icon.png,banner.png}: filled by the scraping agent. A tile of an older-console game prefers it; DS and 3DS games keep their own."""
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.storage, self.user = os.path.join(self.t, "eternalos"), os.path.join(self.t, "azahar")
        for s in ("3ds", "ds", "dsi"):
            os.makedirs(os.path.join(self.storage, "games", s))
        self.tpl = os.path.join(self.t, "f.cxi"); open(self.tpl, "wb").write(T.template())
        self.fw = F.Forwarders(self.storage, I.Azahar(self.user), self.tpl, log=lambda m: None)

    def tearDown(self):
        shutil.rmtree(self.t)

    def art(self, gid, name, data):
        write(os.path.join(self.storage, "art", gid), name, data)

    def spec(self, mode="retro"):
        return {"mode": mode, "folder": "NES", "title": "Dummy", "icon": "games-icons/x.png"}

    def test_no_art_gives_the_per_console_icon(self):
        write(os.path.join(self.storage, "state"), "games-icons/x.png", C.icon("nes"))
        self.assertEqual(self.fw._icon(self.spec(), "a" * 16), C.icon("nes"))

    def test_art_icon_wins_for_a_retro_tile(self):
        write(os.path.join(self.storage, "state"), "games-icons/x.png", C.icon("nes"))
        self.art("a" * 16, "icon.png", C.icon("snes"))
        self.assertEqual(self.fw._icon(self.spec(), "a" * 16), C.icon("snes"))

    def test_ds_and_3ds_tiles_ignore_the_art_slot(self):
        write(os.path.join(self.storage, "state"), "games-icons/x.png", C.icon("nes"))
        self.art("a" * 16, "icon.png", C.icon("snes"))
        for m in ("ds", "dsi", "3ds"):
            self.assertEqual(self.fw._icon(self.spec(m), "a" * 16), C.icon("nes"))

    def test_a_bad_art_file_falls_back(self):
        write(os.path.join(self.storage, "state"), "games-icons/x.png", C.icon("nes"))
        for junk in (b"", b"not a png", C.icon("snes")[:40]):
            self.art("a" * 16, "icon.png", junk)
            self.assertEqual(self.fw._icon(self.spec(), "a" * 16), C.icon("nes"))

    def test_a_bad_id_never_walks_out_of_the_art_folder(self):
        write(os.path.join(self.storage, "state"), "games-icons/x.png", C.icon("nes"))
        write(self.storage, "icon.png", C.icon("snes"))
        self.assertEqual(self.fw._icon(self.spec(), "../.."), C.icon("nes"))

    def test_a_changed_art_icon_changes_the_signature_so_the_tile_is_rebuilt(self):
        a = self.fw._sig(self.spec(), C.icon("nes"), b"t")
        b = self.fw._sig(self.spec(), C.icon("snes"), b"t")
        self.assertNotEqual(a, b)

    def test_banner_slot_is_validated_and_listed_in_the_signature_input(self):
        self.assertIsNone(self.fw._banner(self.spec(), "a" * 16))
        self.art("a" * 16, "banner.png", C.icon("snes"))                      # 48x48: not the banner size
        self.assertIsNone(self.fw._banner(self.spec(), "a" * 16))
        self.art("a" * 16, "banner.png", fmt.png(256, 128, b"\x10\x20\x30\xff" * (256 * 128)))
        self.assertEqual(self.fw._banner(self.spec(), "a" * 16)[:2], (256, 128))
        self.assertIsNone(self.fw._banner(self.spec("ds"), "a" * 16))
