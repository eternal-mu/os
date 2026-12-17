"""One set of settings for the handheld and every home, both ways (docs/home-settings.md): the guest-file writers (modes/common/guestcfg.py),
the host -> home push, networks both ways, the clock. All bytes are synthetic; every writer fails safe on empty or malformed input."""
import os, stat, struct, sys, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
import guestcfg as g  # noqa: E402
from test_homesync import cfg3ds, Base, PSK  # noqa: E402
from test_onboarding import firmware, USER_OFF  # noqa: E402
import homesync as hs  # noqa: E402
import firstboot as fb  # noqa: E402
from backends import FakeWifi  # noqa: E402


class CfgWriters(unittest.TestCase):
    def test_user_fields_round_trip_and_nothing_else_moves(self):
        b = cfg3ds("Ada", (3, 14), 1)
        n = g.cfg_set_user(b, nickname="Bea", birthday=(7, 4), lang_id=3)
        r = g.cfg_read(n)
        self.assertEqual((r["nickname"], r["birthday"], r["language"]), ("Bea", "7-4", "de"))
        self.assertEqual(len(n), g.CFG_SIZE)
        self.assertEqual(g.cfg_blocks(n)[g.SETUP_BLOCK], g.cfg_blocks(b)[g.SETUP_BLOCK])
        self.assertEqual(g.cfg_blocks(n)[g.USERNAME_BLOCK][20:], g.cfg_blocks(b)[g.USERNAME_BLOCK][20:])   # the block's tail is the guest's own

    def test_a_missing_user_block_is_created(self):
        r = g.cfg_read(g.cfg_set_user(g.cfg_blank(), nickname="Cy", birthday=(1, 2), lang_id=0))
        self.assertEqual((r["nickname"], r["birthday"], r["language"]), ("Cy", "1-2", "ja"))

    def test_same_values_change_no_byte(self):
        b = cfg3ds("Ada", (3, 14), 1)
        self.assertEqual(g.cfg_set_user(b, nickname="Ada", birthday=(3, 14), lang_id=1), b)

    def test_a_long_or_wide_name_fits_ten_utf16_units(self):
        r = g.cfg_read(g.cfg_set_user(cfg3ds(), nickname="ABCDEFGHIJKLMNOP"))
        self.assertEqual(r["nickname"], "ABCDEFGHIJ")
        r = g.cfg_read(g.cfg_set_user(cfg3ds(), nickname="Ab\U0001F600" * 5))        # astral characters take two units each
        self.assertLessEqual(len((r["nickname"] or "").encode("utf-16-le")), 20)

    def test_bad_input_raises_and_returns_nothing(self):
        for bad in (b"", b"\0" * 10, b"\xff" * g.CFG_SIZE):
            with self.assertRaises(g.FormatError): g.cfg_set_user(bad, nickname="x")
        with self.assertRaises(ValueError): g.cfg_set_user(cfg3ds(), nickname="  ")
        with self.assertRaises(ValueError): g.cfg_set_user(cfg3ds(), birthday=(13, 1))
        with self.assertRaises(ValueError): g.cfg_set_user(cfg3ds(), lang_id=9)

    def test_a_wifi_slot_round_trips_and_other_slots_stay(self):
        b = g.cfg_put(cfg3ds(), g.WIFI_BLOCKS[0], g.cfg_wifi_make("Keep", "wpa2", "keep-this-pw"), g.ACCESS_GLOBAL)
        n = g.cfg_set_wifi(b, 1, "Home", "wpa2", PSK)
        self.assertEqual([w["ssid"] for w in g.cfg_read(n)["wifi"]], ["Keep", "Home"])
        self.assertEqual(g.cfg_read(n)["wifi"][1]["passphrase"], PSK)
        with self.assertRaises(ValueError): g.cfg_set_wifi(b, 3, "x", "open", "")

    def test_time_offset_is_zeroed_only_where_it_exists(self):
        b = g.cfg_put(cfg3ds(), g.USER_TIME_OFFSET_BLOCK, struct.pack("<q", 3600000), g.ACCESS_SYSTEM)
        self.assertEqual(g.cfg_read(g.cfg_set_time_offset(b, 0))["time_offset_s"], 0)
        c = cfg3ds()
        self.assertEqual(g.cfg_set_time_offset(c, 0), c)                               # absent: nothing created


