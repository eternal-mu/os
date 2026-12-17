"""Card setup from Connect (docs/firstboot.md, "Card setup file"): `setup.json` may carry `language` (a system-language id the installed
HOME's region can show) and `wifi` (`ssid`, `psk`, optional `hidden`). First boot applies them, then rewrites the file without the password.
Anything missing or bad falls back to the home's own first-run: never a crash. Synthetic values only."""
import json, os, sys, tempfile, unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "modes", "common"))
sys.path.insert(0, HERE)
import firstboot as fb  # noqa: E402
from store import Store  # noqa: E402

PSK = "correct-horse-9"


def wifi(**kw):
    d = {"ssid": "TestNet", "psk": PSK}
    d.update(kw)
    return d


class Parse(unittest.TestCase):
    def test_language_must_be_an_id_the_region_can_show(self):
        self.assertEqual(fb.card_language({"language": 2}, "usa"), 2)
        self.assertIsNone(fb.card_language({"language": 3}, "usa"))      # German is EUR only
        self.assertEqual(fb.card_language({"language": 3}, "eur"), 3)
        self.assertEqual(fb.card_language({"language": 0}, "jpn"), 0)    # zero is a real id, not "missing"

    def test_language_without_an_installed_home_takes_any_known_id(self):
        self.assertEqual(fb.card_language({"language": 3}, None), 3)
        self.assertIsNone(fb.card_language({"language": 99}, None))

    def test_language_bad_values_are_ignored(self):
        for v in (None, "en", "2", 2.0, True, False, [1], {"a": 1}, -1, 12, 10 ** 12):
            self.assertIsNone(fb.card_language({"language": v}, "eur"), repr(v))
        self.assertIsNone(fb.card_language({}, "eur"))

    def test_wifi_wpa_open_and_hidden(self):
        self.assertEqual(fb.card_wifi({"wifi": wifi()}), {"ssid": "TestNet", "security": "wpa2", "psk": PSK, "hidden": False})
        self.assertEqual(fb.card_wifi({"wifi": {"ssid": "Cafe", "psk": ""}})["security"], "open")
        self.assertEqual(fb.card_wifi({"wifi": {"ssid": "Cafe"}})["security"], "open")
        self.assertTrue(fb.card_wifi({"wifi": wifi(hidden=True)})["hidden"])
        self.assertFalse(fb.card_wifi({"wifi": wifi(hidden="yes")})["hidden"])   # only a real true counts

    def test_wifi_bad_values_are_ignored(self):
        for w in (None, "x", [], {}, {"ssid": ""}, {"ssid": 5}, {"ssid": "a" * 33}, {"ssid": "ok", "psk": 12345678},
                  {"ssid": "ok", "psk": "short"}, {"ssid": "ok", "psk": "x" * 65}, {"ssid": "bad\nname", "psk": PSK},
                  {"ssid": "ok", "psk": "line\nbreak-pass"}):
            self.assertIsNone(fb.card_wifi({"wifi": w}), repr(w))
        self.assertIsNone(fb.card_wifi({}))

    def test_a_wifi_already_applied_is_not_applied_again(self):
        self.assertIsNone(fb.card_wifi({"wifi": {"ssid": "TestNet", "applied": True}}))


