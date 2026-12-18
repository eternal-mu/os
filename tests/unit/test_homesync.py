"""Every home's own settings reach the host (docs/home-settings.md): sysbridge/homesync.py, the store's per-key timestamps, `wifi.join`.
All bytes are synthetic. Destructive paths (the NetworkManager slots, the settings store) fail safe on empty or malformed guest data."""
import json, os, struct, sys, tempfile, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
import guestcfg as g  # noqa: E402
import firstboot as fb  # noqa: E402
import homesync as hs  # noqa: E402
from backends import FakeWifi, WifiError  # noqa: E402
from store import Store  # noqa: E402
from test_onboarding import firmware, USER_OFF  # noqa: E402

PSK = "s3cret-psk-9f2"


def cfg3ds(nick="Ada", birthday=(3, 14), lang=1):
    b = g.cfg_put(g.cfg_blank(), g.SETUP_BLOCK, struct.pack("<I", 1), g.ACCESS_SYSTEM)
    b = g.cfg_put(b, g.USERNAME_BLOCK, nick.encode("utf-16-le").ljust(28, b"\0"), g.ACCESS_GLOBAL)
    b = g.cfg_put(b, g.BIRTHDAY_BLOCK, bytes(birthday), g.ACCESS_GLOBAL)
    return g.cfg_put(b, g.LANGUAGE_BLOCK, bytes([lang]), g.ACCESS_GLOBAL)


class Stamps(unittest.TestCase):
    def test_a_set_records_when_and_a_reload_keeps_it(self):
        p = tempfile.mkdtemp(prefix="hs-") + "/s.json"
        s = Store(p)
        self.assertEqual(s.stamp("user.nickname"), 0)
        s.set_many({"user.nickname": "Ada"}, ts=1000.5)
        self.assertEqual(s.stamp("user.nickname"), 1000.5)
        self.assertEqual(Store(p).stamp("user.nickname"), 1000.5)
        s.set("user.nickname", "Bo")
        self.assertGreater(s.stamp("user.nickname"), 1000.5)

    def test_an_older_file_without_stamps_loads_with_zero(self):
        p = tempfile.mkdtemp(prefix="hs-") + "/s.json"
        with open(p, "w") as f: json.dump({"schema": 2, "values": {"user.nickname": "Old"}}, f)
        s = Store(p)
        self.assertEqual((s.get("user.nickname"), s.stamp("user.nickname")), ("Old", 0))

    def test_a_bad_value_changes_neither_value_nor_stamp(self):
        s = Store(); s.set_many({"user.colour": 3}, ts=7)
        with self.assertRaises(ValueError): s.set_many({"user.colour": 99}, ts=9)
        self.assertEqual((s.get("user.colour"), s.stamp("user.colour")), (3, 7))

    def test_colour_is_a_setting(self):
        s = Store(); s.set("user.colour", 7); self.assertEqual(s.get("user.colour"), 7)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hs-")
        self.root = self.tmp + "/storage/system"; os.makedirs(self.root)
        self.nand = self.tmp + "/azahar/nand"
        self.store = Store(self.tmp + "/settings.json")
        self.twl = {}
        self.joined, self.logs = [], []

    def nand_cli(self, cmd, d):
        for n in ("TWLCFG0.dat", "TWLCFG1.dat"):
            if cmd == "twlcfg-get": open(os.path.join(d, n), "wb").write(self.twl[n])
            else: self.twl[n] = open(os.path.join(d, n), "rb").read()
        return True

    def make(self):
        f = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.nand, storage=self.tmp + "/storage", need_mount=False)
        f.nand_cli = self.nand_cli
        return hs.HomeSync(f, self.store, self.tmp + "/homesync.json", join=lambda *a: self.joined.append(a), log=self.logs.append,
                           spawn=lambda fn: fn())

    # guest files
    def cfg_path(self): return os.path.join(self.nand, "data", "0" * 32, "sysdata", "00010017", "00000000", "config")
    def ds_path(self): return self.tmp + "/storage/state/ds/firmware.bin"
    def dsi_fw_path(self): return self.tmp + "/storage/state/dsi/firmware.bin"

    def put(self, path, data, mtime):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f: f.write(data)
        os.utime(path, (mtime, mtime))

    def ds_fw(self, mtime, nick="Console", lang=1, birthday=(1, 1), colour=0, aps=()):
        self.put(self.ds_path(), firmware(g.fw_user_make(nickname=nick, language=lang, birthday=birthday, colour=colour), aps=aps), mtime)

    def read_state_text(self):
        try:
            with open(self.tmp + "/homesync.json") as f: return f.read()
        except OSError: return ""