class FwWriters(unittest.TestCase):
    def fw(self, **kw): return firmware(g.fw_user_make(nickname="Dee"), **kw)

    def test_ds_slot_open_and_wep(self):
        n = g.fw_set_ap(self.fw(), 0, "Open", "open", "")
        n = g.fw_set_ap(n, 2, "Cafe", "wep", "abcde")                        # 5 ASCII characters = a 40-bit key
        n = g.fw_set_ap(n, 1, "Hex", "wep", "0123456789")                    # 10 hex digits
        got = {a["ssid"]: a for a in g.fw_access_points(n)}
        self.assertEqual((got["Open"]["security"], got["Cafe"]["security"], got["Hex"]["security"]), ("open", "wep", "wep"))
        self.assertEqual(got["Cafe"]["passphrase"], b"abcde".hex()); self.assertEqual(got["Hex"]["passphrase"], "0123456789")
        self.assertEqual(g.fw_user(n), g.fw_user(self.fw()))                  # the user settings are untouched

    def test_dsi_ext_slot_wpa(self):
        n = g.fw_set_ext_ap(self.fw(), 1, "Home", "wpa2", PSK)
        self.assertEqual([(a["ssid"], a["security"], a["passphrase"]) for a in g.fw_access_points(n)], [("Home", "wpa2", PSK)])
        h = "ab" * 32                                                         # a 64-hex PSK is stored as the 32 raw bytes
        n = g.fw_set_ext_ap(n, 2, "Hexed", "wpa", h)
        self.assertEqual([a["passphrase"] for a in g.fw_access_points(n)][1], h)

    def test_only_the_slot_moves(self):
        a = self.fw(aps=[g.ap_make("Old", "open", "")])
        n = g.fw_set_ap(a, 1, "New", "open", "")
        off = USER_OFF - 0x400
        self.assertEqual(n[:off + 0x100], a[:off + 0x100]); self.assertEqual(n[off + 0x200:], a[off + 0x200:])

    def test_slot_state(self):
        a = self.fw(aps=[g.ap_make("Old", "open", ""), b"\0" * 0x100], ext_aps=[None, None, b"\x12" * 0x200])
        self.assertEqual([g.fw_slot_state(a, "ds", i)[0] for i in range(3)], ["ap", "empty", "empty"])
        self.assertEqual([g.fw_slot_state(a, "ext", i)[0] for i in range(3)], ["empty", "empty", "bad"])

    def test_bad_input_raises(self):
        for bad in (b"", b"\xff" * 0x40000, b"\0" * 10):
            with self.assertRaises(g.FormatError): g.fw_set_ap(bad, 0, "x", "open", "")
        with self.assertRaises(ValueError): g.fw_set_ap(self.fw(), 3, "x", "open", "")
        with self.assertRaises(ValueError): g.fw_set_ap(self.fw(), 0, "x", "wpa2", PSK)       # no WPA in the DS slots
        with self.assertRaises(ValueError): g.fw_set_ap(self.fw(), 0, "x", "wep", "123")      # not a WEP key length
        with self.assertRaises(ValueError): g.fw_set_ext_ap(self.fw(), 0, "x", "open", "")
        with self.assertRaises(ValueError): g.fw_set_ap(self.fw(), 0, "", "open", "")
        with self.assertRaises(ValueError): g.fw_set_ap(self.fw(), 0, "x" * 33, "open", "")


EPOCH = 1_800_000_000


class FakeClock:
    def __init__(self, ntp=True): self.t, self.ntp, self.sets, self.zones = EPOCH, ntp, [], []
    def get(self): return self.t
    def set(self, e): self.sets.append(e); self.t = e; self.ntp = False
    def ntp_on(self): return self.ntp


