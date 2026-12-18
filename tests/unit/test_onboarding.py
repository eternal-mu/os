"""Native onboarding (docs/native-onboarding.md): the first boot starts in the start home's own first-run (3DS initial setup, the DS
firmware's settings screen, the DSi's initial setup), EternalOS reads back what it wrote and syncs it. No EternalOS setup screen.

Formats (modes/common/guestcfg.py): the 3DS config savegame, the DS firmware user settings and Wi-Fi slots (CRC16), the DSi TWLCFG (SHA-1).
Routing and sync (sysbridge/firstboot.py FirstBoot.onboard_*). Every byte here is synthetic: no console file is read."""
import hashlib, json, os, struct, sys, tempfile, unittest, zlib
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
import guestcfg as g  # noqa: E402
import firstboot as fb  # noqa: E402
from store import Store  # noqa: E402
from test_firstboot import put_3ds, put_ds, put_dsi  # noqa: E402

FW_SIZE = 0x40000
USER_OFF = 0x3FE00


def firmware(user=None, aps=(), ext_aps=()):
    """A 256 KB firmware image: header user-settings offset at 0x20, two user copies, three AP slots, three DSi extended slots."""
    fw = bytearray(b"\xff" * FW_SIZE)
    struct.pack_into("<H", fw, 0x20, USER_OFF // 8)
    if user is not None:
        fw[USER_OFF:USER_OFF + 0x100] = user
        fw[USER_OFF + 0x100:USER_OFF + 0x200] = user
    for i, ap in enumerate(aps):
        if ap is not None: fw[USER_OFF - 0x400 + i * 0x100:USER_OFF - 0x300 + i * 0x100] = ap
    for i, ap in enumerate(ext_aps):
        if ap is not None: fw[USER_OFF - 0xA00 + i * 0x200:USER_OFF - 0x800 + i * 0x200] = ap
    return bytes(fw)


class Crc(unittest.TestCase):
    def test_crc16_matches_the_firmware_algorithm(self):
        # GBATEK / melonDS CRC16 (poly A001h reflected): known check value of "123456789" with init FFFFh (MODBUS) = 4B37h
        self.assertEqual(g.crc16(b"123456789", 0xFFFF), 0x4B37)
        self.assertEqual(g.crc16(b"", 0), 0)


class Cfg3ds(unittest.TestCase):
    def test_blank_config_asks_for_setup_and_has_the_hardware_header(self):
        b = g.cfg_blank()
        self.assertEqual(len(b), g.CFG_SIZE)
        self.assertEqual(struct.unpack_from("<HH", b, 0), (1, 0x455C))
        self.assertTrue(g.cfg_setup_needed(b))

    def test_mark_setup_on_an_existing_config_changes_only_that_block(self):
        b = g.cfg_put(g.cfg_blank(), g.SETUP_BLOCK, struct.pack("<I", 1), g.ACCESS_SYSTEM)
        b = g.cfg_put(b, g.USERNAME_BLOCK, "Ada".encode("utf-16-le").ljust(28, b"\0"), g.ACCESS_GLOBAL)
        self.assertFalse(g.cfg_setup_needed(b))
        m = g.cfg_mark_setup(b)
        self.assertTrue(g.cfg_setup_needed(m))
        self.assertEqual(g.cfg_blocks(m)[g.USERNAME_BLOCK], g.cfg_blocks(b)[g.USERNAME_BLOCK])
        self.assertEqual(len(m), g.CFG_SIZE)

    def test_mark_setup_adds_the_block_when_a_config_lacks_it(self):
        b = bytearray(g.CFG_SIZE); struct.pack_into("<HH", b, 0, 0, 0x455C)
        self.assertFalse(g.cfg_setup_needed(bytes(b)))           # absent = Azahar's default (1, setup done)
        self.assertTrue(g.cfg_setup_needed(g.cfg_mark_setup(bytes(b))))

    def test_a_large_block_goes_to_the_data_area(self):
        b = g.cfg_put(g.cfg_blank(), g.USERNAME_BLOCK, b"x" * 28, g.ACCESS_GLOBAL)
        b = g.cfg_put(b, g.COUNTRY_NAME_BLOCK, b"y" * 0x800, g.ACCESS_GLOBAL)
        bl = g.cfg_blocks(b)
        self.assertEqual(bl[g.USERNAME_BLOCK], b"x" * 28)
        self.assertEqual(bl[g.COUNTRY_NAME_BLOCK], b"y" * 0x800)
        self.assertEqual(g.cfg_blocks(g.cfg_put(b, g.USERNAME_BLOCK, b"z" * 28, g.ACCESS_GLOBAL))[g.USERNAME_BLOCK], b"z" * 28)

    def test_not_a_config_is_refused(self):
        for bad in (b"", b"\0" * 100, b"\xff" * g.CFG_SIZE):
            with self.assertRaises(g.FormatError): g.cfg_blocks(bad)

    def user_config(self, done=True, wifi=None):
        b = g.cfg_put(g.cfg_blank(), g.SETUP_BLOCK, struct.pack("<I", 1 if done else 0), g.ACCESS_SYSTEM)
        b = g.cfg_put(b, g.USERNAME_BLOCK, "Ada".encode("utf-16-le").ljust(28, b"\0"), g.ACCESS_GLOBAL)
        b = g.cfg_put(b, g.BIRTHDAY_BLOCK, bytes([3, 14]), g.ACCESS_GLOBAL)
        b = g.cfg_put(b, g.LANGUAGE_BLOCK, bytes([2]), g.ACCESS_GLOBAL)
        b = g.cfg_put(b, g.COUNTRY_BLOCK, bytes([0, 0, 2, 77]), g.ACCESS_GLOBAL)
        b = g.cfg_put(b, g.USER_TIME_OFFSET_BLOCK, struct.pack("<q", 3600 * 1000), g.ACCESS_GLOBAL)
        if wifi: b = g.cfg_put(b, g.WIFI_BLOCKS[0], wifi, g.ACCESS_SYSTEM)
        return b

    def test_read_back_what_initial_setup_wrote(self):
        r = g.cfg_read(self.user_config())
        self.assertEqual((r["done"], r["nickname"], r["birthday"], r["language"], r["lang_id"], r["country"]), (True, "Ada", "3-14", "fr", 2, 77))
        self.assertEqual(r["time_offset_s"], 3600)
        self.assertEqual(r["wifi"], [])
        self.assertFalse(g.cfg_read(self.user_config(done=False))["done"])

    def test_wifi_slot_with_a_good_checksum_is_read_a_bad_one_is_not(self):
        slot = g.cfg_wifi_make("Home AP", "wpa2", "s3cret-pass")
        self.assertEqual(g.cfg_read(self.user_config(wifi=slot))["wifi"], [{"ssid": "Home AP", "security": "wpa2", "passphrase": "s3cret-pass"}])
        bad = bytearray(slot); bad[0x10] ^= 1
        self.assertEqual(g.cfg_read(self.user_config(wifi=bytes(bad)))["wifi"], [])
        self.assertEqual(g.cfg_read(self.user_config(wifi=g.cfg_wifi_make("Cafe", "open", "")))["wifi"], [{"ssid": "Cafe", "security": "open", "passphrase": ""}])


class DsFirmware(unittest.TestCase):
    def test_user_block_checksum_and_fields(self):
        u = g.fw_user_make(nickname="Ada", language=2, birthday=(3, 14), colour=5, counter=1, rtc_offset=-5 * 3600)
        self.assertEqual(len(u), 0x100)
        self.assertEqual(struct.unpack_from("<H", u, 0x72)[0], g.crc16(u[:0x70], 0xFFFF))
        r = g.fw_read(firmware(u))
        self.assertEqual((r["done"], r["nickname"], r["language"], r["birthday"], r["colour"], r["time_offset_s"]), (True, "Ada", "fr", "3-14", 5, -5 * 3600))

    def test_the_newer_valid_copy_wins_and_a_bad_crc_is_skipped(self):
        a = g.fw_user_make(nickname="Old", language=1, counter=1); b = g.fw_user_make(nickname="New", language=1, counter=2)
        fw = bytearray(firmware(a)); fw[USER_OFF + 0x100:USER_OFF + 0x200] = b
        self.assertEqual(g.fw_read(bytes(fw))["nickname"], "New")
        fw[USER_OFF + 0x100 + 0x10] ^= 0xFF                      # newer copy corrupt: the older valid one is used
        self.assertEqual(g.fw_read(bytes(fw))["nickname"], "Old")

    def test_marking_unset_invalidates_both_copies_and_nothing_else(self):
        fw = firmware(g.fw_user_make(nickname="Ada", language=1), aps=[g.ap_make("Cafe", "open", "")])
        m = g.fw_mark_unset(fw)
        self.assertFalse(g.fw_read(m)["done"])
        self.assertEqual(m[:USER_OFF], fw[:USER_OFF])            # Wi-Fi slots, header and code untouched
        self.assertEqual(len(m), len(fw))

    def test_a_blank_firmware_is_not_done_and_a_bad_header_is_refused(self):
        self.assertFalse(g.fw_read(firmware())["done"])
        with self.assertRaises(g.FormatError): g.fw_read(b"\0" * 100)
        bad = bytearray(firmware()); struct.pack_into("<H", bad, 0x20, 0xFFFF)
        with self.assertRaises(g.FormatError): g.fw_read(bytes(bad))

    def test_access_points_open_and_wep(self):
        fw = firmware(g.fw_user_make(nickname="A", language=1),
                      aps=[g.ap_make("Cafe", "open", ""), None, g.ap_make("Old", "wep", "0123456789")])
        self.assertEqual(g.fw_read(fw)["wifi"], [{"ssid": "Cafe", "security": "open", "passphrase": ""},
                                                 {"ssid": "Old", "security": "wep", "passphrase": "0123456789"}])

    def test_dsi_extended_access_point_with_wpa2(self):
        fw = firmware(None, ext_aps=[g.ap_ext_make("Home", "wpa2", "s3cret-pass")])
        self.assertEqual(g.fw_access_points(fw), [{"ssid": "Home", "security": "wpa2", "passphrase": "s3cret-pass"}])
        bad = bytearray(fw); bad[USER_OFF - 0xA00 + 0x130] ^= 1  # inside the extended part: its CRC fails
        self.assertEqual(g.fw_access_points(bytes(bad)), [])


class Twlcfg(unittest.TestCase):
    def test_make_read_and_hash(self):
        t = g.twl_make(nickname="Ada", language=3, birthday=(12, 1), colour=7, country=0x31, counter=4, rtc_offset=3600)
        self.assertEqual(len(t), g.TWL_SIZE)
        self.assertEqual(t[:20], hashlib.sha1(t[0x88:0x1B0]).digest())
        r = g.twl_read(t, t)
        self.assertEqual((r["done"], r["nickname"], r["language"], r["birthday"], r["colour"], r["country"], r["time_offset_s"]),
                         (True, "Ada", "de", "12-1", 7, 0x31, 3600))

    def test_invalidated_copies_read_as_not_done(self):
        t = g.twl_make(nickname="Ada", language=1)
        i = g.twl_invalidate(t)
        self.assertEqual(i[20:], t[20:])
        self.assertFalse(g.twl_read(i, i)["done"])
        self.assertTrue(g.twl_read(i, t)["done"])                 # one good copy is enough

    def test_newer_counter_wins(self):
        a, b = g.twl_make(nickname="Old", language=1, counter=1), g.twl_make(nickname="New", language=1, counter=2)
        self.assertEqual(g.twl_read(a, b)["nickname"], "New")
        self.assertEqual(g.twl_read(b, a)["nickname"], "New")


def config_path(nand):
    return nand + "/data/00000000000000000000000000000000/sysdata/00010017/00000000/config"


class Routing(unittest.TestCase):
    """The start home runs its own onboarding; the others are left alone. The user's originals are never written."""
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onb-")
        self.root = self.tmp + "/storage/system"; os.makedirs(self.root)
        self.nand = self.tmp + "/azahar/nand"
        self.store = Store(self.tmp + "/settings.json")
        self.twl = {}
        self.clock, self.wifi, self.zones = [], [], []

    def nand_cli(self, cmd, d):
        """Stand-in for `melonDS --eternalos-dsi-nand twlcfg-get|twlcfg-put`: the TWLCFG pair in and out of the NAND work copy."""
        for n in ("TWLCFG0.dat", "TWLCFG1.dat"):
            if cmd == "twlcfg-get": open(os.path.join(d, n), "wb").write(self.twl[n])
            else: self.twl[n] = open(os.path.join(d, n), "rb").read()
        return True

    def make(self, **kw):
        f = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.nand, storage=self.tmp + "/storage", need_mount=False,
                         on_zone=self.zones.append, **kw)
        f.on_clock, f.on_wifi, f.nand_cli = self.clock.append, lambda *a: self.wifi.append(a), self.nand_cli
        return f

    def ds_files(self, user=None):
        put_ds(self.root)
        open(self.root + "/ds/firmware.bin", "wb").write(firmware(user or g.fw_user_make(nickname="Console", language=1)))
        os.makedirs(self.tmp + "/storage/state/ds", exist_ok=True)     # eternalos-mode's firmware work copy (modes/common/workcopy.py)
        open(self.tmp + "/storage/state/ds/firmware.bin", "wb").write(open(self.root + "/ds/firmware.bin", "rb").read())
        return self.tmp + "/storage/state/ds/firmware.bin"

    def test_the_wizard_phase_is_gone(self):
        for done in (False, True):
            for inst in (False, True):
                for ready in (False, True):
                    self.assertNotEqual(fb.phase(done, inst, ready), "wizard")
        self.assertEqual(fb.phase(False, False, False), "missing")  # no home complete: the files-missing screen stays
        self.assertEqual(self.make().status()["phase"], "missing")

    def test_first_boot_picks_the_start_home_once(self):
        put_3ds(self.root); self.ds_files()
        open(self.root + "/setup.json", "w").write(json.dumps({"start_home": "ds"}))
        f = self.make(); f.seed_start_home()
        self.assertEqual(f.onboard_status()["home"], "ds")
        self.assertEqual(f.onboard_status()["state"], "pending")
        open(self.root + "/setup.json", "w").write(json.dumps({"start_home": "3ds"}))
        f.seed_start_home()
        self.assertEqual(f.onboard_status()["home"], "ds")

    def test_a_device_that_finished_the_old_wizard_is_not_onboarded(self):
        put_3ds(self.root); f = self.make(); f.complete(language="English", zone="UTC")   # an existing card, or a VM test marking setup done
        f.seed_start_home()
        self.assertEqual(f.onboard_status(), {"home": "3ds", "state": "none"})
        self.assertEqual(f.onboard_arm("3ds"), {"onboarding": False})
        self.assertFalse(os.path.exists(config_path(self.nand)))

    def test_no_complete_home_records_nothing_yet(self):
        f = self.make(); f.seed_start_home()
        self.assertIsNone(f.onboard_status()["home"])
        self.ds_files(); f.seed_start_home()
        self.assertEqual(f.onboard_status()["home"], "ds")       # first enabled home once one is there

    def test_arming_ds_marks_only_the_work_copy_and_only_for_the_start_home(self):
        work = self.ds_files(); orig = open(self.root + "/ds/firmware.bin", "rb").read()
        f = self.make(); f.seed_start_home()
        self.assertEqual(f.onboard_arm("3ds"), {"onboarding": False})   # another home: untouched
        self.assertFalse(os.path.exists(config_path(self.nand)))
        self.assertEqual(f.onboard_arm("ds"), {"onboarding": True})
        self.assertFalse(g.fw_read(open(work, "rb").read())["done"])
        self.assertEqual(open(self.root + "/ds/firmware.bin", "rb").read(), orig)   # the user's file is never written
        before = open(work, "rb").read()
        self.assertEqual(f.onboard_arm("ds"), {"onboarding": True})   # armed already: not marked again
        self.assertEqual(open(work, "rb").read(), before)

    def test_arming_refuses_a_work_copy_that_is_the_users_file(self):
        self.ds_files(); os.remove(self.tmp + "/storage/state/ds/firmware.bin")
        os.symlink(self.root + "/ds/firmware.bin", self.tmp + "/storage/state/ds/firmware.bin")
        orig = open(self.root + "/ds/firmware.bin", "rb").read()
        f = self.make(); f.seed_start_home()
        self.assertEqual(f.onboard_arm("ds"), {"onboarding": False})
        self.assertEqual(open(self.root + "/ds/firmware.bin", "rb").read(), orig)

    def test_3ds_arm_marks_azahars_config_or_creates_one(self):
        put_3ds(self.root); f = self.make(); f.seed_start_home()
        self.assertEqual(f.onboard_status()["home"], "3ds")
        self.assertEqual(f.onboard_arm("3ds"), {"onboarding": True})
        self.assertTrue(g.cfg_setup_needed(open(config_path(self.nand), "rb").read()))

    def fake_root(self, f):
        """A root writer without root: the owner it hands down and the chowns it makes are recorded, not done."""
        f.owner, self.chowned = (1000, 1000), []
        f.chown = lambda p, u, g: self.chowned.append((os.path.relpath(p, self.tmp), u, g))
        f.fchown = lambda fd, u, g: self.chowned.append(("<file>", u, g))

    def test_3ds_config_created_by_root_goes_to_the_session_user(self):
        put_3ds(self.root); os.makedirs(self.nand); f = self.make(); self.fake_root(f); f.seed_start_home()   # nand/ is the card's, already the user's
        self.assertEqual(f.onboard_arm("3ds"), {"onboarding": True})
        cfg = os.path.relpath(config_path(self.nand), self.tmp); d = os.path.dirname(cfg)
        self.assertIn(("<file>", 1000, 1000), self.chowned)                         # the config file itself
        self.assertEqual([c for c in self.chowned if c[0] != "<file>"],            # and every folder this write created, parents first
                         [(os.path.join(*d.split("/")[:i]), 1000, 1000) for i in range(3, len(d.split("/")) + 1)])
        self.assertEqual(os.stat(config_path(self.nand)).st_mode & 0o777, 0o644)

    def test_3ds_config_replaced_by_root_is_handed_back_to_the_session_user(self):
        put_3ds(self.root); os.makedirs(os.path.dirname(config_path(self.nand)))
        open(config_path(self.nand), "wb").write(g.cfg_blank()); os.chmod(config_path(self.nand), 0o600)   # as found on the card: root's, wrong owner
        f = self.make(); self.fake_root(f); f.seed_start_home(); f.onboard_arm("3ds")
        self.assertEqual(self.chowned, [("<file>", 1000, 1000)])
        self.assertEqual(os.stat(config_path(self.nand)).st_mode & 0o777, 0o600)    # the home's mode stays

    def test_3ds_existing_config_keeps_its_blocks(self):
        put_3ds(self.root)
        os.makedirs(os.path.dirname(config_path(self.nand)))
        c = g.cfg_put(g.cfg_put(g.cfg_blank(), g.SETUP_BLOCK, struct.pack("<I", 1), g.ACCESS_SYSTEM), g.LANGUAGE_BLOCK, bytes([1]), g.ACCESS_GLOBAL)
        open(config_path(self.nand), "wb").write(c)
        f = self.make(); f.seed_start_home(); f.onboard_arm("3ds")
        b = open(config_path(self.nand), "rb").read()
        self.assertTrue(g.cfg_setup_needed(b)); self.assertEqual(g.cfg_blocks(b)[g.LANGUAGE_BLOCK], bytes([1]))

    def test_dsi_arm_invalidates_both_twlcfg_copies_through_the_nand_tool(self):
        put_dsi(self.root); put_ds(self.root)
        t = g.twl_make(nickname="Console", language=1)
        self.twl = {"TWLCFG0.dat": t, "TWLCFG1.dat": t}
        f = self.make(); f.seed_start_home()
        self.assertEqual(f.onboard_status()["home"], "ds")          # DS before DSi in the default order
        f._save(dict(f._load(), onboard={"home": "dsi", "state": "pending"}))
        self.assertEqual(f.onboard_arm("dsi"), {"onboarding": True})
        self.assertFalse(g.twl_read(self.twl["TWLCFG0.dat"], self.twl["TWLCFG1.dat"])["done"])

    def test_sync_waits_until_the_onboarding_wrote_valid_settings(self):
        work = self.ds_files(); f = self.make(); f.seed_start_home(); f.onboard_arm("ds")
        self.assertEqual(f.onboard_sync("ds")["synced"], False)       # still on the firmware's settings screen
        self.assertEqual(f.onboard_status()["state"], "armed")

    def finish_ds(self, work, **kw):
        fw = bytearray(open(work, "rb").read())
        u = g.fw_user_make(**kw)
        fw[USER_OFF:USER_OFF + 0x100] = u; fw[USER_OFF + 0x100:USER_OFF + 0x200] = u
        fw[USER_OFF - 0x400:USER_OFF - 0x300] = g.ap_make("Cafe", "wep", "0123456789")
        open(work, "wb").write(bytes(fw))

    def test_sync_pushes_the_users_answers_to_settings_and_the_device(self):
        work = self.ds_files(); f = self.make(); f.seed_start_home(); f.onboard_arm("ds")
        self.finish_ds(work, nickname="Ada", language=3, birthday=(3, 14), colour=5, rtc_offset=2 * 3600 + 20)
        r = f.onboard_sync("ds")
        self.assertTrue(r["synced"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.language"), self.store.get("user.birthday")), ("Ada", "de", "3-14"))
        self.assertEqual(self.store.get("time.zone"), "Etc/GMT-2")    # derived from the entered local time (Etc signs are inverted)
        self.assertEqual(self.zones, ["Etc/GMT-2"])
        self.assertEqual(self.wifi, [("Cafe", "wep", "0123456789")])
        self.assertEqual(self.clock, [])                               # no zone from the card: the clock is trusted, the zone follows
        self.assertEqual(f.onboard_status()["state"], "done")
        self.assertEqual(f.take_language(), 3)                         # the 3DS home gets the language once, at its first start
        self.assertFalse(f.onboard_sync("ds")["synced"])               # done: never again
        self.assertEqual(f.onboard_arm("ds"), {"onboarding": False})

    def test_a_card_zone_wins_and_the_clock_follows_the_entered_time(self):
        work = self.ds_files()
        open(self.root + "/setup.json", "w").write(json.dumps({"start_home": "ds", "time_zone": "Europe/Paris"}))
        f = self.make(); f.seed_start_home(); f.onboard_arm("ds")
        paris = fb.zone_offset("Europe/Paris")
        self.finish_ds(work, nickname="Ada", language=1, rtc_offset=paris + 600)   # the user's clock is 10 min ahead of the device's
        f.onboard_sync("ds")
        self.assertEqual(self.store.get("time.zone"), "Europe/Paris")
        self.assertEqual(len(self.clock), 1)
        self.assertAlmostEqual(self.clock[0], __import__("time").time() + 600, delta=5)

    def test_an_offset_close_to_the_zone_leaves_the_clock_and_a_bad_card_zone_is_ignored(self):
        work = self.ds_files()
        open(self.root + "/setup.json", "w").write(json.dumps({"start_home": "ds", "time_zone": "Mars/Base"}))
        f = self.make(); f.seed_start_home(); f.onboard_arm("ds")
        self.finish_ds(work, nickname="Ada", language=1, rtc_offset=0)
        f.onboard_sync("ds")
        self.assertEqual(self.store.get("time.zone"), "UTC"); self.assertEqual(self.clock, [])

    def test_3ds_sync_reads_the_config_and_hands_no_language_back_to_itself(self):
        put_3ds(self.root); f = self.make(); f.seed_start_home(); f.onboard_arm("3ds")
        c = Cfg3ds.user_config(None, wifi=g.cfg_wifi_make("Home", "wpa2", "s3cret-pass"))
        open(config_path(self.nand), "wb").write(c)
        self.assertTrue(f.onboard_sync("3ds")["synced"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.language"), self.store.get("time.zone")), ("Ada", "fr", "Etc/GMT-1"))
        self.assertEqual(self.wifi, [("Home", "wpa2", "s3cret-pass")])
        self.assertIsNone(f.take_language())

    def test_dsi_sync_reads_twlcfg_and_the_dsi_firmware_wifi(self):
        put_dsi(self.root); put_ds(self.root)
        self.twl = {n: g.twl_invalidate(g.twl_make(nickname="X", language=1)) for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        f = self.make(); f._save(dict(f._load(), onboard={"home": "dsi", "state": "armed"}))
        self.assertFalse(f.onboard_sync("dsi")["synced"])
        t = g.twl_make(nickname="Ada", language=4, birthday=(1, 2), counter=9)
        self.twl["TWLCFG1.dat"] = t
        os.makedirs(self.tmp + "/storage/state/dsi")
        open(self.tmp + "/storage/state/dsi/firmware.bin", "wb").write(firmware(None, ext_aps=[g.ap_ext_make("Home", "wpa", "pw-123456")]))
        self.assertTrue(f.onboard_sync("dsi")["synced"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.language")), ("Ada", "it"))
        self.assertEqual(self.wifi, [("Home", "wpa", "pw-123456")])

    def test_a_failing_hook_never_breaks_the_sync(self):
        work = self.ds_files(); f = self.make(); f.seed_start_home(); f.onboard_arm("ds")
        def boom(*a): raise OSError("no wifi")
        f.on_wifi = boom
        self.finish_ds(work, nickname="Ada", language=1)
        self.assertTrue(f.onboard_sync("ds")["synced"])

    def test_reset_starts_onboarding_over(self):
        self.ds_files(); f = self.make(); f.seed_start_home(); f.onboard_arm("ds"); f.reset()
        self.assertIsNone(f.onboard_status()["home"])

    def test_poll_syncs_ds_while_it_runs_and_stops_when_done(self):
        work = self.ds_files(); f = self.make(); f.seed_start_home(); f.onboard_arm("ds")
        self.assertFalse(f.onboard_poll())
        self.finish_ds(work, nickname="Ada", language=1)
        sleeps = []
        fb.run_onboard_poll(f, sleep=sleeps.append)
        self.assertEqual(f.onboard_status()["state"], "done"); self.assertEqual(sleeps, [])

    def test_dsi_is_never_polled_while_running(self):
        f = self.make(); f._save(dict(f._load(), onboard={"home": "dsi", "state": "armed"}))
        f.nand_cli = lambda *a: self.fail("the NAND is in use by melonDS")
        self.assertFalse(f.onboard_poll())

    def test_a_home_without_onboarding_ends_the_poll(self):
        f = self.make(); f._save(dict(f._load(), onboard={"home": "twilight", "state": "none"}))
        self.assertTrue(f.onboard_poll())


class Sysbridge(unittest.TestCase):
    def test_commands(self):
        from sysbridge import Bridge
        from backends import FakeWifi
        tmp = tempfile.mkdtemp(prefix="onb-sb-")
        f = fb.FirstBoot(tmp + "/fb.json", Store(tmp + "/s.json"), roots=[tmp + "/system"], nand=tmp + "/nand", storage=tmp, need_mount=False)
        b = Bridge(FakeWifi({}), store=f.store, firstboot=f)
        self.assertEqual(b._firstboot("firstboot.onboard", {}), {"home": None, "state": None})
        self.assertEqual(b._firstboot("firstboot.onboard_arm", {"home": "ds"}), {"onboarding": False})
        self.assertEqual(b._firstboot("firstboot.onboard_sync", {"home": "ds"})["synced"], False)
        with self.assertRaises(ValueError): b._firstboot("firstboot.onboard_arm", {"home": "../x"})
        self.assertIsNotNone(f.on_clock); self.assertIsNotNone(f.on_wifi)


if __name__ == "__main__":
    unittest.main()