class Fields(Base):
    def test_the_first_read_is_only_a_baseline(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100)
        h = self.make()
        r = h.sync("3ds")
        self.assertEqual(self.store.get("user.nickname"), "EternalOS")   # the 3DS name does not take over on a first look
        self.assertTrue(r["baseline"])

    def test_a_name_changed_in_the_3ds_settings_reaches_the_host(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100); h = self.make(); h.sync("3ds")
        self.put(self.cfg_path(), cfg3ds("Bea", birthday=(7, 4), lang=3), 200)
        r = h.sync("3ds")
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.birthday"), self.store.get("user.language")), ("Bea", "7-4", "de"))
        self.assertEqual(sorted(r["changed"]), ["user.birthday", "user.language", "user.nickname"])
        self.assertEqual(self.store.stamp("user.nickname"), 200)          # stamped with when the home wrote it, not when we noticed

    # a value the user picks in a home's own settings counts as set even when it equals the EternalOS default (one home's choice answers the others)
    def assert_picked_defaults(self, r):
        for k in ("user.nickname", "user.birthday", "user.language"):
            self.assertIn(k, r["changed"]); self.assertIn(k, self.store.user_set()); self.assertEqual(self.store.stamp(k), 200)
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.birthday"), self.store.get("user.language")), ("EternalOS", "1-1", "en"))

    def test_3ds_a_pick_equal_to_the_default_is_set(self):
        self.put(self.cfg_path(), cfg3ds("Ada", birthday=(3, 14), lang=2), 100); h = self.make(); h.sync("3ds")
        self.put(self.cfg_path(), cfg3ds("EternalOS", birthday=(1, 1), lang=1), 200)
        self.assert_picked_defaults(h.sync("3ds"))

    def test_ds_a_pick_equal_to_the_default_is_set(self):
        self.ds_fw(100, nick="Ada", lang=2, birthday=(3, 14)); h = self.make(); h.sync("ds")
        self.ds_fw(200, nick="EternalOS", lang=1, birthday=(1, 1))
        self.assert_picked_defaults(h.sync("ds"))

    def test_dsi_a_pick_equal_to_the_default_is_set(self):
        self.twl = {n: g.twl_make(nickname="Dee", language=2, colour=2, counter=1) for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        self.put(self.tmp + "/storage/state/dsi/nand.bin", b"x", 100)
        h = self.make(); h.sync("dsi")
        self.twl["TWLCFG1.dat"] = g.twl_make(nickname="EternalOS", language=1, colour=2, counter=5)
        self.put(self.tmp + "/storage/state/dsi/nand.bin", b"y", 200)
        r = h.sync("dsi")
        for k in ("user.nickname", "user.language"):
            self.assertIn(k, r["changed"]); self.assertIn(k, self.store.user_set()); self.assertEqual(self.store.stamp(k), 200)

    def test_a_field_the_home_did_not_change_stays_unset_even_when_it_equals_the_default(self):
        self.ds_fw(100, nick="Ada", lang=1); h = self.make(); h.sync("ds")
        self.ds_fw(200, nick="Bea", lang=1)                              # only the name changed; the language was already English
        h.sync("ds")
        self.assertEqual(self.store.user_set(), ["user.nickname"])

    def test_an_older_host_stamp_is_still_beaten_and_a_newer_one_still_wins_for_a_default_pick(self):
        self.ds_fw(100, nick="Ada"); h = self.make(); h.sync("ds")
        self.store.set_many({"user.nickname": "Host"}, ts=500)
        self.ds_fw(300, nick="EternalOS")                                # the pick is older than the host's own set
        h.sync("ds")
        self.assertEqual(self.store.get("user.nickname"), "Host")

    def test_a_default_pick_is_one_set_the_same_value_again_changes_nothing(self):
        self.ds_fw(100, nick="Ada"); h = self.make(); h.sync("ds")
        self.ds_fw(200, nick="EternalOS"); h.sync("ds")
        self.ds_fw(300, nick="EternalOS", colour=4)
        self.assertEqual(h.sync("ds")["changed"], ["user.colour"]); self.assertEqual(self.store.stamp("user.nickname"), 200)

    def test_the_host_wins_when_it_changed_later(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        self.store.set_many({"user.nickname": "Host"}, ts=500)
        self.ds_fw(300, nick="Guest")
        h.sync("ds")
        self.assertEqual(self.store.get("user.nickname"), "Host")

    def test_the_guest_wins_when_it_changed_later(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        self.store.set_many({"user.nickname": "Host"}, ts=200)
        self.ds_fw(300, nick="Guest")
        h.sync("ds")
        self.assertEqual(self.store.get("user.nickname"), "Guest")

    def test_a_field_the_home_did_not_touch_is_left_to_the_host(self):
        self.ds_fw(100, nick="Same", lang=1); h = self.make(); h.sync("ds")
        self.store.set_many({"user.language": "fr"}, ts=150)
        self.ds_fw(300, nick="Same", lang=1, colour=4)                   # only the colour changed in the guest
        r = h.sync("ds")
        self.assertEqual(self.store.get("user.language"), "fr")
        self.assertEqual(r["changed"], ["user.colour"]); self.assertEqual(self.store.get("user.colour"), 4)

    def test_a_value_equal_to_the_hosts_leaves_the_stamp_alone(self):
        self.ds_fw(100, nick="Old"); h = self.make(); h.sync("ds")
        self.store.set_many({"user.nickname": "New"}, ts=150)
        self.ds_fw(300, nick="New")                                      # the launch override wrote the host's name into the firmware
        r = h.sync("ds")
        self.assertEqual(r["changed"], []); self.assertEqual(self.store.stamp("user.nickname"), 150)

    def test_dsi_reads_twlcfg_when_melonds_is_stopped_and_never_while_it_runs(self):
        self.twl = {n: g.twl_make(nickname="Dee", language=1, colour=2, counter=1) for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        self.put(self.tmp + "/storage/state/dsi/nand.bin", b"x", 100)
        h = self.make(); h.sync("dsi")
        self.twl["TWLCFG1.dat"] = g.twl_make(nickname="Eve", language=2, colour=9, counter=5)
        self.put(self.tmp + "/storage/state/dsi/nand.bin", b"y", 200)
        h.fb.nand_cli = lambda *a: self.fail("the NAND is in use by melonDS")
        h.sync("dsi", phase="poll")                                      # no TWLCFG read while running
        self.assertEqual(self.store.get("user.nickname"), "EternalOS")
        h.fb.nand_cli = self.nand_cli
        h.sync("dsi")
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.language"), self.store.get("user.colour")), ("Eve", "fr", 9))

    def test_a_home_still_in_its_first_run_is_left_to_onboarding(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        h.fb._save(dict(h.fb._load(), onboard={"home": "ds", "state": "armed"}))
        self.ds_fw(300, nick="Mid")
        h.fb.onboard_status = lambda: {"home": "ds", "state": "armed"}
        h.sync("ds")
        self.assertEqual(self.store.get("user.nickname"), "EternalOS")

    def test_empty_missing_and_malformed_guest_data_change_nothing(self):
        h = self.make()
        for home in ("3ds", "ds", "dsi"):
            self.assertEqual(h.sync(home)["changed"], [])                # no file at all
        self.put(self.cfg_path(), b"", 100); self.put(self.ds_path(), b"\x00" * 10, 100)
        self.put(self.tmp + "/storage/state/dsi/firmware.bin", b"junk", 100)
        for home in ("3ds", "ds"):
            self.assertEqual(h.sync(home)["changed"], [])
        self.assertEqual(self.store.get("user.nickname"), "EternalOS"); self.assertEqual(self.joined, [])
        self.assertTrue(any("not read" in m for m in self.logs))

    def test_both_firmware_copies_lost_changes_nothing(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        with open(self.ds_path(), "rb") as f: raw = f.read()
        self.put(self.ds_path(), g.fw_mark_unset(raw), 300)
        self.assertEqual(h.sync("ds")["changed"], []); self.assertEqual(self.store.get("user.nickname"), "EternalOS")

    def test_a_bad_value_is_dropped_the_rest_still_syncs(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        self.store.values["user.nickname"] = "EternalOS"
        self.ds_fw(300, nick="x" * 10, lang=3)
        orig = self.store._ok
        self.store._ok = staticmethod(lambda k, v: False if k == "user.nickname" else orig(k, v))
        h.sync("ds")
        self.assertEqual(self.store.get("user.language"), "de"); self.assertEqual(self.store.get("user.nickname"), "EternalOS")

    def test_a_crash_between_the_store_and_the_baseline_is_replayed_not_lost(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        self.ds_fw(300, nick="Guest")
        h._save_state = lambda: (_ for _ in ()).throw(OSError("power cut"))
        with self.assertRaises(OSError): h.sync("ds")
        self.assertEqual(self.store.get("user.nickname"), "Guest")      # the setting is in the store already
        h2 = self.make(); self.assertEqual(h2.sync("ds")["changed"], ["user.nickname"] if self.store.get("user.nickname") != "Guest" else [])
        self.assertEqual(self.store.get("user.nickname"), "Guest")

    def test_a_crash_before_the_store_write_leaves_the_baseline_so_the_change_is_found_again(self):
        self.ds_fw(100); h = self.make(); h.sync("ds")
        self.ds_fw(300, nick="Guest")
        real = self.store.set_many
        self.store.set_many = lambda *a, **k: (_ for _ in ()).throw(OSError("disk full"))
        with self.assertRaises(OSError): h.sync("ds")
        self.store.set_many = real
        self.assertEqual(self.make().sync("ds")["changed"], ["user.nickname"]); self.assertEqual(self.store.get("user.nickname"), "Guest")

    def test_a_corrupt_state_file_is_a_new_baseline_not_a_crash(self):
        self.ds_fw(100); open(self.tmp + "/homesync.json", "w").write("{not json")
        r = self.make().sync("ds"); self.assertTrue(r["baseline"]); self.assertEqual(r["changed"], [])

    def test_nothing_runs_for_an_unknown_home(self):
        with self.assertRaises(ValueError): self.make().sync("../x")


class ZeroRtc(Base):
    """melonDS keeps a guest clock change as `[Instance0.RTC] Offset`; the handheld's clock already carries it, so it is zeroed before the home starts."""
    TOML = "[Instance0]\nFoo = 1\n[Instance0.RTC]\nOffset = 3600\nOther = 5\n[Instance1.RTC]\nOffset = 99\n"

    def run_zero(self, text, running=None, home="ds"):
        h = self.make()
        h.running = lambda: running
        path = h._toml(home)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f: f.write(text)
        res = {"wrote": []}
        h._zero_rtc(home, res)
        with open(path) as f: return f.read(), res

    def test_the_offset_of_the_first_instance_is_zeroed_and_nothing_else_changes(self):
        out, res = self.run_zero(self.TOML)
        self.assertEqual(out, self.TOML.replace("Offset = 3600", "Offset = 0"))
        self.assertEqual(res["wrote"], ["ds.rtc"])

    def test_a_zero_offset_and_a_missing_file_write_nothing(self):
        out, res = self.run_zero(self.TOML.replace("3600", "0"))
        self.assertEqual((out, res["wrote"]), (self.TOML.replace("3600", "0"), []))
        res = {"wrote": []}
        self.make()._zero_rtc("dsi", res)
        self.assertEqual(res["wrote"], [])

    def test_the_home_that_runs_now_and_a_linked_file_are_left_alone(self):
        out, res = self.run_zero(self.TOML, running="ds")
        self.assertEqual((out, res["wrote"]), (self.TOML, []))
        h = self.make()
        real = self.tmp + "/real.toml"
        with open(real, "w") as f: f.write(self.TOML)
        path = h._toml("dsi")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        os.symlink(real, path)
        res = {"wrote": []}
        h._zero_rtc("dsi", res)
        with open(real) as f: self.assertEqual(f.read(), self.TOML)
        self.assertEqual(res["wrote"], [])

    def test_a_negative_offset_is_zeroed_and_a_non_number_is_kept(self):
        out, _ = self.run_zero("[Instance0.RTC]\nOffset = -90\n")
        self.assertEqual(out, "[Instance0.RTC]\nOffset = 0\n")
        out, res = self.run_zero("[Instance0.RTC]\nOffset = soon\n")
        self.assertEqual((out, res["wrote"]), ("[Instance0.RTC]\nOffset = soon\n", []))


class WifiFromTheMenus(Base):
    def setUp(self):
        super().setUp()
        self.ds_fw(100); self.h = self.make(); self.h.sync("ds")

    def test_a_saved_wep_connection_is_joined_once(self):
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")])
        r = self.h.sync("ds")
        self.assertEqual(self.joined, [("Cafe", "wep", "0123456789")]); self.assertEqual(r["wifi"], "Cafe")
        self.ds_fw(300, aps=[g.ap_make("Cafe", "wep", "0123456789")])    # the file was rewritten, the slot is the same
        self.h.sync("ds"); self.assertEqual(len(self.joined), 1)

    def test_an_open_connection_in_the_ds_menu(self):
        self.ds_fw(200, aps=[g.ap_make("Open", "open", "")]); self.h.sync("ds")
        self.assertEqual(self.joined, [("Open", "open", "")])

    def test_a_dsi_wpa_slot_is_joined(self):
        self.put(self.dsi_fw_path(), firmware(None, ext_aps=[g.ap_ext_make("Home", "wpa2", PSK)]), 100)
        self.put(self.tmp + "/storage/state/dsi/nand.bin", b"x", 100)
        self.twl = {n: g.twl_make(nickname="Dee") for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        h = self.make(); h.sync("dsi")
        self.put(self.dsi_fw_path(), firmware(None, ext_aps=[g.ap_ext_make("Home", "wpa2", PSK), g.ap_ext_make("Work", "wpa", "another-pw-1")]), 200)
        h.sync("dsi", phase="poll")
        self.assertEqual(self.joined, [("Home", "wpa2", PSK), ("Work", "wpa", "another-pw-1")])   # "Home" was there before the first look: joined then, once

    def test_a_changed_password_for_the_same_name_is_joined_again(self):
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")]); self.h.sync("ds")
        self.ds_fw(300, aps=[g.ap_make("Cafe", "wep", "abcdefabcd")]); self.h.sync("ds")
        self.assertEqual(self.joined[-1], ("Cafe", "wep", "abcdefabcd")); self.assertEqual(len(self.joined), 2)

    def test_a_deleted_guest_connection_never_deletes_the_host_one(self):
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")]); self.h.sync("ds")
        self.ds_fw(300, aps=[]); self.h.sync("ds")
        self.assertEqual(len(self.joined), 1)

    def test_a_slot_with_a_bad_checksum_is_not_a_connection(self):
        bad = bytearray(g.ap_make("Cafe", "wep", "0123456789")); bad[0x41] ^= 0xFF
        self.ds_fw(200, aps=[bytes(bad)]); self.h.sync("ds")
        self.assertEqual(self.joined, [])

    def test_the_password_is_never_written_to_the_state_file_or_the_log(self):
        self.put(self.dsi_fw_path(), firmware(None, ext_aps=[g.ap_ext_make("Home", "wpa2", PSK)]), 100)
        self.twl = {n: g.twl_make(nickname="Dee") for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        self.put(self.tmp + "/storage/state/dsi/nand.bin", b"x", 100)
        h = self.make(); h.sync("dsi")
        self.put(self.dsi_fw_path(), firmware(None, ext_aps=[g.ap_ext_make("Home", "wpa2", "Other-" + PSK)]), 200)
        h.sync("dsi", phase="poll")
        self.assertEqual(self.joined, [("Home", "wpa2", PSK), ("Home", "wpa2", "Other-" + PSK)])
        for text in (self.read_state_text(), "\n".join(self.logs), repr(h.sync("dsi", phase="poll"))):
            self.assertNotIn(PSK, text)
        for n in os.listdir(self.tmp):                                    # and no file of ours holds it
            p = os.path.join(self.tmp, n)
            if os.path.isfile(p):
                with open(p, "rb") as f: self.assertNotIn(PSK.encode(), f.read(), n)

    def test_a_lost_key_forgets_the_old_tags_instead_of_rejoining_everything(self):
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")]); self.h.sync("ds")
        self.assertEqual(len(self.joined), 1)
        os.remove(self.tmp + "/homesync.json.key")
        h = self.make(); self.ds_fw(300, aps=[g.ap_make("Cafe", "wep", "0123456789")]); h.sync("ds")
        self.assertEqual(len(self.joined), 1)

    def test_the_state_key_file_is_private(self):
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")]); self.h.sync("ds")
        k = self.tmp + "/homesync.json.key"
        self.assertEqual(os.stat(k).st_mode & 0o777, 0o600)

    def test_a_join_that_raises_does_not_break_the_sync(self):
        h = self.make(); h.join = lambda *a: (_ for _ in ()).throw(WifiError("failed"))
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")])
        h.sync("ds"); self.assertTrue(any("not joined" in m for m in self.logs))


class JoinNetwork(unittest.TestCase):
    """`wifi.join`: the one entry for "the user saved this connection in a home" (3DS, DS, DSi, and the PSP home later)."""
    def setUp(self):
        self.w = FakeWifi({"Home": {"security": "wpa2", "signal": 70, "psk": PSK}, "Open": {"security": "open", "signal": 50}})

    def test_a_new_network_takes_the_first_free_slot_and_connects(self):
        r = hs.join_network(self.w, "Home", "wpa2", PSK)
        self.assertEqual((r["slot"], r["linked"]), (1, True)); self.assertEqual(self.w.status()["ssid"], "Home")

    def test_the_same_name_updates_its_own_slot(self):
        self.w.slot_set(1, "Other", "open", ""); self.w.slot_set(2, "Home", "wpa2", "old")
        self.assertEqual(hs.join_network(self.w, "Home", "wpa2", PSK)["slot"], 2)
        self.assertEqual(self.w.profiles[2]["passphrase"], PSK); self.assertEqual(self.w.profiles[1]["ssid"], "Other")

    def test_all_slots_taken_replaces_the_last(self):
        for i, n in enumerate("ABC", 1): self.w.slot_set(i, n, "open", "")
        self.assertEqual(hs.join_network(self.w, "Open", "open", "")["slot"], 3)
        self.assertEqual([self.w.profiles[i]["ssid"] for i in (1, 2, 3)], ["A", "B", "Open"])

    def test_an_identical_slot_is_not_rewritten(self):
        self.w.slot_set(1, "Home", "wpa2", PSK)
        self.w.slot_set = lambda *a, **k: self.fail("rewriting a good slot deletes it first")
        self.assertEqual(hs.join_network(self.w, "Home", "wpa2", PSK)["slot"], 1)

    def test_bad_input_changes_nothing(self):
        for a in (("", "open", ""), ("x" * 33, "open", ""), ("Home", "wpa9", "pw"), ("Home", "wpa2", ""), ("Home", "wpa2", "x" * 64), (None, "open", "")):
            with self.assertRaises(ValueError): hs.join_network(self.w, *a)
        self.assertEqual(self.w.profiles, {})

    def test_a_wrong_password_keeps_the_slot_and_reports_the_error(self):
        r = hs.join_network(self.w, "Home", "wpa2", "wrongpass1")
        self.assertEqual((r["linked"], r["error"]), (False, "bad_password")); self.assertIn(1, self.w.profiles)

    def test_connect_false_only_stores(self):
        r = hs.join_network(self.w, "Home", "wpa2", PSK, connect=False)
        self.assertEqual(r["slot"], 1); self.assertFalse(r["linked"]); self.assertIsNone(self.w.status()["ssid"])


class Commands(unittest.TestCase):
    def setUp(self):
        from sysbridge import Bridge
        self.tmp = tempfile.mkdtemp(prefix="hs-cmd-")
        self.w = FakeWifi({"Home": {"security": "wpa2", "signal": 70, "psk": PSK}})
        f = fb.FirstBoot(self.tmp + "/fb.json", Store(self.tmp + "/s.json"), roots=[self.tmp + "/system"], nand=self.tmp + "/nand", storage=self.tmp, need_mount=False)
        self.b = Bridge(self.w, store=f.store, firstboot=f)

    def test_wifi_join_command(self):
        r = self.b.handle({"cmd": "wifi.join", "ssid": "Home", "security": "wpa2", "passphrase": PSK})
        self.assertTrue(r["linked"]); self.assertEqual(r["slot"], 1)

    def test_the_azahar_launcher_and_the_switch_call_it(self):
        root = os.path.join(HERE, "..", "..")
        with open(os.path.join(root, "stage/overlay/usr/local/bin/eternalos-azahar")) as f:
            self.assertIn('homes.sync", home="3ds", phase="start"', f.read())

    def test_homes_sync_command_with_nothing_to_read(self):
        r = self.b.handle({"cmd": "homes.sync", "home": "ds"})
        self.assertEqual(r["changed"], [])
        with self.assertRaises(ValueError): self.b.handle({"cmd": "homes.sync", "home": "../x"})


class PspHome(Base):
    """The PSP home keeps its settings in ppsspp.ini (modes/common/psphome.py): the same baseline, stamps and last-write-wins as the other homes."""
    def ini_path(self): return self.tmp + "/psp/config/ppsspp.ini"

    def ini(self, text, mtime):
        self.put(self.ini_path(), text.encode(), mtime)

    def make(self):
        h = super().make(); h.psp_ini = self.ini_path(); return h

    def test_the_first_look_is_a_baseline_then_a_name_set_in_the_xmb_reaches_the_host(self):
        h = self.make()
        self.ini("[SystemParam]\nNickName = Old_Name\nGameLanguage = 1\n", 100)
        self.assertTrue(h.sync("psp")["baseline"]); self.assertEqual(self.store.get("user.nickname"), "EternalOS")
        self.ini("[SystemParam]\nNickName = Player_D\nGameLanguage = 4\n", 200)
        r = h.sync("psp")
        self.assertEqual(sorted(r["changed"]), ["user.language", "user.nickname"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.language")), ("Player_D", "de"))

    def test_the_host_wins_when_it_changed_later(self):
        h = self.make()
        self.ini("[SystemParam]\nNickName = Old_Name\n", 100); h.sync("psp")
        self.ini("[SystemParam]\nNickName = Player_D\n", 200)
        self.store.set_many({"user.nickname": "HostSet"}, ts=300)
        self.assertEqual(h.sync("psp")["changed"], []); self.assertEqual(self.store.get("user.nickname"), "HostSet")

    def test_what_we_seeded_is_not_a_change(self):
        import psphome
        h = self.make()
        self.ini("[SystemParam]\nNickName = Old_Name\n", 100); h.sync("psp")
        self.store.set_many({"user.nickname": "Player_D", "user.language": "fr", "time.zone": "America/Chicago"}, ts=150)
        sp = psphome.system_param({k: self.store.get(k) for k in ("user.nickname", "user.language", "time.zone")})
        self.ini("[SystemParam]\n" + "".join(f"{k} = {v}\n" for k, v in sp.items()), 200)       # the seed, written after the host's change
        self.assertEqual(h.sync("psp")["changed"], []); self.assertEqual(self.store.get("time.zone"), "America/Chicago")

    def test_a_time_zone_picked_in_the_xmb_is_a_fixed_zone_in_the_store(self):
        h = self.make()
        self.store.set_many({"time.zone": "America/Chicago"}, ts=50)
        self.ini("[SystemParam]\nTimeZone = -360\n", 100); h.sync("psp")
        self.ini("[SystemParam]\nTimeZone = 540\n", 200)
        self.assertEqual(h.sync("psp")["changed"], ["time.zone"]); self.assertEqual(self.store.get("time.zone"), "Etc/GMT-9")

    def test_a_key_the_store_does_not_have_yet_is_dropped_not_a_crash(self):
        h = self.make()
        self.ini("[SystemParam]\nNickName = Old_Name\n", 100); h.sync("psp")
        self.ini("[SystemParam]\nNickName = Player_D\nParamTimeFormat = 1\n", 200)
        r = h.sync("psp")
        # the time format the home's file gained is the user's pick: it counts as set although it equals the default (12h)
        self.assertEqual(r["changed"], ["user.nickname", "time.format"]); self.assertEqual(self.store.get("user.nickname"), "Player_D")
        self.assertEqual(self.store.stamp("time.format"), 200)

    def test_missing_empty_and_broken_files_change_nothing(self):
        h = self.make()
        self.assertFalse(h.sync("psp")["changed"])                       # no ini at all
        self.ini("", 100); h.sync("psp")
        for text in ("garbage \x00\xff", "[SystemParam]\nNickName = \n", "[SystemParam]\nNickName = ab\nGameLanguage = 99\nTimeZone = zz\n"):
            self.ini(text, 300)
            self.assertEqual(h.sync("psp")["changed"], [], text)
        self.assertEqual(self.store.get("user.nickname"), "EternalOS")

    def test_no_wifi_comes_from_the_ini(self):
        h = self.make()
        self.ini("[SystemParam]\nNickName = Old_Name\n", 100); h.sync("psp")
        self.ini("[SystemParam]\nNickName = Player_D\n[Network]\nEnableWlan = True\n", 200); h.sync("psp")
        self.assertEqual(self.joined, [])

    def test_poll_notices_the_file_changing(self):
        h = self.make()
        self.ini("[SystemParam]\nNickName = Old_Name\n", 100)
        self.assertTrue(h.poll("psp"))                                   # the first stat is a baseline sync
        self.assertFalse(h.poll("psp"))                                  # nothing changed since
        self.ini("[SystemParam]\nNickName = Player_D\n", 200)
        self.assertTrue(h.poll("psp")); self.assertEqual(self.store.get("user.nickname"), "Player_D")

    def test_a_default_image_without_the_psp_home_reads_nothing(self):
        h = super().make()                                           # no psp_ini, and modes.json has no psp home in a default image
        import modelib
        orig = modelib.load_modes
        modelib.load_modes = lambda *a, **k: {"modes": {}}
        try: self.assertEqual(h.sync("psp")["changed"], [])
        finally: modelib.load_modes = orig


if __name__ == "__main__":
    unittest.main()