class Shared(Base):
    def setUp(self):
        super().setUp()
        self.wifi, self.clock, self.applied, self.running = FakeWifi(), FakeClock(), [], None

    def make(self):
        f = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.nand, storage=self.tmp + "/storage", need_mount=False)
        f.nand_cli = self.nand_cli
        return hs.HomeSync(f, self.store, self.tmp + "/homesync.json", log=self.logs.append, spawn=lambda fn: fn(), wifi=self.wifi, clock=self.clock,
                           on_apply=lambda k, v: self.applied.append((k, v)), running=lambda: self.running, now=lambda: EPOCH)

    def cfg(self, **kw): return g.cfg_read(open(self.cfg_path(), "rb").read())
    def toml_path(self, home): return self.tmp + "/storage/run/%s/xdg/melonDS/melonDS.toml" % home
    def toml(self, home, offset, mtime):
        self.put(self.toml_path(home), ("[Instance0.RTC]\nSyncToHost = true\nOffset = %d\n" % offset).encode(), mtime)
    def cfg_with(self, offset_ms=None, nets=(), **kw):
        b = cfg3ds(**kw)
        if offset_ms is not None: b = g.cfg_put(b, g.USER_TIME_OFFSET_BLOCK, struct.pack("<q", offset_ms), g.ACCESS_SYSTEM)
        for i, (ssid, sec, pw) in enumerate(nets): b = g.cfg_set_wifi(b, i, ssid, sec, pw)
        return b


class PushTo3ds(Shared):
    def test_the_stores_name_birthday_and_language_reach_the_3ds_config_at_start(self):
        self.put(self.cfg_path(), cfg3ds("Ada", (3, 14), 1), 100); h = self.make(); h.sync("3ds")
        self.store.set_many({"user.nickname": "Bea", "user.birthday": "7-4", "user.language": "de"}, ts=500)
        r = h.sync("3ds", phase="start")
        c = self.cfg()
        self.assertEqual((c["nickname"], c["birthday"], c["language"]), ("Bea", "7-4", "de")); self.assertIn("3ds.config", r["wrote"])

    def test_stop_and_poll_never_write_the_guest_file(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100); h = self.make(); h.sync("3ds")
        self.store.set_many({"user.nickname": "Bea"}, ts=500)
        for ph in ("stop", "poll"): h.sync("3ds", phase=ph)
        self.assertEqual(self.cfg()["nickname"], "Ada")

    def test_nothing_is_written_while_the_home_runs(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100); h = self.make(); h.sync("3ds")
        self.store.set_many({"user.nickname": "Bea"}, ts=500); self.running = "3ds"
        self.assertEqual(h.sync("3ds", phase="start")["wrote"], []); self.assertEqual(self.cfg()["nickname"], "Ada")

    def test_an_unchanged_file_is_not_rewritten_and_no_temp_file_stays(self):
        self.put(self.cfg_path(), cfg3ds("Ada", (1, 1), 1), 100); self.store.set_many({"user.nickname": "Ada"}, ts=1); h = self.make(); h.sync("3ds")
        self.assertEqual(h.sync("3ds", phase="start")["wrote"], []); self.assertEqual(os.stat(self.cfg_path()).st_mtime, 100)
        self.assertEqual(os.listdir(os.path.dirname(self.cfg_path())), ["config"])

    def test_the_file_keeps_its_mode_and_nothing_half_written_stays(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100); os.chmod(self.cfg_path(), 0o640); h = self.make(); h.sync("3ds")
        self.store.set_many({"user.nickname": "Bea"}, ts=500); h.sync("3ds", phase="start")
        self.assertEqual(stat.S_IMODE(os.stat(self.cfg_path()).st_mode), 0o640); self.assertEqual(os.listdir(os.path.dirname(self.cfg_path())), ["config"])

    def test_the_homes_own_newer_change_wins_and_is_kept(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100); h = self.make(); h.sync("3ds")
        self.store.set_many({"user.nickname": "Host"}, ts=200)
        self.put(self.cfg_path(), cfg3ds("Guest"), 300)
        h.sync("3ds", phase="start")
        self.assertEqual((self.store.get("user.nickname"), self.cfg()["nickname"]), ("Guest", "Guest"))

    def test_empty_missing_and_malformed_files_change_nothing(self):
        h = self.make()
        self.assertEqual(h.sync("3ds", phase="start")["wrote"], [])                  # no file yet
        for bad in (b"", b"\0" * 100, b"\xff" * g.CFG_SIZE):
            self.put(self.cfg_path(), bad, 100); self.logs.clear()
            self.assertEqual(h.sync("3ds", phase="start")["wrote"], [])
            with open(self.cfg_path(), "rb") as f: self.assertEqual(f.read(), bad)
        self.assertTrue(all("Ada" not in l for l in self.logs))

    def test_a_home_in_its_first_run_is_left_alone(self):
        self.put(self.cfg_path(), cfg3ds("Ada"), 100); h = self.make()
        h.fb.onboard_status = lambda: {"home": "3ds", "state": "armed"}
        self.assertEqual(h.sync("3ds", phase="start")["wrote"], []); self.assertEqual(self.cfg()["nickname"], "Ada")

    def test_a_symlinked_guest_file_is_refused(self):
        real = self.tmp + "/real-config"; self.put(real, cfg3ds("Ada"), 100)
        os.makedirs(os.path.dirname(self.cfg_path())); os.symlink(real, self.cfg_path())
        h = self.make(); h.sync("3ds"); self.store.set_many({"user.nickname": "Bea"}, ts=500)
        self.assertEqual(h.sync("3ds", phase="start")["wrote"], [])
        self.assertEqual(g.cfg_read(open(real, "rb").read())["nickname"], "Ada")


