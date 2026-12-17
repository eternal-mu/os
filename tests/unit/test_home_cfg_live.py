"""The 3DS home reads the shared name, birthday and language live from sysbridge (`homes.cfg`) and sends a change made in 3DS System Settings
straight to the store (`homes.cfg_put`), instead of waiting for the config file to be rewritten before Azahar starts (docs/home-settings.md).
Rule held by every test: only what the user set is answered; nothing the user never set; the config file is never touched by these verbs."""
import os, sys, tempfile, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
import guestpolicy  # noqa: E402
from backends import FakeWifi, WifiError  # noqa: E402
from test_homesync import Base, cfg3ds  # noqa: E402


class LiveCfg(Base):
    def setUp(self):
        super().setUp()
        self.hs = self.make()

    def test_nothing_user_set_answers_nothing(self):
        self.assertEqual(self.hs.live_cfg(), {})            # the EternalOS defaults (name EternalOS, 1-1, en) are never an answer

    def test_only_the_user_set_fields_are_answered_in_3ds_terms(self):
        self.store.set("user.language", "fr")
        self.assertEqual(self.hs.live_cfg(), {"lang_id": 2})
        self.store.set("user.nickname", "Ada"); self.store.set("user.birthday", "3-14")
        self.assertEqual(self.hs.live_cfg(), {"nickname": "Ada", "birthday": "3-14", "lang_id": 2})

    def test_a_long_name_is_cut_to_ten_utf16_units_on_a_character_boundary_like_the_rewrite(self):
        self.store.set("user.nickname", "Abcdefghijk")      # 11 units: the 3DS block holds 10
        self.assertEqual(self.hs.live_cfg()["nickname"], "Abcdefghij")
        self.store.set("user.nickname", "\U0001F600" * 6)   # 12 units: 5 whole characters, never half of a pair
        self.assertEqual(self.hs.live_cfg()["nickname"], "\U0001F600" * 5)
        self.store.set("user.nickname", "   ")              # nothing left after trimming: not an answer
        self.assertNotIn("nickname", self.hs.live_cfg())

    def test_the_answer_matches_what_the_pre_start_rewrite_writes(self):
        self.store.set_many({"user.nickname": "Bo", "user.birthday": "7-4", "user.language": "de"}, ts=100)
        got = self.hs.live_cfg()
        import guestcfg as g
        r = g.cfg_read(self.hs._push_3ds(cfg3ds("Zed", (1, 1), 1)))
        self.assertEqual((got["nickname"], got["birthday"], got["lang_id"]), (r["nickname"], "%d-%d" % tuple(map(int, r["birthday"].split("-"))), r["lang_id"]))


class CfgPut(Base):
    def setUp(self):
        super().setUp()
        self.hs = self.make()

    def test_a_change_in_system_settings_reaches_the_store_with_the_3ds_language_id(self):
        r = self.hs.cfg_put({"nickname": "Cy", "birthday": "12-31", "lang_id": 3})
        self.assertEqual(sorted(r["changed"]), ["user.birthday", "user.language", "user.nickname"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.birthday"), self.store.get("user.language")), ("Cy", "12-31", "de"))
        self.assertGreater(self.store.stamp("user.language"), 0)              # a user's set: now stamped, so it is "set" for every other home

    def test_the_same_value_changes_nothing_and_a_bad_value_is_dropped_alone(self):
        self.hs.cfg_put({"nickname": "Cy"})
        r = self.hs.cfg_put({"nickname": "Cy", "birthday": "13-40", "lang_id": 9})   # same name; month 13; a language id the store has no name for
        self.assertEqual(r["changed"], [])
        self.assertEqual(self.store.get("user.birthday"), "1-1")
        self.assertEqual(self.store.get("user.language"), "en")
        r = self.hs.cfg_put({"nickname": "", "birthday": "2-29", "lang_id": 5})
        self.assertEqual(sorted(r["changed"]), ["user.birthday", "user.language"])

    def test_junk_shapes_raise_before_the_store_is_touched(self):
        for bad in (None, [], "x", 3):
            with self.assertRaises(ValueError): self.hs.cfg_put(bad)
        self.assertEqual(self.hs.cfg_put({"lang_id": True, "nickname": 5, "birthday": [3, 14]})["changed"], [])
        self.assertEqual(self.store.user_set(), [])

    def test_the_verbs_never_touch_the_config_file(self):
        p = self.cfg_path(); os.makedirs(os.path.dirname(p)); before = cfg3ds("Old")
        open(p, "wb").write(before); mt = os.stat(p).st_mtime_ns
        self.hs.cfg_put({"nickname": "New", "lang_id": 2}); self.hs.live_cfg()
        self.assertEqual((open(p, "rb").read(), os.stat(p).st_mtime_ns), (before, mt))

    def test_put_then_get_round_trips(self):
        self.hs.cfg_put({"nickname": "Dee", "birthday": "9-9", "lang_id": 4})
        self.assertEqual(self.hs.live_cfg(), {"nickname": "Dee", "birthday": "9-9", "lang_id": 4})

    def test_a_home_that_changed_it_later_wins_over_the_put(self):
        self.store.set("user.nickname", "Late", )
        self.hs.cfg_put({"nickname": "Early"}, mtime=1)      # an older change never overwrites a newer one
        self.assertEqual(self.store.get("user.nickname"), "Late")


class Commands(unittest.TestCase):
    def setUp(self):
        import firstboot as fb
        from sysbridge import Bridge
        from store import Store
        self.tmp = tempfile.mkdtemp(prefix="hs-cfg-")
        self.store = Store(self.tmp + "/s.json")
        self.f = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.tmp + "/system"], nand=self.tmp + "/nand", storage=self.tmp, need_mount=False)
        self.b = Bridge(FakeWifi(), store=self.store, firstboot=self.f)

    def test_homes_cfg_command_answers_what_the_user_set(self):
        self.assertEqual(self.b.handle({"cmd": "homes.cfg"}), {})
        self.b.handle({"cmd": "homes.cfg_put", "nickname": "Eve", "lang_id": 1})
        self.assertEqual(self.b.handle({"cmd": "homes.cfg"}), {"nickname": "Eve", "lang_id": 1})

    def test_homes_cfg_put_command_reports_the_changed_keys(self):
        r = self.b.handle({"cmd": "homes.cfg_put", "birthday": "5-6"})
        self.assertEqual(r["changed"], ["user.birthday"])

    def test_without_homesync_the_read_is_empty_and_the_put_is_unavailable(self):
        from sysbridge import Bridge
        b = Bridge(FakeWifi(), store=self.store)
        if b.homesync is None:
            self.assertEqual(b.handle({"cmd": "homes.cfg"}), {})
            with self.assertRaises(WifiError): b.handle({"cmd": "homes.cfg_put", "nickname": "X"})

    def test_a_guest_may_not_put_but_the_read_is_not_refused(self):
        self.assertTrue(guestpolicy.refused({"cmd": "homes.cfg_put"})); self.assertTrue(guestpolicy.refused({"cmd": "homes.cfg_put"}, gated=True))
        self.assertFalse(guestpolicy.refused({"cmd": "homes.cfg"}))

    def test_the_api_doc_lists_both_verbs(self):
        d = open(os.path.join(HERE, "..", "..", "docs", "sysbridge-api.md")).read()
        self.assertIn("`homes.cfg`", d); self.assertIn("`homes.cfg_put`", d)


if __name__ == "__main__":
    unittest.main()