class Apply(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cardsetup-", dir=os.environ.get("TMPDIR"))
        self.root = self.tmp + "/system"; os.makedirs(self.root)
        self.store = Store(self.tmp + "/settings.json")
        self.puts, self.drops, self.logs = [], [], []
        self.put_error = None

    def setup_file(self, d):
        with open(self.root + "/setup.json", "w") as f:
            f.write(d if isinstance(d, str) else json.dumps(d))

    def on_disk(self):
        return open(self.root + "/setup.json").read()

    def make(self, nand=None):
        f = fb.FirstBoot(self.tmp + "/fb.json", self.store, roots=[self.root], nand=nand or self.tmp + "/nand", storage=self.tmp + "/st", need_mount=False)
        def put(*a):
            if self.put_error:
                raise self.put_error
            self.puts.append(a)
        f.wifi_put, f.wifi_drop, f.log = put, lambda: self.drops.append(1), self.logs.append
        return f

    def home(self, tid):
        d = "%s/nand/0/title/00040030/%s/content" % (self.tmp, tid)
        os.makedirs(d); open(d + "/0000008a.app", "w").close()

    # ---- language ----
    def test_language_reaches_the_settings_and_the_3ds_home(self):
        self.setup_file({"language": 3})
        f = self.make(); r = f.apply_card_setup()
        self.assertTrue(r["language"])
        self.assertEqual(self.store.get("user.language"), "de")              # the DS and DSi homes follow this key
        self.assertEqual(f.take_language(), 3)                              # Azahar writes it into the 3DS config, once
        self.assertIsNone(f.take_language())

    def test_a_language_the_ds_cannot_show_still_goes_to_the_3ds_home(self):
        self.setup_file({"language": 8}); f = self.make()                   # Dutch: 3DS only
        before = self.store.get("user.language")
        self.assertTrue(f.apply_card_setup()["language"])
        self.assertEqual(self.store.get("user.language"), before)
        self.assertEqual(f.take_language(), 8)

    def test_language_outside_the_installed_region_is_ignored(self):
        self.home("00008f02"); self.setup_file({"language": 3}); f = self.make(nand=self.tmp + "/nand")
        before = self.store.get("user.language")
        self.assertFalse(f.apply_card_setup()["language"])
        self.assertEqual(self.store.get("user.language"), before)
        self.assertIsNone(f.take_language())

    def test_language_is_applied_once(self):
        self.setup_file({"language": 3}); f = self.make(); f.apply_card_setup(); f.take_language()
        self.store.set("user.language", "fr")                               # the user changes it in Settings
        self.setup_file({"language": 3})
        self.assertTrue(f.apply_card_setup()["language"])                   # still reported as applied ...
        self.assertEqual(self.store.get("user.language"), "fr")             # ... but never written again
        self.assertIsNone(f.take_language())

    # ---- Wi-Fi ----
    def test_wifi_creates_the_slot_then_the_file_loses_the_password(self):
        self.setup_file({"start_home": "ds", "time_zone": "Europe/Paris", "wifi": wifi(hidden=True)})
        f = self.make(); r = f.apply_card_setup()
        self.assertTrue(r["wifi"])
        self.assertEqual(self.puts, [("TestNet", "wpa2", PSK, True)])
        raw = self.on_disk()
        self.assertNotIn(PSK, raw)                                          # the file on the drive no longer holds it
        d = json.loads(raw)
        self.assertEqual((d["start_home"], d["time_zone"]), ("ds", "Europe/Paris"))   # everything else stays
        self.assertNotIn("psk", d["wifi"]); self.assertEqual(d["wifi"]["ssid"], "TestNet")
        self.assertEqual(fb.read_setup([self.root])["wifi"]["applied"], True)
        self.assertEqual(os.listdir(self.root), ["setup.json"])             # no temp file left behind

    def test_wifi_is_never_applied_twice(self):
        self.setup_file({"wifi": wifi()}); f = self.make(); f.apply_card_setup()
        self.setup_file({"wifi": wifi()})                                   # the user puts the same file back
        f2 = self.make(); self.assertTrue(f2.apply_card_setup()["wifi"])
        self.assertEqual(len(self.puts), 1)

    def test_a_failed_write_leaves_no_half_state(self):
        self.setup_file({"wifi": wifi()}); f = self.make()
        before = self.on_disk()
        real = os.replace
        def boom(a, b):
            if str(b).endswith("setup.json"): raise OSError(30, "read-only")
            return real(a, b)
        os.replace = boom
        try:
            r = f.apply_card_setup()
        finally:
            os.replace = real
        self.assertFalse(r["wifi"])                                         # the device asks on screen
        self.assertEqual(self.drops, [1])                                   # the connection made for it is taken back
        self.assertEqual(self.on_disk(), before)                            # the file is whole, as it was
        self.assertEqual(os.listdir(self.root), ["setup.json"])
        self.assertFalse(f.card_status()["wifi"])
        self.assertNotIn(PSK, "".join(self.logs))

    def test_a_failed_connection_keeps_the_file_and_retries(self):
        self.setup_file({"wifi": wifi()}); f = self.make()
        self.put_error = RuntimeError("no Wi-Fi device yet")
        r = f.apply_card_setup()
        self.assertFalse(r["wifi"])
        self.assertIn(PSK, self.on_disk())                                  # nothing was applied, nothing is scrubbed
        self.assertTrue(f.card_wifi_pending())
        self.assertNotIn(PSK, "".join(self.logs))
        self.put_error = None
        self.assertTrue(f.apply_card_setup()["wifi"])                       # NetworkManager came up
        self.assertNotIn(PSK, self.on_disk()); self.assertFalse(f.card_wifi_pending())

    def test_retries_stop_after_a_while(self):
        self.setup_file({"wifi": wifi()}); f = self.make(); self.put_error = RuntimeError("x")
        for _ in range(fb.CARD_WIFI_TRIES + 3):
            f.apply_card_setup()
        self.assertFalse(f.card_wifi_pending())

    def test_open_network_is_applied_and_marked(self):
        self.setup_file({"wifi": {"ssid": "Cafe", "psk": ""}}); f = self.make()
        self.assertTrue(f.apply_card_setup()["wifi"])
        self.assertEqual(self.puts, [("Cafe", "open", "", False)])
        self.assertEqual(fb.card_wifi(fb.read_setup([self.root])), None)

    # ---- fail safe ----
    def test_old_cards_and_bad_files_change_nothing(self):
        for body in (None, {"start_home": "ds"}, "{nope", "[1]", {"language": "en", "wifi": "x"}, {"language": 99, "wifi": {"ssid": ""}}):
            for p in os.listdir(self.root): os.remove(os.path.join(self.root, p))
            if body is not None: self.setup_file(body)
            before = self.on_disk() if body is not None else None
            f = self.make(); r = f.apply_card_setup()
            self.assertEqual((r["language"], r["wifi"]), (False, False), body)
            self.assertEqual(self.on_disk() if body is not None else None, before)
        self.assertEqual(self.puts, [])

    def test_a_symlinked_setup_file_is_never_rewritten(self):
        outside = self.tmp + "/outside.json"; open(outside, "w").write(json.dumps({"wifi": wifi()}))
        os.symlink(outside, self.root + "/setup.json")
        self.assertFalse(self.make().apply_card_setup()["wifi"])
        self.assertIn(PSK, open(outside).read()); self.assertEqual(self.puts, [])

    def test_a_hook_that_raises_never_escapes(self):
        self.setup_file({"language": 3, "wifi": wifi()}); f = self.make()
        f.wifi_put = lambda *a: (_ for _ in ()).throw(ValueError("boom " + PSK))
        f.apply_card_setup()
        self.assertNotIn(PSK, "".join(self.logs))

    def test_card_status_says_when_both_are_applied(self):
        self.setup_file({"language": 3, "wifi": wifi()}); f = self.make()
        self.assertEqual(f.card_status(), {"language": False, "wifi": False})
        f.apply_card_setup()
        self.assertEqual(f.card_status(), {"language": True, "wifi": True})

    def test_the_first_boot_applies_it(self):
        from test_firstboot import put_3ds
        put_3ds(self.root); self.setup_file({"start_home": "3ds", "language": 3, "wifi": wifi()}); f = self.make()
        f.seed_start_home()
        self.assertEqual(f.card_status(), {"language": True, "wifi": True})
        self.assertEqual(self.store.get("session.mode"), "3ds")
        self.assertNotIn(PSK, self.on_disk())

    def test_the_poll_retries_the_card_wifi_until_it_is_in(self):
        self.setup_file({"wifi": wifi()}); f = self.make(); self.put_error = RuntimeError("NM not up")
        f._save(dict(f._load(), onboard={"home": "twilight", "state": "none"}))
        self.assertFalse(f.onboard_poll())                                  # nothing to onboard, but the Wi-Fi is still to do
        self.put_error = None
        self.assertTrue(f.onboard_poll())
        self.assertEqual(len(self.puts), 1); self.assertNotIn(PSK, self.on_disk())

    def test_the_poll_ends_when_there_is_no_card_wifi(self):
        self.setup_file({"start_home": "ds"}); f = self.make()
        f._save(dict(f._load(), onboard={"home": "twilight", "state": "none"})); self.assertTrue(f.onboard_poll())


class Wiring(unittest.TestCase):
    """Sysbridge gives the first boot the Wi-Fi slot 1 hooks; the slot is a NetworkManager profile `eternalos-slot1` (docs/sysbridge-api.md)."""
    def test_bridge_wires_slot_one(self):
        from sysbridge import Bridge
        from backends import FakeWifi
        tmp = tempfile.mkdtemp(prefix="cardsetup-sb-", dir=os.environ.get("TMPDIR"))
        f = fb.FirstBoot(tmp + "/fb.json", Store(tmp + "/s.json"), roots=[tmp + "/system"], nand=tmp + "/nand", storage=tmp, need_mount=False)
        w = FakeWifi({}); b = Bridge(w, store=f.store, firstboot=f)
        self.assertIsNotNone(f.wifi_put); self.assertIsNotNone(f.wifi_drop)
        f.wifi_put("TestNet", "wpa2", PSK, True)
        self.assertEqual(w.profiles[1], {"ssid": "TestNet", "security": "wpa2", "passphrase": PSK, "hidden": True})
        f.wifi_drop(); self.assertNotIn(1, w.profiles)

    def test_a_hidden_network_is_marked_hidden_in_networkmanager(self):
        from test_sysbridge import FakeNmcli
        from backends import NMWifi
        c = FakeNmcli(); NMWifi(c).slot_set(1, "TestNet", "wpa2", PSK, hidden=True)
        add = next(x for x in c.cmds if x[:3] == ["nmcli", "connection", "add"])
        self.assertEqual(add[add.index("802-11-wireless.hidden") + 1], "yes")
        c = FakeNmcli(); NMWifi(c).slot_set(1, "TestNet", "wpa2", PSK)
        self.assertNotIn("802-11-wireless.hidden", next(x for x in c.cmds if x[:3] == ["nmcli", "connection", "add"]))


if __name__ == "__main__":
    unittest.main()
