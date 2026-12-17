"""The Other home shares name, birthday and language with the other homes (docs/home-settings.md, "Other Menu"): HomeSync reads the account file and Other's
settings.xml, applies only what the home changed (newest stamp wins), and writes the store's user-set values back before the home starts. Time zone, clock
and networks are not in these files. Synthetic bytes only; the destructive writer's tests (second class) come before its code."""
import os, stat, sys, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
from test_homeshare import Shared  # noqa: E402
from test_othercfg import account, settings  # noqa: E402
import homesync as hs  # noqa: E402
import othercfg  # noqa: E402


class OtherBase(Shared):
    def acct_path(self, pid="80000001"): return self.tmp + "/storage/system/other/mlc01/usr/save/system/act/%s/account.dat" % pid
    def set_path(self): return self.tmp + "/storage/states/other/config/Other/settings.xml"
    def acct(self, mtime, *a, **k): self.put(self.acct_path(), account(*a, **k), mtime)
    def sett(self, mtime, *a, **k): self.put(self.set_path(), settings(*a, **k), mtime)
    def read_acct(self): return othercfg.account_read(open(self.acct_path(), "rb").read())
    def read_lang(self): return othercfg.lang_read(open(self.set_path(), "rb").read())

    def both(self, mtime=100, name="Ada", birthday=(3, 14), lang=1):
        self.acct(mtime, name, *birthday); self.sett(mtime, lang)


class ReadBack(OtherBase):
    def test_other_is_a_home(self):
        self.assertIn("other", hs.HOMES)

    def test_the_first_look_is_a_baseline_and_applies_nothing(self):
        self.both(); r = self.make().sync("other")
        self.assertTrue(r["baseline"]); self.assertEqual(r["changed"], [])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.language")), ("EternalOS", "en"))

    def test_a_name_birthday_and_language_changed_in_the_home_reach_the_host(self):
        self.both(); h = self.make(); h.sync("other")
        self.acct(200, "Bea", 7, 4); self.sett(200, 3)
        r = h.sync("other")
        self.assertEqual(sorted(r["changed"]), ["user.birthday", "user.language", "user.nickname"])
        self.assertEqual((self.store.get("user.nickname"), self.store.get("user.birthday"), self.store.get("user.language")), ("Bea", "7-4", "de"))
        self.assertEqual(self.store.stamp("user.nickname"), 200)

    def test_only_the_changed_field_moves(self):
        self.both(); h = self.make(); h.sync("other")
        self.store.set_many({"user.language": "fr"}, ts=150)
        self.acct(300, "Bea", 3, 14)
        self.assertEqual(h.sync("other")["changed"], ["user.nickname"]); self.assertEqual(self.store.get("user.language"), "fr")

    def test_the_host_wins_when_it_changed_later_and_the_home_when_it_did(self):
        self.both(); h = self.make(); h.sync("other")
        self.store.set_many({"user.nickname": "Host"}, ts=500); self.acct(300, "Guest", 3, 14)
        h.sync("other"); self.assertEqual(self.store.get("user.nickname"), "Host")
        self.acct(600, "Late", 3, 14); h.sync("other"); self.assertEqual(self.store.get("user.nickname"), "Late")

    def test_a_birthday_never_set_and_a_language_not_shared_are_not_values(self):
        self.acct(100, "Ada"); self.sett(100, 1); h = self.make(); h.sync("other")
        self.sett(200, 7); self.acct(200, "Ada", 0, 0)                   # Korean has no store code; no birthday
        self.assertEqual(h.sync("other")["changed"], []); self.assertEqual(self.store.get("user.birthday"), "1-1")

    def test_no_zone_clock_or_network_is_read_from_the_other_files(self):
        self.both(); h = self.make(); h.sync("other"); self.acct(200, "Bea", 3, 14)
        r = h.sync("other")
        self.assertEqual((r["clock"], r["ntp_off"], r["wifi"]), (False, False, None)); self.assertEqual(self.clock.sets, []); self.assertEqual(self.joined, [])

    def test_the_selected_account_is_the_one_read(self):
        self.put(self.set_path(), settings(1, "2147483650"), 100)
        self.put(self.acct_path("80000001"), account("One", 1, 1), 100); self.put(self.acct_path("80000002"), account("Two", 2, 2, pid="80000002"), 100)
        h = self.make(); h.sync("other")
        self.put(self.acct_path("80000002"), account("Zed", 2, 2, pid="80000002"), 200)
        self.assertEqual(h.sync("other")["changed"], ["user.nickname"]); self.assertEqual(self.store.get("user.nickname"), "Zed")

    def test_only_the_account_file_or_only_the_settings_file_is_enough(self):
        self.acct(100, "Ada", 3, 14); h = self.make(); h.sync("other"); self.acct(200, "Bea", 3, 14)
        self.assertEqual(h.sync("other")["changed"], ["user.nickname"])

    def test_no_files_no_other_home_reads_nothing(self):
        r = self.make().sync("other")
        self.assertEqual((r["changed"], r["baseline"], r["wrote"]), ([], False, []))
        self.assertEqual(self.make().sync("other", phase="start")["wrote"], [])

    def test_malformed_files_change_nothing_and_log_no_value(self):
        self.both(); h = self.make(); h.sync("other"); self.logs.clear()
        for name, bad in (("a", b""), ("b", b"junk"), ("c", account("Ada").replace(b"MiiName=", b"MiiNam=")), ("d", account("Zed")[:-30])):
            self.put(self.acct_path(), bad, 400)
            self.assertEqual(h.sync("other")["changed"], [], name); self.assertEqual(self.store.get("user.nickname"), "EternalOS")
        self.put(self.acct_path(), account("Ada", 3, 14), 500); self.put(self.set_path(), b"<content", 500)
        self.assertEqual(h.sync("other")["changed"], []); self.assertTrue(self.logs); self.assertTrue(all("Ada" not in l and "Zed" not in l for l in self.logs))

    def test_poll_follows_a_changed_file(self):
        self.both(); h = self.make()
        self.assertTrue(h.poll("other")); self.assertFalse(h.poll("other"))
        self.acct(300, "Bea", 3, 14); self.assertTrue(h.poll("other")); self.assertEqual(self.store.get("user.nickname"), "Bea")