class NetworksBothWays(Shared):
    HOST = (("Home", "wpa2", PSK), ("Cafe", "wep", "abcde"), ("Open", "open", ""))

    def host(self, *nets):
        for i, n in enumerate(nets, 1): self.wifi.slot_set(i, *n)

    def test_the_handhelds_networks_land_in_the_3ds_slots_by_number(self):
        self.host(*self.HOST); self.put(self.cfg_path(), cfg3ds(), 100); h = self.make(); h.sync("3ds")
        h.sync("3ds", phase="start")
        self.assertEqual([(w["ssid"], w["security"], w["passphrase"]) for w in self.cfg()["wifi"]], list(self.HOST))

    def test_a_guest_network_the_host_does_not_know_is_kept_and_joined_not_overwritten(self):
        self.put(self.cfg_path(), self.cfg_with(nets=[("Mine", "wpa2", "my-own-pass-1")]), 100)
        self.host(("Home", "wpa2", PSK)); h = self.make(); h.sync("3ds", phase="start")
        ssids = [w["ssid"] for w in self.cfg()["wifi"]]
        self.assertIn("Mine", ssids); self.assertIn("Home", ssids)                    # kept, and the host's went to a free slot
        self.assertIn("Mine", [self.wifi.slot_get(i).get("ssid") for i in (1, 2, 3)]) # offered to the host at the same look (existing connection, not skipped as baseline)

    def test_a_known_slot_with_an_old_password_is_replaced(self):
        self.put(self.cfg_path(), self.cfg_with(nets=[("Home", "wpa2", "old-password-1")]), 100)
        self.host(("Home", "wpa2", PSK)); h = self.make(); h.sync("3ds", phase="start")
        self.assertIn(("Home", PSK), [(w["ssid"], w["passphrase"]) for w in self.cfg()["wifi"]])

    def test_pushed_networks_are_not_joined_again_at_the_next_look(self):
        self.host(*self.HOST); self.put(self.cfg_path(), cfg3ds(), 100); h = self.make(); h.sync("3ds")
        h.sync("3ds", phase="start"); self.wifi.current = None
        self.put(self.cfg_path(), open(self.cfg_path(), "rb").read(), 300)
        h.sync("3ds", phase="stop"); self.assertIsNone(self.wifi.current)             # no join, no reconnect

    def test_a_network_saved_in_the_ds_menu_reaches_the_host_then_the_3ds(self):
        self.ds_fw(100); self.put(self.cfg_path(), cfg3ds(), 100); h = self.make(); h.sync("ds"); h.sync("3ds")
        self.ds_fw(200, aps=[g.ap_make("Cafe", "wep", "0123456789")]); h.sync("ds", phase="stop")
        self.assertEqual(self.wifi.slot_get(1)["ssid"], "Cafe")
        h.sync("3ds", phase="start")
        self.assertEqual([w["ssid"] for w in self.cfg()["wifi"]], ["Cafe"])

    def test_a_network_saved_in_the_3ds_menu_reaches_the_host_and_the_dsi(self):
        self.put(self.cfg_path(), cfg3ds(), 100); h = self.make(); h.sync("3ds")
        self.put(self.cfg_path(), self.cfg_with(nets=[("Home", "wpa2", PSK)]), 200); h.sync("3ds", phase="stop")
        self.assertEqual((self.wifi.slot_get(1)["ssid"], self.wifi.slot_get(1)["passphrase"]), ("Home", PSK))
        self.put(self.dsi_fw_path(), firmware(None), 100)
        h.sync("dsi", phase="start")
        self.assertEqual([(a["ssid"], a["security"]) for a in g.fw_access_points(open(self.dsi_fw_path(), "rb").read())], [("Home", "wpa2")])

    def test_ds_slots_take_open_and_wep_only_wpa_waits_for_the_dsi(self):
        self.host(*self.HOST); self.ds_fw(100); h = self.make(); h.sync("ds"); h.sync("ds", phase="start")
        got = g.fw_access_points(open(self.ds_path(), "rb").read())
        self.assertEqual(sorted((a["ssid"], a["security"]) for a in got), [("Cafe", "wep"), ("Open", "open")])
        self.put(self.dsi_fw_path(), firmware(None), 100); self.put(self.tmp + "/storage/state/dsi/nand.bin", b"x", 100)
        self.twl = {n: g.twl_make(nickname="Dee") for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        h.sync("dsi"); h.sync("dsi", phase="start")
        got = g.fw_access_points(open(self.dsi_fw_path(), "rb").read())
        self.assertEqual(sorted((a["ssid"], a["security"], a["passphrase"]) for a in got), [("Cafe", "wep", b"abcde".hex()), ("Home", "wpa2", PSK), ("Open", "open", "")])

    def test_a_key_no_slot_can_hold_is_skipped_with_a_log_line_and_no_value(self):
        self.host(("Long", "wep", "0123456789abcdef"), ("Open", "open", "")); self.ds_fw(100); h = self.make(); h.sync("ds"); h.sync("ds", phase="start")
        self.assertEqual([a["ssid"] for a in g.fw_access_points(open(self.ds_path(), "rb").read())], ["Open"])
        self.assertTrue(all("0123456789abcdef" not in l for l in self.logs))

    def test_full_unknown_slots_are_never_overwritten(self):
        full = [g.ap_make(n, "open", "") for n in ("A", "B", "C")]
        self.ds_fw(100, aps=full); self.host(("Home", "wep", "abcde")); h = self.make(); h.sync("ds"); h.sync("ds", phase="start")
        self.assertEqual(sorted(a["ssid"] for a in g.fw_access_points(open(self.ds_path(), "rb").read()) if a["ssid"] in "ABCHome"), ["A", "B", "C"])

    def test_nothing_is_written_to_a_running_homes_firmware_and_never_the_users_original(self):
        self.host(*self.HOST); self.ds_fw(100); h = self.make(); h.sync("ds"); self.running = "ds"
        before = open(self.ds_path(), "rb").read(); self.assertEqual(h.sync("ds", phase="start")["wrote"], [])
        self.assertEqual(open(self.ds_path(), "rb").read(), before)
        self.running = None
        orig = os.path.join(self.root, "ds", "firmware.bin"); os.makedirs(os.path.dirname(orig), exist_ok=True)
        os.remove(self.ds_path()); os.symlink(orig, self.ds_path()); self.put(orig, before, 100)
        h.sync("ds", phase="start"); self.assertEqual(open(orig, "rb").read(), before)

    def test_passwords_stay_in_the_guest_slot_and_networkmanager(self):
        self.host(*self.HOST); self.put(self.cfg_path(), cfg3ds(), 100); h = self.make(); h.sync("3ds"); r = h.sync("3ds", phase="start")
        for text in (self.read_state_text(), "\n".join(self.logs), repr(r)): self.assertNotIn(PSK, text)
        for n in os.listdir(self.tmp):
            p = os.path.join(self.tmp, n)
            if os.path.isfile(p) and n != "fb.json.key" and "config" not in n:
                with open(p, "rb") as f: self.assertNotIn(PSK.encode(), f.read(), n)


class TheClock(Shared):
    def setUp(self):
        super().setUp()
        self.put(self.cfg_path(), self.cfg_with(offset_ms=0), 100); self.h = self.make(); self.h.sync("3ds")

    def test_a_time_set_in_the_3ds_settings_sets_the_handhelds_clock_and_turns_automatic_time_off(self):
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 200)
        r = self.h.sync("3ds", phase="stop")
        self.assertEqual(self.clock.sets, [EPOCH + 3600]); self.assertTrue(r["ntp_off"]); self.assertTrue(r["clock"])
        self.assertTrue(any("automatic time" in l for l in self.logs))

    def test_the_report_only_says_so_when_automatic_time_was_on(self):
        self.clock.ntp = False; self.put(self.cfg_path(), self.cfg_with(offset_ms=-120_000), 200)
        r = self.h.sync("3ds", phase="stop"); self.assertEqual(self.clock.sets, [EPOCH - 120]); self.assertFalse(r["ntp_off"])

    def test_the_same_offset_is_not_applied_twice_and_the_next_start_zeroes_it(self):
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 200)
        self.h.sync("3ds", phase="stop"); self.h.sync("3ds", phase="start")
        self.assertEqual(len(self.clock.sets), 1)
        self.assertEqual(g.cfg_read(open(self.cfg_path(), "rb").read())["time_offset_s"], 0)

    def test_the_second_run_can_move_the_clock_again(self):
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 200); self.h.sync("3ds", phase="stop"); self.h.sync("3ds", phase="start")
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 400); self.h.sync("3ds", phase="stop")
        self.assertEqual(len(self.clock.sets), 2)

    def test_the_ds_menu_clock_comes_from_the_emulators_saved_offset(self):
        self.ds_fw(100); self.toml("ds", 0, 100); h = self.make(); h.sync("ds")
        self.toml("ds", 7200, 300); r = h.sync("ds", phase="stop")
        self.assertEqual(self.clock.sets, [EPOCH + 7200]); self.assertTrue(r["ntp_off"])

    def test_the_dsi_menu_clock_too_but_never_read_in_a_poll(self):
        self.put(self.dsi_fw_path(), firmware(None), 100); self.put(self.tmp + "/storage/state/dsi/nand.bin", b"x", 100)
        self.twl = {n: g.twl_make(nickname="Dee") for n in ("TWLCFG0.dat", "TWLCFG1.dat")}
        self.toml("dsi", 0, 100); h = self.make(); h.sync("dsi")
        self.toml("dsi", -900, 300); h.sync("dsi", phase="poll"); self.assertEqual(self.clock.sets, [])
        h.sync("dsi", phase="stop"); self.assertEqual(self.clock.sets, [EPOCH - 900])

    def test_a_poll_never_moves_the_clock(self):
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 200); self.h.sync("3ds", phase="poll"); self.assertEqual(self.clock.sets, [])

    def test_a_first_look_is_only_a_baseline(self):
        os.remove(self.tmp + "/homesync.json"); self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 100); h = self.make(); h.sync("3ds")
        self.assertEqual(self.clock.sets, [])

    def test_eternalos_settings_wins_when_it_set_the_clock_later(self):
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 200); self.h.note_clock(300)
        self.h.sync("3ds", phase="stop"); self.assertEqual(self.clock.sets, [])

    def test_tiny_huge_and_nonsense_offsets_change_nothing(self):
        for ms in (5_000, 10 ** 13, -10 ** 13):
            self.put(self.cfg_path(), self.cfg_with(offset_ms=ms), 200 + ms % 7); self.h.sync("3ds", phase="stop")
        self.assertEqual(self.clock.sets, [])
        self.ds_fw(100); self.toml("ds", 0, 100); h = self.make(); h.sync("ds")
        for bad in (b"", b"Offset = lots\n", b"[Instance0.RTC]\nOffset = 9e99\n", b"\xff\xfe"):
            self.put(self.toml_path("ds"), bad, 300); h.sync("ds", phase="stop")
        self.assertEqual(self.clock.sets, [])

    def test_the_log_line_carries_no_time_value(self):
        self.put(self.cfg_path(), self.cfg_with(offset_ms=3_600_000), 200); self.h.sync("3ds", phase="stop")
        self.assertTrue(all("3600" not in l and str(EPOCH) not in l for l in self.logs))


class SharedFieldsInterface(Shared):
    """What the PSP home (and any later home) calls: name, language, time zone, date and time format, the clock. Networks use `wifi.join`."""
    def setUp(self):
        super().setUp(); self.h = self.make()

    def test_fields_are_applied_with_last_write_wins_by_the_homes_own_time(self):
        r = self.h.apply("psp", {"nickname": "Pia", "language": "fr", "time_format": "24h", "date_format": "dmy", "zone": "Europe/Paris"}, mtime=500)
        self.assertEqual(sorted(r["changed"]), ["time.dateformat", "time.format", "time.zone", "user.language", "user.nickname"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("time.zone"), self.store.get("time.format")), ("Pia", "Europe/Paris", "24h"))
        self.assertIn(("time.zone", "Europe/Paris"), self.applied)                    # the system zone follows, as a settings.set would
        self.assertEqual(self.h.apply("psp", {"nickname": "Old"}, mtime=100)["changed"], [])
        self.assertEqual(self.store.get("user.nickname"), "Pia")

    def test_the_clock_and_a_bad_value(self):
        r = self.h.apply("psp", {"epoch": EPOCH + 500, "zone": "Not/AZone", "nickname": "x" * 40}, mtime=500)
        self.assertEqual(self.clock.sets, [EPOCH + 500]); self.assertTrue(r["ntp_off"]); self.assertEqual(r["changed"], [])
        self.assertEqual(self.store.get("user.nickname"), "EternalOS")                 # refused values leave the store alone
        for bad in (-5, 10 ** 12, "soon", True): self.assertFalse(self.h.apply("psp", {"epoch": bad}, mtime=600)["clock"])

    def test_unknown_homes_and_fields_are_refused(self):
        for home in ("", "../x", "a b", 5): 
            with self.assertRaises(ValueError): self.h.apply(home, {"nickname": "x"})
        self.assertEqual(self.h.apply("psp", {"colourx": 3, "user.nickname": "Sneaky"}, mtime=500)["changed"], [])

    def test_the_new_keys_are_settings(self):
        self.store.set("time.format", "24h"); self.store.set("time.dateformat", "ymd")
        with self.assertRaises(ValueError): self.store.set("time.format", "25h")