class WriteBack(OtherBase):
    """The writer is destructive: only what the user set, only before the home starts, atomic, nothing for a malformed or foreign file."""
    def test_the_stores_user_set_values_reach_the_account_and_settings_at_start(self):
        self.both(); h = self.make(); h.sync("other")
        self.store.set_many({"user.nickname": "Bea", "user.birthday": "7-4", "user.language": "de"}, ts=500)
        r = h.sync("other", phase="start")
        a = self.read_acct(); self.assertEqual((a["nickname"], a["birthday"], self.read_lang()), ("Bea", "7-4", "de"))
        self.assertEqual(sorted(r["wrote"]), ["other.account", "other.settings"])

    def test_an_eternalos_default_never_reaches_the_home(self):
        self.both(name="Ada", birthday=(3, 14), lang=2); h = self.make(); h.sync("other")
        self.assertEqual(h.sync("other", phase="start")["wrote"], [])
        a = self.read_acct(); self.assertEqual((a["nickname"], a["birthday"], self.read_lang()), ("Ada", "3-14", "fr"))

    def test_only_the_values_the_user_set_are_written(self):
        self.both(); h = self.make(); h.sync("other"); self.store.set_many({"user.language": "es"}, ts=500)
        self.assertEqual(h.sync("other", phase="start")["wrote"], ["other.settings"]); self.assertEqual(self.read_acct()["nickname"], "Ada")

    def test_what_was_written_is_not_read_back_as_a_change(self):
        self.both(); h = self.make(); h.sync("other"); self.store.set_many({"user.nickname": "Bea"}, ts=500)
        h.sync("other", phase="start")
        r = h.sync("other"); self.assertEqual(r["changed"], []); self.assertEqual(self.store.stamp("user.nickname"), 500)
        self.assertEqual(h.sync("other", phase="start")["wrote"], [])

    def test_the_homes_own_newer_change_wins_and_is_kept(self):
        self.both(); h = self.make(); h.sync("other")
        self.store.set_many({"user.nickname": "Host"}, ts=200); self.acct(300, "Guest", 3, 14)
        h.sync("other", phase="start"); self.assertEqual((self.store.get("user.nickname"), self.read_acct()["nickname"]), ("Guest", "Guest"))

    def test_the_mii_and_every_other_account_byte_stay(self):
        self.both(); h = self.make(); h.sync("other"); before = open(self.acct_path(), "rb").read()
        self.store.set_many({"user.nickname": "Bea"}, ts=500); h.sync("other", phase="start"); after = open(self.acct_path(), "rb").read()
        key = lambda b: dict(l.split(b"=", 1) for l in b.split(b"\n")[1:] if b"=" in l)
        self.assertEqual({k for k, v in key(before).items() if key(after)[k] != v}, {b"MiiName"})
        settings_text = open(self.set_path(), "rb").read(); self.assertIn(b"<mlc_path>/x/mlc01</mlc_path>", settings_text)

    def test_stop_and_poll_never_write(self):
        self.both(); h = self.make(); h.sync("other"); self.store.set_many({"user.nickname": "Bea", "user.language": "de"}, ts=500)
        for ph in ("stop", "poll"): h.sync("other", phase=ph)
        self.assertEqual((self.read_acct()["nickname"], self.read_lang()), ("Ada", "en"))

    def test_nothing_is_written_while_the_home_runs(self):
        self.both(); h = self.make(); h.sync("other"); self.store.set_many({"user.nickname": "Bea"}, ts=500); self.running = "other"
        self.assertEqual(h.sync("other", phase="start")["wrote"], []); self.assertEqual(self.read_acct()["nickname"], "Ada")

    def test_unchanged_files_are_not_rewritten_and_no_temp_file_stays(self):
        self.both(); self.store.set_many({"user.nickname": "Ada"}, ts=1); h = self.make(); h.sync("other")
        self.assertEqual(h.sync("other", phase="start")["wrote"], []); self.assertEqual(os.stat(self.acct_path()).st_mtime, 100)
        self.assertEqual(os.listdir(os.path.dirname(self.acct_path())), ["account.dat"]); self.assertEqual(os.listdir(os.path.dirname(self.set_path())), ["settings.xml"])

    def test_the_files_keep_their_mode(self):
        self.both(); os.chmod(self.acct_path(), 0o640); h = self.make(); h.sync("other")
        self.store.set_many({"user.nickname": "Bea"}, ts=500); h.sync("other", phase="start")
        self.assertEqual(stat.S_IMODE(os.stat(self.acct_path()).st_mode), 0o640)

    def test_empty_missing_and_malformed_files_are_left_alone(self):
        h = self.make(); self.store.set_many({"user.nickname": "Bea", "user.language": "de"}, ts=500)
        self.assertEqual(h.sync("other", phase="start")["wrote"], [])
        for bad in (b"", b"\0" * 50, b"AccountInstance_20120705\nMiiName=zz\n", b"<content"):
            self.put(self.acct_path(), bad, 100); self.put(self.set_path(), bad, 100); self.logs.clear()
            self.assertEqual(h.sync("other", phase="start")["wrote"], [])
            self.assertEqual(open(self.acct_path(), "rb").read(), bad); self.assertEqual(open(self.set_path(), "rb").read(), bad)
        self.assertTrue(all("Bea" not in l for l in self.logs))

    def test_one_malformed_file_does_not_stop_the_other(self):
        self.both(); h = self.make(); h.sync("other"); self.store.set_many({"user.nickname": "Bea", "user.language": "de"}, ts=500)
        self.put(self.set_path(), b"<content", 100)
        self.assertEqual(h.sync("other", phase="start")["wrote"], ["other.account"])
        self.assertEqual((self.read_acct()["nickname"], open(self.set_path(), "rb").read()), ("Bea", b"<content"))

    def test_a_symlinked_file_is_refused(self):
        self.both(); h = self.make(); h.sync("other"); self.store.set_many({"user.nickname": "Bea", "user.language": "de"}, ts=500)
        real = self.tmp + "/real-account"; os.rename(self.acct_path(), real); os.symlink(real, self.acct_path())
        r = h.sync("other", phase="start")
        self.assertEqual(othercfg.account_read(open(real, "rb").read())["nickname"], "Ada"); self.assertEqual(r["wrote"], ["other.settings"])

    def test_a_value_the_account_cannot_hold_is_skipped_alone(self):
        self.both(); h = self.make(); h.sync("other")
        self.store.set_many({"user.nickname": "Ten_Chars!", "user.language": "de"}, ts=500); h.sync("other", phase="start")
        self.assertEqual((self.read_acct()["nickname"], self.read_lang()), ("Ten_Chars!", "de"))

    def test_a_language_with_no_console_language_element_is_added(self):
        self.acct(100, "Ada"); self.put(self.set_path(), b"<?xml version=\"1.0\"?>\n<content>\n    <fullscreen>true</fullscreen>\n</content>\n", 100)
        h = self.make(); h.sync("other"); self.store.set_many({"user.language": "it"}, ts=500)
        self.assertEqual(h.sync("other", phase="start")["wrote"], ["other.settings"]); self.assertEqual(self.read_lang(), "it")

    def test_a_home_with_no_files_gets_nothing_created(self):
        h = self.make(); self.store.set_many({"user.nickname": "Bea"}, ts=500); h.sync("other", phase="start")
        self.assertFalse(os.path.exists(self.tmp + "/storage/system/other")); self.assertFalse(os.path.exists(self.tmp + "/storage/states"))


class Apply(OtherBase):
    def test_apply_takes_a_other_home_like_any_other(self):
        r = self.make().apply("other", {"nickname": "Bea", "language": "de"}, mtime=500)
        self.assertEqual(sorted(r["changed"]), ["user.language", "user.nickname"])


if __name__ == "__main__":
    unittest.main()