class OnlyWhatTheUserSet(Shared):
    """Kyle 12-17: the values come only from the user (a home's first-run or settings screen, or EternalOS Settings). The store is a relay."""
    def test_a_default_is_never_written_into_a_home(self):                                   # (a)
        self.put(self.cfg_path(), cfg3ds("Ada", (3, 14), 3), 100); h = self.make(); h.sync("3ds")
        self.assertEqual(self.store.user_set(), [])
        r = h.sync("3ds", phase="start")
        self.assertEqual(r["wrote"], []); c = self.cfg(); self.assertEqual((c["nickname"], c["birthday"], c["language"]), ("Ada", "3-14", "de"))

    def test_only_the_field_the_user_set_is_written(self):                                   # (a)
        self.put(self.cfg_path(), cfg3ds("Ada", (3, 14), 3), 100); h = self.make(); h.sync("3ds")
        self.store.set("user.nickname", "Dee"); h.sync("3ds", phase="start")
        c = self.cfg(); self.assertEqual((c["nickname"], c["birthday"], c["language"]), ("Dee", "3-14", "de"))

    def test_what_one_homes_first_run_answered_reaches_the_next_home_so_the_user_is_asked_once(self):   # (b)
        self.store.set("user.nickname", "Dee"); self.store.set("user.birthday", "7-4"); self.store.set("user.language", "fr")   # as firstboot.onboard_sync stores them
        self.put(self.cfg_path(), cfg3ds("Azahar", (1, 1), 1), 100); h = self.make()
        h.sync("3ds", phase="start")                                                         # the first look at this home is already answered
        c = self.cfg(); self.assertEqual((c["nickname"], c["birthday"], c["language"]), ("Dee", "7-4", "fr"))

    def test_a_value_that_came_from_a_home_is_never_replaced_by_a_default(self):             # (c)
        self.ds_fw(100, nick="Console"); self.put(self.cfg_path(), cfg3ds("Azahar", (1, 1), 3), 100); h = self.make(); h.sync("ds"); h.sync("3ds")
        self.ds_fw(300, nick="Bea"); h.sync("ds", phase="stop")
        self.assertEqual(self.store.get("user.nickname"), "Bea"); self.assertEqual(self.store.user_set(), ["user.nickname"])
        h.sync("3ds", phase="start")
        c = self.cfg(); self.assertEqual((c["nickname"], c["language"], c["birthday"]), ("Bea", "de", "1-1"))   # the name travels, the defaults do not

    def test_user_set_means_a_stamp_or_a_non_default_value(self):
        from store import Store
        import json
        p = self.tmp + "/old.json"
        with open(p, "w") as f: json.dump({"schema": 2, "values": {"user.nickname": "Old", "user.language": "en"}}, f)   # an older file: no stamps
        self.assertEqual(Store(p).user_set(), ["user.nickname"])

    def test_the_melonds_override_carries_only_what_the_user_set(self):
        import modelib
        every = {"user.nickname": "EternalOS", "user.language": "en", "user.birthday": "1-1", "user.colour": -1}
        self.assertEqual(modelib._user_overrides(dict(every, _user_set=[])), {})
        o = modelib._user_overrides(dict(every, **{"user.nickname": "Dee", "_user_set": ["user.nickname"]}))
        self.assertEqual(o, {"Username": "Dee"})
        self.assertIn("Language", modelib._user_overrides(every))                            # an older sysbridge that does not say: as before

    def test_settings_all_says_which_values_the_user_set_and_homes_apply_is_not_for_guests(self):
        from sysbridge import Bridge
        import guestpolicy
        b = Bridge(FakeWifi(), store=self.store)
        self.assertEqual(b.handle({"cmd": "settings.all"})["user_set"], [])
        self.store.set("user.colour", 4); self.assertEqual(b.handle({"cmd": "settings.all"})["user_set"], ["user.colour"])
        self.assertTrue(guestpolicy.refused({"cmd": "homes.apply"})); self.assertTrue(guestpolicy.refused({"cmd": "homes.apply"}, gated=True))

    def test_homes_apply_command(self):
        from sysbridge import Bridge
        f = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=self.nand, storage=self.tmp + "/storage", need_mount=False)
        b = Bridge(FakeWifi(), store=self.store, firstboot=f)
        r = b.handle({"cmd": "homes.apply", "home": "psp", "values": {"nickname": "Pia", "time_format": "24h"}, "mtime": 500})
        self.assertEqual(sorted(r["changed"]), ["time.format", "user.nickname"])
        with self.assertRaises(ValueError): b.handle({"cmd": "homes.apply", "home": "../x", "values": {}})


if __name__ == "__main__":
    unittest.main()
