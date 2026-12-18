"""The PSP home on PPSSPP (modes/common/psphome.py, docs/spikes/psp-home.md): provisioning of the private NAND from the user's own updater (it
overwrites a directory, so: refuse first, never delete what is not ours, a failure leaves the old tree whole), the command line, the config, the
home's entry in modes.json and how the mode manager starts and stops it.   python3 -m unittest modes.tests.test_psphome"""
import hashlib, json, os, sys, tempfile, time, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import homes, modelib as ml, psphome  # noqa: E402

MODES = ml.load_modes()
MIB = 1024 * 1024


def tree(root):
    out = {}
    for r, ds, fs in os.walk(root):
        for n in ds + fs:
            p = os.path.join(r, n)
            out[os.path.relpath(p, root)] = None if os.path.isdir(p) else open(p, "rb").read()
    return out


def fake_install(updater, stage):
    """What PPSSPP's installer leaves in the NAND root: flash0 with the shell module, flash1 with the registry."""
    os.makedirs(os.path.join(stage, "flash0", "vsh", "module")); os.makedirs(os.path.join(stage, "flash1", "registry"))
    open(os.path.join(stage, "flash0", "vsh", "module", "vshmain.prx"), "wb").write(b"new-shell")
    open(os.path.join(stage, "flash1", "registry", "system.dreg"), "wb").write(b"new-reg")


class Scratch(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.addCleanup(self.t.cleanup)
        self.root = os.path.realpath(self.t.name)
        self.nand = os.path.join(self.root, "data", "eternalos", "psp", "nand")
        self.updater = os.path.join(self.root, "card", "EBOOT.PBP")
        os.makedirs(os.path.dirname(self.updater))
        self.put_updater()

    def put_updater(self, size=2 * MIB, magic=b"\0PBP"):
        with open(self.updater, "wb") as f:
            f.write(magic); f.truncate(size)

    def old_nand(self):
        """A good earlier install, for 'the old one survives' checks."""
        fake_install(None, self.nand)
        open(os.path.join(self.nand, "flash0", "old-only.bin"), "wb").write(b"old")
        psphome.write_marker(self.nand, self.updater)
        return tree(self.nand)


class UpdaterChecks(Scratch):
    def test_a_good_updater_passes(self):
        self.assertEqual(psphome.check_updater(self.updater), 2 * MIB)

    def test_refused_without_touching_anything(self):
        old = self.old_nand()
        link = os.path.join(self.root, "card", "link.PBP"); os.symlink(self.updater, link)
        os.makedirs(os.path.join(self.root, "card", "adir"))
        empty = os.path.join(self.root, "card", "empty.PBP"); open(empty, "wb").close()
        wrong = os.path.join(self.root, "card", "wrong.PBP"); open(wrong, "wb").write(b"MZ" + b"\0" * (2 * MIB))
        tiny = os.path.join(self.root, "card", "tiny.PBP"); open(tiny, "wb").write(b"\0PBP" + b"\0" * 100)
        huge = os.path.join(self.root, "card", "huge.PBP")
        with open(huge, "wb") as f: f.write(b"\0PBP"); f.truncate(psphome.MAX_UPDATER + 1)
        for bad in (os.path.join(self.root, "nope.PBP"), link, os.path.join(self.root, "card", "adir"), empty, wrong, tiny, huge):
            calls = []
            with self.assertRaises(psphome.ProvisionError, msg=bad):
                psphome.provision(bad, self.nand, lambda u, s: calls.append(1))
            self.assertEqual(calls, [], bad)
            self.assertEqual(tree(self.nand), old, bad)


class Provision(Scratch):
    def test_fresh_install_makes_the_tree_and_the_marker(self):
        psphome.provision(self.updater, self.nand, fake_install)
        self.assertTrue(psphome.installed(self.nand))
        self.assertTrue(os.path.isfile(os.path.join(self.nand, psphome.MARKER)))
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.nand))), ["nand"])   # no stage or old tree left beside it

    def test_reinstall_replaces_and_does_not_merge(self):
        self.old_nand()
        psphome.provision(self.updater, self.nand, fake_install)
        self.assertFalse(os.path.exists(os.path.join(self.nand, "flash0", "old-only.bin")))
        self.assertEqual(open(os.path.join(self.nand, "flash0", "vsh", "module", "vshmain.prx"), "rb").read(), b"new-shell")

    def test_installer_failure_keeps_the_old_tree_and_leaves_no_stage(self):
        old = self.old_nand()
        def boom(u, s): fake_install(u, s); raise psphome.ProvisionError("disk full")
        with self.assertRaises(psphome.ProvisionError): psphome.provision(self.updater, self.nand, boom)
        self.assertEqual(tree(self.nand), old)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.nand))), ["nand"])

    def test_an_installer_that_leaves_an_incomplete_tree_is_a_failure(self):
        old = self.old_nand()
        for bad in (lambda u, s: None,                                                          # nothing at all
                    lambda u, s: os.makedirs(os.path.join(s, "flash0")),                        # no shell, no flash1
                    lambda u, s: (fake_install(u, s), open(os.path.join(s, "flash0", "vsh", "module", "vshmain.prx"), "wb").close())):   # empty shell
            with self.assertRaises(psphome.ProvisionError): psphome.provision(self.updater, self.nand, bad)
            self.assertEqual(tree(self.nand), old)

    def test_never_deletes_a_directory_that_is_not_ours(self):
        os.makedirs(self.nand); open(os.path.join(self.nand, "mine.txt"), "w").write("keep")
        before = tree(self.nand)
        calls = []
        with self.assertRaises(psphome.ProvisionError): psphome.provision(self.updater, self.nand, lambda u, s: calls.append(1))
        self.assertEqual(calls, []); self.assertEqual(tree(self.nand), before)

    def test_an_empty_existing_directory_is_fine(self):
        os.makedirs(self.nand)
        psphome.provision(self.updater, self.nand, fake_install)
        self.assertTrue(psphome.installed(self.nand))

    def test_unsafe_targets_are_refused(self):
        os.makedirs(os.path.join(self.root, "real"))
        os.symlink(os.path.join(self.root, "real"), os.path.join(self.root, "lnk"))
        for bad in ("", "relative/nand", "/", "/home", "/home/kiosk", os.path.join(self.root, "lnk"), os.path.join(self.root, "lnk", "nand"),
                    self.updater, os.path.dirname(self.updater)):
            with self.assertRaises(psphome.ProvisionError, msg=bad):
                psphome.provision(self.updater, bad, fake_install)
        self.assertEqual(os.listdir(os.path.join(self.root, "real")), [])
        self.assertTrue(os.path.isfile(self.updater))

    def test_a_crashed_earlier_run_is_cleaned_up(self):
        old = self.old_nand()
        stage = self.nand + psphome.STAGE_SUFFIX
        os.makedirs(stage); open(os.path.join(stage, psphome.STAGE_MARKER), "w").close(); open(os.path.join(stage, "half"), "w").write("x")
        psphome.provision(self.updater, self.nand, fake_install)
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.nand))), ["nand"])
        self.assertNotEqual(tree(self.nand), old)

    def test_a_foreign_stage_directory_is_never_deleted(self):
        stage = self.nand + psphome.STAGE_SUFFIX
        os.makedirs(stage); open(os.path.join(stage, "theirs"), "w").write("x")
        with self.assertRaises(psphome.ProvisionError): psphome.provision(self.updater, self.nand, fake_install)
        self.assertTrue(os.path.isfile(os.path.join(stage, "theirs")))

    def test_the_updater_is_only_read(self):
        h = hashlib.sha256(open(self.updater, "rb").read()).hexdigest(); m = os.stat(self.updater).st_mtime_ns
        psphome.provision(self.updater, self.nand, fake_install)
        self.assertEqual(hashlib.sha256(open(self.updater, "rb").read()).hexdigest(), h)
        self.assertEqual(os.stat(self.updater).st_mtime_ns, m)
        self.assertNotIn("EBOOT.PBP", [n for _, _, fs in os.walk(self.nand) for n in fs])   # no copy of it lives in the NAND

    def test_installed_needs_the_whole_tree_and_our_marker(self):
        self.assertFalse(psphome.installed(self.nand))
        self.old_nand(); self.assertTrue(psphome.installed(self.nand))
        os.remove(os.path.join(self.nand, psphome.MARKER)); self.assertFalse(psphome.installed(self.nand))
        psphome.write_marker(self.nand, self.updater)
        os.remove(os.path.join(self.nand, "flash0", "vsh", "module", "vshmain.prx")); self.assertFalse(psphome.installed(self.nand))

    def test_a_symlinked_shell_does_not_count(self):
        self.old_nand()
        p = os.path.join(self.nand, "flash0", "vsh", "module", "vshmain.prx"); os.remove(p); os.symlink(self.updater, p)
        self.assertFalse(psphome.installed(self.nand))


class Ensure(Scratch):
    def setUp(self):
        super().setUp()
        self.storage = os.path.join(self.root, "storage")
        self.up = os.path.join(self.storage, "eternalos", "system", "psp", "EBOOT.PBP")
        os.makedirs(os.path.dirname(self.up)); os.replace(self.updater, self.up); self.updater = self.up
        self.modes = json.loads(json.dumps(MODES)); self.modes["modes"]["psp"]["nand"] = self.nand

    def test_installs_once_then_leaves_it_alone(self):
        n = []
        def inst(u, s): n.append(1); fake_install(u, s)
        self.assertTrue(psphome.ensure(self.modes, self.storage, inst))
        self.assertFalse(psphome.ensure(self.modes, self.storage, inst))
        self.assertEqual(n, [1])

    def test_a_different_updater_installs_again(self):
        n = []
        def inst(u, s): n.append(1); fake_install(u, s)
        psphome.ensure(self.modes, self.storage, inst)
        self.put_updater(size=3 * MIB); psphome.ensure(self.modes, self.storage, inst)
        self.assertEqual(n, [1, 1])

    def test_no_updater_no_install_and_a_clear_message(self):
        os.remove(self.up)
        with self.assertRaises(psphome.ProvisionError) as e: psphome.ensure(self.modes, self.storage, fake_install)
        self.assertIn("updater", str(e.exception).lower()); self.assertFalse(os.path.exists(self.nand))

    def test_an_installed_nand_runs_without_the_updater(self):
        psphome.ensure(self.modes, self.storage, fake_install); os.remove(self.up)
        self.assertFalse(psphome.ensure(self.modes, self.storage, fake_install))


class Command(Scratch):
    def test_argv_boots_the_shell_from_the_private_nand_and_nothing_else(self):
        a = psphome.argv(MODES, "/n/nand", "/cfg", "/ms")
        self.assertEqual(a[0], MODES["ppsspp"]["binary"])
        for want in ("--vsh", "--nand=/n/nand", "--memstick=/ms", "--config=/cfg/ppsspp.ini"): self.assertIn(want, a)
        self.assertNotIn("--pause-menu-exit", a)

    def test_installer_command_uses_the_headless_binary_and_the_stage(self):
        a = psphome.install_argv(MODES, "/c/EBOOT.PBP", "/n/nand.new")
        self.assertEqual(a[0], MODES["ppsspp"]["headless"])
        self.assertIn("--install-firmware=/c/EBOOT.PBP", a); self.assertIn("--nand=/n/nand.new", a)

    def test_run_installer_reports_a_failed_exit(self):
        class R: returncode = 1; stdout = ""; stderr = "boom"
        with self.assertRaises(psphome.ProvisionError): psphome.run_installer(MODES, "/u", "/s", runner=lambda *a, **k: R())

    def test_run_installer_never_logs_the_path_or_output(self):
        seen = []
        class R: returncode = 1; stdout = "/secret/Game.iso"; stderr = "/secret/Game.iso"
        with self.assertRaises(psphome.ProvisionError) as e: psphome.run_installer(MODES, "/secret/Game.iso", "/s", runner=lambda *a, **k: R(), log=seen.append)
        self.assertNotIn("secret", str(e.exception) + "".join(map(str, seen)))


class Config(unittest.TestCase):
    def test_fragment_is_fullscreen_offline_and_quiet(self):
        f = psphome.config_fragment({}, None)
        self.assertEqual(f["Graphics"]["FullScreen"], "True")
        self.assertEqual(f["General"]["CheckForNewVersion"], "False")
        self.assertEqual(f["General"]["RemoteDebuggerOnStartup"], "False")
        self.assertEqual(f["Network"]["EnableWlan"], "False")

    def test_network_hook_is_where_cross_home_wifi_plugs_in(self):
        self.assertEqual(psphome.network_settings({"net.wifi": "x"}), {"EnableWlan": "False"})      # no link information: offline

    def test_volume_follows_the_system_volume(self):
        self.assertEqual(psphome.config_fragment({"audio.volume": 40}, None)["Sound"]["GameVolume"], "40")
        self.assertEqual(psphome.config_fragment({}, None)["Sound"]["GameVolume"], "100")
        self.assertEqual(psphome.config_fragment({"audio.volume": 400}, None)["Sound"]["GameVolume"], "100")
        self.assertEqual(psphome.config_fragment({"audio.volume": "loud"}, None)["Sound"]["GameVolume"], "100")

    def test_write_config_keeps_the_users_other_choices(self):
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "ppsspp.ini")
            open(p, "w").write("[General]\nFirstRun = False\nRemoteDebuggerOnStartup = True\n[Graphics]\nInternalResolution = 2\n")
            psphome.write_config(p, {}, None)
            out = open(p).read()
            self.assertIn("InternalResolution = 2", out); self.assertIn("FirstRun = False", out)
            self.assertIn("RemoteDebuggerOnStartup = False", out); self.assertNotIn("RemoteDebuggerOnStartup = True", out)
            self.assertEqual(os.stat(p).st_mode & 0o077, 0)


def hexs(b): return b.hex()


def net_reply(ssid=b"HomeNet", auth=1, wpa_type=0, wpa=b"hunter2hunter2", wep=b""):
    """What the patched PPSSPP's `net.take` answers for a saved connection (ppsspp/eternalos/net.h): every free-text field hex-encoded."""
    return {"ok": True, "net": {"n": 1, "ssid": hexs(ssid), "auth": auth, "wpa_type": wpa_type, "wpa": hexs(wpa), "wep": hexs(wep)}}


class NetworkSettings(unittest.TestCase):
    def test_wlan_follows_the_real_link(self):
        self.assertEqual(psphome.network_settings({}, linked=True), {"EnableWlan": "True"})
        self.assertEqual(psphome.network_settings({}, linked=False), {"EnableWlan": "False"})
        self.assertEqual(psphome.network_settings({}, linked=None), {"EnableWlan": "False"})
        self.assertEqual(psphome.config_fragment({}, None, linked=True)["Network"], {"EnableWlan": "True"})

    def test_a_wpa_connection_is_decoded(self):
        r = psphome.decode_saved(net_reply(auth=2, wpa=b"hunter2hunter2")["net"])
        self.assertEqual(r, {"ssid": "HomeNet", "security": "wpa2", "passphrase": "hunter2hunter2"})

    def test_open_and_wep(self):
        self.assertEqual(psphome.decode_saved(net_reply(auth=0, wpa=b"")["net"]), {"ssid": "HomeNet", "security": "open", "passphrase": ""})
        self.assertEqual(psphome.decode_saved(net_reply(auth=1, wpa=b"", wep=b"abcde")["net"]), {"ssid": "HomeNet", "security": "wep", "passphrase": "abcde"})

    def test_an_unknown_security_or_a_bad_record_is_not_joined(self):
        for bad in (net_reply(auth=3)["net"], net_reply(auth=-1)["net"], net_reply(ssid=b"")["net"], net_reply(ssid=b"x" * 33)["net"],
                    {"ssid": "zz", "auth": 2}, {}, None, [], "x", net_reply(auth=2, wpa=b"")["net"], net_reply(auth=1, wpa=b"", wep=b"")["net"]):
            self.assertIsNone(psphome.decode_saved(bad), bad)

    def test_wpa_hex_key_type(self):
        key = b"a" * 64
        self.assertEqual(psphome.decode_saved(net_reply(auth=2, wpa_type=1, wpa=key)["net"])["passphrase"], "a" * 64)

    def test_a_saved_connection_calls_wifi_join_once(self):
        calls, log = [], []
        asked = []
        def ctl(sock, line, timeout=3): asked.append(line); return net_reply(auth=2) if len(asked) == 1 else {"ok": True, "net": None}
        join = lambda **kw: calls.append(kw) or {"ok": True, "result": {"slot": 1, "linked": True}}
        self.assertEqual(psphome.network_tick("/s", join, log.append, ctl=ctl), "joined")
        self.assertEqual(calls, [{"ssid": "HomeNet", "security": "wpa2", "passphrase": "hunter2hunter2", "connect": True}])
        self.assertEqual(psphome.network_tick("/s", join, log.append, ctl=ctl), None)
        self.assertEqual(len(calls), 1); self.assertEqual(asked, ["net.take", "net.take"])

    def test_nothing_saved_means_nothing_joined(self):
        calls = []
        for r in ({"ok": True, "net": None}, None, {"ok": False, "error": "bad_command"}, {"ok": True}, {"ok": True, "net": 5}):
            self.assertIsNone(psphome.network_tick("/s", lambda **kw: calls.append(kw), lambda m: None, ctl=lambda *a, **k: r))
        self.assertEqual(calls, [])

    def test_a_refused_join_is_reported_in_words_without_the_name_or_key(self):
        log = []
        join = lambda **kw: {"ok": False, "error": "bad_password"}
        self.assertEqual(psphome.network_tick("/s", join, log.append, ctl=lambda *a, **k: net_reply(auth=2)), "refused")
        self.assertEqual(psphome.network_tick("/s", lambda **kw: None, log.append, ctl=lambda *a, **k: net_reply(auth=2)), "refused")      # no daemon
        text = " ".join(log)
        self.assertIn("bad_password", text); self.assertNotIn("HomeNet", text); self.assertNotIn("hunter2", text)

    def test_an_unusable_record_is_dropped_with_a_note_that_names_nothing(self):
        log = []
        self.assertEqual(psphome.network_tick("/s", lambda **kw: self.fail("joined"), log.append, ctl=lambda *a, **k: net_reply(auth=3)), "skipped")
        self.assertNotIn("HomeNet", " ".join(log)); self.assertNotIn("hunter2", " ".join(log))

    def test_the_key_is_never_written_to_disk_by_this_module(self):
        import inspect
        src = inspect.getsource(psphome.network_tick) + inspect.getsource(psphome.decode_saved)
        for bad in ("open(", "json.dump(", "print("): self.assertNotIn(bad, src)

    def test_tick_tells_the_emulator_when_the_link_changes(self):
        sent = []
        ctl = lambda sock, line, timeout=3: sent.append(line) or {"ok": True, "net": None}
        st = {}
        psphome.wlan_tick("/s", True, st, ctl=ctl); psphome.wlan_tick("/s", True, st, ctl=ctl); psphome.wlan_tick("/s", False, st, ctl=ctl); psphome.wlan_tick("/s", None, st, ctl=ctl)
        self.assertEqual(sent, ["wlan on", "wlan off"])        # once per change; an unknown link changes nothing


class UserSettings(unittest.TestCase):
    def ini(self, text):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        p = os.path.join(t.name, "ppsspp.ini"); open(p, "w").write(text); return p

    def test_nickname_and_language_are_read_from_the_ini(self):
        p = self.ini("[SystemParam]\nNickName = Player_D\nGameLanguage = 4\n")
        self.assertEqual(psphome.ini_read(p), {"nickname": "Player_D", "language": "de"})

    def test_automatic_language_and_unmapped_languages_are_left_out(self):
        for v in ("-1", "6", "9", "11", "x", ""): self.assertNotIn("language", psphome.ini_read(self.ini(f"[SystemParam]\nGameLanguage = {v}\n")), v)

    def test_the_default_nickname_and_junk_are_left_out(self):
        for n in ("PPSSPP", "", "ab", "x" * 17, "a b", "a\\b"): self.assertNotIn("nickname", psphome.ini_read(self.ini(f"[SystemParam]\nNickName = {n}\n")), n)

    def test_missing_or_broken_files_read_as_nothing(self):
        self.assertIsNone(psphome.ini_read("/nonexistent/ppsspp.ini"))
        self.assertEqual(psphome.ini_read(self.ini("garbage\x00\xff")), {})

    def test_the_sections_matter(self):
        self.assertEqual(psphome.ini_read(self.ini("[General]\nNickName = Other\n[SystemParam]\nNickName = Real\n")), {"nickname": "Real"})

    def test_time_zone_and_formats_seed_the_ini(self):
        import datetime
        f = psphome.system_param({"user.nickname": "Player_D", "time.zone": "Asia/Tokyo", "time.format": "12h", "time.dateformat": "dmy"})
        self.assertEqual(f, {"NickName": "Player_D", "TimeZone": "540", "DayLightSavings": "False", "ParamTimeFormat": "1", "ParamDateFormat": "2"})
        self.assertEqual(psphome.zone_params("America/Chicago", datetime.datetime(2026, 7, 1, tzinfo=datetime.timezone.utc)), (-360, True))
        self.assertEqual(psphome.zone_params("America/Chicago", datetime.datetime(2026, 1, 1, tzinfo=datetime.timezone.utc)), (-360, False))
        for bad in ("Mars/Base", "", None, 5): self.assertNotIn("TimeZone", psphome.system_param({"time.zone": bad}))
        self.assertEqual(psphome.system_param({"time.format": "weird", "time.dateformat": 1}), {})

    def test_the_zone_is_read_back_only_when_the_xmb_offset_changed(self):
        cur = {"time.zone": "America/Chicago"}
        same = self.ini("[SystemParam]\nTimeZone = -360\nDayLightSavings = True\n")
        self.assertNotIn("time.zone", psphome.ini_fields(same, cur))                 # what we wrote: nothing to report, Chicago keeps its daylight saving
        moved = self.ini("[SystemParam]\nTimeZone = 540\n")
        self.assertEqual(psphome.ini_fields(moved, cur)["time.zone"], "Etc/GMT-9")
        self.assertEqual(psphome.ini_fields(self.ini("[SystemParam]\nTimeZone = 0\n"), cur)["time.zone"], "UTC")
        for odd in ("330", "900", "-800", "x", ""): self.assertNotIn("time.zone", psphome.ini_fields(self.ini(f"[SystemParam]\nTimeZone = {odd}\n"), cur), odd)
        self.assertNotIn("time.zone", psphome.ini_fields(moved, {}))                  # no zone known: never guess one
        self.assertNotIn("time.zone", psphome.ini_fields(moved, {"time.zone": "Mars/Base"}))

    def test_formats_are_read_back_as_store_values(self):
        f = psphome.ini_fields(self.ini("[SystemParam]\nParamTimeFormat = 1\nParamDateFormat = 1\nNickName = Player_D\nGameLanguage = 0\n"), {})
        self.assertEqual(f, {"time.format": "12h", "time.dateformat": "mdy", "user.nickname": "Player_D", "user.language": "ja"})
        self.assertEqual(psphome.ini_fields(self.ini("[SystemParam]\nParamTimeFormat = 7\nParamDateFormat = -1\n"), {}), {})
        self.assertIsNone(psphome.ini_fields("/nonexistent/ppsspp.ini", {}))

    def test_a_seed_followed_by_a_read_reports_nothing(self):
        cur = {"user.nickname": "Player_D", "user.language": "de", "time.zone": "Europe/Berlin", "time.format": "24h", "time.dateformat": "dmy"}
        sp = psphome.system_param(cur)
        p = self.ini("[SystemParam]\n" + "".join(f"{k} = {v}\n" for k, v in sp.items()))
        self.assertEqual(psphome.ini_fields(p, cur), {k: v for k, v in cur.items() if k != "time.zone"})   # equal to the store's: homesync drops them as unchanged

    def test_host_values_seed_the_ini(self):
        f = psphome.config_fragment({"user.nickname": "Player_D", "user.language": "de"}, None)["SystemParam"]
        self.assertEqual(f, {"NickName": "Player_D", "GameLanguage": "4"})
        self.assertEqual(psphome.config_fragment({"user.nickname": "a b!", "user.language": "xx"}, None).get("SystemParam"), None)
        self.assertEqual(psphome.config_fragment({}, None).get("SystemParam"), None)


class ModeEntry(unittest.TestCase):
    def test_the_window_id_the_compositor_matches_is_the_binary_name(self):
        """SDL3 names a Wayland window after the executable (seen on the Deck under a nested Wayland compositor: xdg_toplevel.set_app_id("PPSSPPSDL")),
        and every `[app_id=...]` sway command, the keeper and the arrange step use modes.json's app_id: it must stay the binary's name."""
        pp = MODES["ppsspp"]
        self.assertEqual(pp["app_id"], os.path.basename(pp["binary"])); self.assertEqual(pp["app_id"], pp["process"])

    def test_the_psp_home_is_defined(self):
        m = MODES["modes"]["psp"]
        self.assertEqual(m["emulator"], "ppsspp"); self.assertEqual(m["label"], "PSP"); self.assertTrue(m.get("optional"))
        self.assertEqual(m["games"], [])
        self.assertEqual(MODES["origins"]["psp"], {"mode": "psp", "label": "Return to the PSP menu"})

    def test_it_is_off_until_the_updater_is_there(self):
        with tempfile.TemporaryDirectory() as t:
            h = {x["id"]: x for x in homes.status(MODES, [t], caps={"psp-home"})}["psp"]
            self.assertFalse(h["enabled"]); self.assertEqual(h["missing"], ["updater"])
            p = os.path.join(t, MODES["modes"]["psp"]["files"]["updater"]); os.makedirs(os.path.dirname(p))
            with open(p, "wb") as f: f.write(b"\0PBP"); f.truncate(2 * MIB)
            self.assertTrue({x["id"]: x for x in homes.status(MODES, [t], caps={"psp-home"})}["psp"]["enabled"])

    def test_it_never_makes_setup_ready_alone(self):
        hs = [{"id": "psp", "enabled": True}]
        self.assertFalse(homes.ready(hs, MODES))


class RealRuntime(Scratch):
    """modes/common/runtime.py Real with PPSSPP: what runs, how it stops, its prepare/config/start and the window."""
    def setUp(self):
        super().setUp()
        import runtime
        self.rt = runtime
        self.saved = (runtime.swaymsg, runtime.pids, runtime.alive, runtime.RUN, psphome.ctl, runtime.outputs); self.saved_screens = runtime.load_screens
        self.sway = []; self.procs = {}
        runtime.swaymsg = lambda *a: self.sway.append(a) or type("R", (), {"returncode": 0, "stderr": "", "stdout": "{}"})()
        runtime.pids = lambda n: list(self.procs.get(n, []))
        runtime.alive = lambda p: any(p in v for v in self.procs.values())
        runtime.RUN = os.path.join(self.root, "run"); os.makedirs(runtime.RUN)
        runtime.outputs = lambda: 2
        self.ctl_lines = []
        psphome.ctl = lambda sock, line, timeout=3: self.ctl_lines.append((sock, line)) or {"ok": True}
        self.addCleanup(self.restore)
        self.modes = json.loads(json.dumps(MODES)); self.modes["modes"]["psp"]["nand"] = self.nand
        self.real = runtime.Real(self.modes, os.path.join(self.root, "storage"))

    def restore(self):
        (self.rt.swaymsg, self.rt.pids, self.rt.alive, self.rt.RUN, psphome.ctl, self.rt.outputs) = self.saved

    def test_it_is_what_runs_when_its_process_runs(self):
        self.assertIsNone(self.real.current_running())
        self.procs["PPSSPPSDL"] = [4242]
        self.assertEqual(self.real.current_running(), "ppsspp")

    def test_stop_asks_the_emulator_to_quit_first_then_the_compositor(self):
        self.procs["PPSSPPSDL"] = [4242]
        def quit_(sock, line, timeout=3):
            self.ctl_lines.append((sock, line)); self.procs["PPSSPPSDL"] = []; return {"ok": True}
        psphome.ctl = quit_
        self.assertTrue(self.real.stop("ppsspp"))
        self.assertEqual(self.ctl_lines[0][1], "quit")
        self.assertTrue(self.ctl_lines[0][0].endswith("/ppsspp.sock"))

    def test_stop_falls_back_to_the_compositor_kill_when_nothing_answers(self):
        self.procs["PPSSPPSDL"] = [4242]
        psphome.ctl = lambda *a, **k: None
        def kill(*a):
            self.sway.append(a)
            if any("kill" in x for x in a): self.procs["PPSSPPSDL"] = []
            return type("R", (), {"returncode": 0, "stderr": "", "stdout": "{}"})()
        self.rt.swaymsg = kill
        self.assertTrue(self.real.stop("ppsspp"))
        self.assertTrue(any(a[0] == '[app_id="PPSSPPSDL"] kill' for a in self.sway))

    def test_prepare_installs_the_firmware_or_refuses_in_plain_words(self):
        seen = []
        orig = psphome.ensure
        psphome.ensure = lambda modes, storage, install=None, log=None: seen.append(storage) or True
        try: self.real.prepare("psp")
        finally: psphome.ensure = orig
        self.assertEqual(seen, [self.real.storage])
        def refuse(*a, **k): raise psphome.ProvisionError("Add your own PSP updater (EBOOT.PBP) in EternalOS Connect first.")
        psphome.ensure = refuse
        try:
            with self.assertRaises(ml.SwitchError) as e: self.real.prepare("psp")
        finally: psphome.ensure = orig
        self.assertIn("PSP updater", str(e.exception))

    def test_write_config_makes_the_ini_and_the_command(self):
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        self.real.write_config("psp", None)
        cfg, ms = psphome.run_paths(self.modes)
        self.assertTrue(os.path.isfile(os.path.join(cfg, "ppsspp.ini")))
        self.assertTrue(os.path.isdir(ms))
        self.assertEqual(self.real.psp["argv"], psphome.argv(self.modes, self.nand, cfg, ms))
        self.assertEqual(self.real.psp["env"]["ETERNALOS_CTL"], f"{self.rt.RUN}/ppsspp.sock")

    def put_index(self, *games):
        os.makedirs(os.path.join(self.real.storage, "state"), exist_ok=True)
        for rel in [g[1] for g in games]:
            p = os.path.join(self.real.storage, "games", rel); os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(b"x")
        with open(os.path.join(self.real.storage, "state", "games.json"), "w") as f:
            json.dump({"schema": 1, "games": {g[0]: {"id": g[0], "system": "psp", "path": g[1], "title": g[2], "icon": None} for g in games}}, f)

    def test_write_config_puts_the_index_psp_games_into_the_xmb_and_tells_ppsspp_where_the_games_are(self):
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        self.put_index(("0123456789abcdef", "PSP/cube.iso", "Cube Demo"))
        self.real.write_config("psp", None)
        _, ms = psphome.run_paths(self.modes)
        self.assertTrue(os.path.isfile(os.path.join(ms, "PSP", "GAME", "EOS0123456789abcdef", "EBOOT.PBP")))
        self.assertEqual(self.real.psp["env"]["ETERNALOS_GAMES"], os.path.join(self.real.storage, "games"))

    def test_a_tile_failure_never_stops_the_home(self):
        import psptiles
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        orig = psptiles.sync
        def boom(*a, **k): raise OSError("disk full")
        psptiles.sync = boom
        try: self.real.write_config("psp", None)
        finally: psptiles.sync = orig
        self.assertIn("argv", self.real.psp)

    def test_no_index_leaves_the_users_own_folders_alone(self):
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        _, ms = psphome.run_paths(self.modes)
        mine = os.path.join(ms, "PSP", "GAME", "MINE"); os.makedirs(mine); open(os.path.join(mine, "EBOOT.PBP"), "wb").write(b"mine")
        self.real.write_config("psp", None)
        self.assertEqual(open(os.path.join(mine, "EBOOT.PBP"), "rb").read(), b"mine")

    def test_the_ini_follows_the_real_link(self):
        import sbclient
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        orig = sbclient.call
        try:
            sbclient.call = lambda cmd, *a, **k: {"ok": True, "result": {"linked": True}} if cmd == "wifi.status" else None
            self.real.write_config("psp", None)
            cfg, _ = psphome.run_paths(self.modes)
            self.assertIn("EnableWlan = True", open(os.path.join(cfg, "ppsspp.ini")).read())
            sbclient.call = lambda cmd, *a, **k: None
            self.real.write_config("psp", None)
            self.assertIn("EnableWlan = False", open(os.path.join(cfg, "ppsspp.ini")).read())
        finally: sbclient.call = orig

    def test_start_runs_the_binary_with_the_env_and_logs_to_a_file_not_the_terminal(self):
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        self.real.write_config("psp", None); self.real.start("psp", None)
        cmd = [a for a in self.sway if a[0] == "exec"][-1][1]
        self.assertIn("/opt/ppsspp/PPSSPPSDL", cmd); self.assertIn("--vsh", cmd); self.assertIn("ETERNALOS_CTL=", cmd)
        self.assertIn("ppsspp.log", cmd)
        self.assertEqual(self.real.started_engine, "ppsspp")

    def test_arrange_puts_the_window_on_the_main_screen_fullscreen(self):
        tree = {"type": "root", "nodes": [{"type": "workspace", "name": "2", "nodes": [{"id": 7, "app_id": "PPSSPPSDL", "rect": {"width": 640, "height": 480}}]}]}
        self.rt.swaymsg = lambda *a: self.sway.append(a) or type("R", (), {"returncode": 0, "stderr": "", "stdout": json.dumps(tree)})()
        self.assertEqual(self.real.arrange_psp(wait=1), 1)
        cmds = [" ".join(a) for a in self.sway]
        self.assertTrue(any("move container to workspace 1" in c or ("move" in c and "workspace" in c and "1" in c) for c in cmds), cmds)
        self.assertTrue(any("fullscreen" in c and "enable" in c for c in cmds), cmds)

    def test_arrange_gives_up_quietly_with_no_window(self):
        self.rt.swaymsg = lambda *a: type("R", (), {"returncode": 0, "stderr": "", "stdout": "{}"})()
        self.assertEqual(self.real.arrange_psp(wait=0.2), 0)

    OUTS = [{"name": "DSI-2", "active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"name": "DSI-1", "active": True, "rect": {"x": 640, "y": 0, "width": 640, "height": 480}}]
    TREE = {"type": "root", "nodes": [{"type": "workspace", "name": "2", "nodes": [{"id": 7, "app_id": "PPSSPPSDL", "rect": {"width": 640, "height": 480}}]}]}

    SCR = {"bottom": {"output": "DSI-1"}, "top": {"output": "DSI-2"}, "touch": {"bottom": "Goodix Capacitive TouchScreen", "bottom_path": "platform-b", "top_path": "platform-a"}}

    def _sway(self, outs):
        self.rt.load_screens = lambda: self.SCR; self.addCleanup(lambda: setattr(self.rt, "load_screens", self.saved_screens))
        def f(*a):
            self.sway.append(a)
            return type("R", (), {"returncode": 0, "stderr": "", "stdout": json.dumps(outs if "get_outputs" in a else self.TREE)})()
        self.rt.swaymsg = f

    def test_the_lower_screen_gets_the_touch_zone_panel_when_the_window_is_placed(self):
        self._sway(self.OUTS); self.assertEqual(self.real.arrange_psp(wait=1), 1)
        bg = [a for a in self.sway if a[:3] == ("output", "DSI-1", "bg")]
        self.assertEqual(len(bg), 1); self.assertTrue(bg[0][3].startswith(self.rt.RUN)); self.assertEqual(open(bg[0][3], "rb").read(8), b"\x89PNG\r\n\x1a\n")

    def test_one_screen_means_no_panel(self):
        self._sway(self.OUTS[:1]); self.assertEqual(self.real.arrange_psp(wait=1), 1)
        self.assertFalse([a for a in self.sway if a[:1] == ("output",)])

    def test_the_panel_goes_when_the_psp_home_stops(self):
        self._sway(self.OUTS); self.real.arrange_psp(wait=1); self.sway.clear()
        self.real.stop("ppsspp")
        self.assertIn(("output", "DSI-1", "bg", "#000000", "solid_color"), self.sway)


class RetroAchievements(Scratch):
    """The PSP home uses the shared RetroAchievements sign-in (docs/retroachievements.md "PSP"): env for the patched PPSSPP, the hardcore flag in launch.json.
    Nothing here starts a network call: PPSSPP reads the token file itself."""
    def setUp(self):
        super().setUp()
        self.ra = os.path.join(self.root, "storage", "eternalos", "ra"); os.makedirs(self.ra)

    def sign_in(self, user="Player_1", token="AbCd1234+/="):
        fd = os.open(os.path.join(self.ra, "token.json"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f: json.dump({"user": user, "token": token}, f)

    def env(self, settings, storage=None):
        return psphome.ra_env(settings, storage or os.path.join(self.root, "storage"))

    def test_env_carries_the_dir_and_the_switches_never_the_token(self):
        self.sign_in()
        e = self.env({"ra.enabled": True, "ra.hardcore": True})
        self.assertEqual(e, {"ETERNALOS_RA_DIR": self.ra, "ETERNALOS_RA_ENABLED": "1", "ETERNALOS_RA_HARDCORE": "1"})
        self.assertNotIn("AbCd1234", json.dumps(e)); self.assertNotIn("Player_1", json.dumps(e))

    def test_defaults_are_enabled_and_softcore(self):
        self.sign_in()
        self.assertEqual(self.env({})["ETERNALOS_RA_ENABLED"], "1"); self.assertEqual(self.env({})["ETERNALOS_RA_HARDCORE"], "0")
        self.assertEqual(self.env(None)["ETERNALOS_RA_HARDCORE"], "0")

    def test_ra_enabled_off_turns_both_off(self):
        self.sign_in()
        e = self.env({"ra.enabled": False, "ra.hardcore": True})
        self.assertEqual((e["ETERNALOS_RA_ENABLED"], e["ETERNALOS_RA_HARDCORE"]), ("0", "0"))

    def test_hardcore_needs_a_valid_shared_sign_in(self):
        self.assertEqual(self.env({"ra.hardcore": True})["ETERNALOS_RA_HARDCORE"], "0")        # signed out
        self.sign_in(token="bad token"); self.assertEqual(self.env({"ra.hardcore": True})["ETERNALOS_RA_HARDCORE"], "0")   # odd characters are refused, like RetroArch's
        with open(os.path.join(self.ra, "token.json"), "w") as f: f.write("not json")
        self.assertEqual(self.env({"ra.hardcore": True})["ETERNALOS_RA_HARDCORE"], "0")

    def test_hardcore_not_allowed_ignores_a_stored_ra_hardcore(self):
        self.sign_in()
        old = ml.RA_HARDCORE_ALLOWED; ml.RA_HARDCORE_ALLOWED = False
        try: self.assertEqual(self.env({"ra.hardcore": True})["ETERNALOS_RA_HARDCORE"], "0")
        finally: ml.RA_HARDCORE_ALLOWED = old

    def test_a_non_bool_setting_is_not_hardcore(self):
        self.sign_in()
        for v in ("yes", 1, "true", None): self.assertEqual(self.env({"ra.hardcore": v})["ETERNALOS_RA_HARDCORE"], "0")

    def test_the_shared_directory_is_the_one_the_other_homes_use(self):
        self.assertEqual(self.env({})["ETERNALOS_RA_DIR"], f"{self.root}/storage/eternalos/ra")

    def test_launch_json_names_the_session_hardcore_for_the_overlay(self):
        self.assertEqual(psphome.launch_info(True), {"mode": "psp", "game": None, "title_id": "psp", "game_id": "", "engine": "ppsspp", "hardcore": True})
        self.assertNotIn("hardcore", psphome.launch_info(False)); self.assertNotIn("engine", psphome.launch_info(False))

    def test_sysbridge_overlay_shows_hardcore_for_the_psp_session(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'sysbridge')); self.addCleanup(sys.path.pop, 0)
        import sysbridge as sb, overlay
        info = psphome.launch_info(True)
        self.assertTrue(sb.hardcore_running(info, signed_in=True))
        self.assertFalse(sb.hardcore_running(info, signed_in=False))                 # same guard: hardcore needs the shared sign-in
        self.assertFalse(sb.hardcore_running(psphome.launch_info(False), signed_in=True))
        self.assertFalse(sb.hardcore_running({"mode": "psp", "engine": "ppsspp"}, signed_in=True))   # the flag must be literally True
        schema = {"keys": [], "actions": [], "choice_labels": {}}
        rows = overlay.rows(schema, hardcore=True)
        self.assertEqual(overlay.badge(True), "Hardcore")
        self.assertTrue(all(r.get("disabled") in (None, "Off in hardcore") for r in rows))

    def test_real_runtime_passes_the_env_and_marks_launch_json(self):
        import runtime, sbclient
        self.sign_in()
        runtime.RUN = os.path.join(self.root, "run"); os.makedirs(runtime.RUN, exist_ok=True)
        saved = (sbclient.settings, sbclient.call, runtime.pids, runtime.swaymsg)
        sbclient.settings = lambda: {"ra.enabled": True, "ra.hardcore": True}; sbclient.call = lambda *a, **k: None
        self.addCleanup(lambda: setattr(sbclient, "settings", saved[0])); self.addCleanup(lambda: setattr(sbclient, "call", saved[1]))
        modes = json.loads(json.dumps(MODES)); modes["modes"]["psp"]["nand"] = self.nand
        fake_install(None, self.nand); psphome.write_marker(self.nand, self.updater)
        real = runtime.Real(modes, os.path.join(self.root, "storage"))
        runtime.swaymsg = lambda *a: type("R", (), {"returncode": 0, "stderr": "", "stdout": "{}"})(); runtime.pids = lambda n: []
        self.addCleanup(lambda: (setattr(runtime, "swaymsg", saved[3]), setattr(runtime, "pids", saved[2])))
        real.write_config("psp", None)
        self.assertEqual(real.psp["env"]["ETERNALOS_RA_HARDCORE"], "1"); self.assertEqual(real.psp["env"]["ETERNALOS_RA_DIR"], self.ra)
        real.start("psp", None)
        info = json.load(open(os.path.join(runtime.RUN, "launch.json")))
        self.assertEqual((info["engine"], info["hardcore"]), ("ppsspp", True))
        sbclient.settings = lambda: {"ra.hardcore": False}
        real.write_config("psp", None); real.start("psp", None)
        self.assertNotIn("hardcore", json.load(open(os.path.join(runtime.RUN, "launch.json"))))


class Keeper(Scratch):
    """modes/common/agent.py: the session keeper watches PPSSPP and stays quiet while the patched PPSSPP beats for itself."""
    def setUp(self):
        super().setUp()
        import agent, runtime
        self.ag, self.rt = agent, runtime
        self.saved = (runtime.RUN, runtime.pids, agent.sbclient.call)
        runtime.RUN = os.path.join(self.root, "run"); os.makedirs(runtime.RUN)
        self.beats = []
        agent.sbclient.call = lambda cmd, **k: self.beats.append(cmd) or {"ok": True}
        self.addCleanup(lambda: (setattr(runtime, "RUN", self.saved[0]), setattr(runtime, "pids", self.saved[1]), setattr(agent.sbclient, "call", self.saved[2])))

    def test_the_process_it_watches_is_ppsspp_in_the_psp_home(self):
        self.assertEqual(self.ag.emulator_process({"mode": "psp"}), "PPSSPPSDL")
        self.assertEqual(self.ag.emulator_process({"mode": "ds"}), "melonDS")

    def test_stock_ppsspp_gets_the_process_alive_beat(self):
        self.rt.pids = lambda n: [os.getpid()] if n == "PPSSPPSDL" else []
        json.dump({"mode": "psp", "game": None, "title_id": "psp"}, open(os.path.join(self.rt.RUN, "launch.json"), "w"))
        a = self.ag.Agent(self.root); self.assertTrue(a.beat()); self.assertEqual(self.beats, ["app.beat"])

    def test_a_fresh_status_file_means_ppsspp_beats_for_itself(self):
        self.rt.pids = lambda n: [os.getpid()] if n == "PPSSPPSDL" else []
        json.dump({"mode": "psp", "game": None, "title_id": "psp"}, open(os.path.join(self.rt.RUN, "launch.json"), "w"))
        json.dump({"ok": True, "pid": os.getpid(), "ts": time.time() * 1000}, open(os.path.join(self.rt.RUN, "ppsspp-status.json"), "w"))
        a = self.ag.Agent(self.root); self.assertTrue(a.beat()); self.assertNotIn("app.beat", self.beats)      # it only asks the link for its Wi-Fi

    def test_the_keeper_hands_a_saved_connection_to_the_device_and_follows_the_link(self):
        self.rt.pids = lambda n: [os.getpid()] if n == "PPSSPPSDL" else []
        json.dump({"mode": "psp", "game": None, "title_id": "psp"}, open(os.path.join(self.rt.RUN, "launch.json"), "w"))
        json.dump({"ok": True, "pid": os.getpid(), "ts": time.time() * 1000}, open(os.path.join(self.rt.RUN, "ppsspp-status.json"), "w"))
        lines = []
        orig = psphome.ctl
        def fake(sock, line, timeout=3):
            lines.append(line)
            return net_reply(auth=2) if line == "net.take" and lines.count("net.take") == 1 else {"ok": True, "net": None}
        psphome.ctl = fake
        joins = []
        self.ag.sbclient.call = lambda cmd, **k: (joins.append((cmd, k)) or {"ok": True, "result": {"linked": True, "slot": 1}})
        try:
            a = self.ag.Agent(self.root); self.assertTrue(a.beat())
            self.assertTrue(a.beat())                                    # within the interval: no second look
        finally: psphome.ctl = orig
        self.assertEqual(lines, ["net.take", "wlan on"])
        self.assertIn(("wifi.join", {"ssid": "HomeNet", "security": "wpa2", "passphrase": "hunter2hunter2", "connect": True}), joins)

    def _running(self):
        self.rt.pids = lambda n: [os.getpid()] if n == "PPSSPPSDL" else []
        json.dump({"mode": "psp", "game": None, "title_id": "psp"}, open(os.path.join(self.rt.RUN, "launch.json"), "w"))
        json.dump({"ok": True, "pid": os.getpid(), "ts": time.time() * 1000}, open(os.path.join(self.rt.RUN, "ppsspp-status.json"), "w"))

    def _index(self, *ids):
        os.makedirs(os.path.join(self.root, "state"), exist_ok=True)
        games = {}
        for i in ids:
            os.makedirs(os.path.join(self.root, "games", "PSP"), exist_ok=True); open(os.path.join(self.root, "games", "PSP", i + ".iso"), "wb").close()
            games[i] = {"id": i, "system": "psp", "path": f"PSP/{i}.iso", "title": "Game " + i[:2]}
        with open(os.path.join(self.root, "state", "games.json"), "w") as f: json.dump({"schema": 1, "games": games}, f)

    def test_a_game_added_while_the_home_runs_gets_a_tile_and_the_xmb_rescans(self):
        self._running(); ms = os.path.join(self.root, "memstick")
        saved = (psphome.ctl, psphome.run_paths); lines = []
        psphome.ctl = lambda sock, line, timeout=3: lines.append(line) or {"ok": True}
        psphome.run_paths = lambda m: (os.path.join(self.root, "cfg"), ms)
        try:
            a = self.ag.Agent(self.root); self._index("0123456789abcdef"); self.assertTrue(a.beat())
            self.assertTrue(os.path.isdir(os.path.join(ms, "PSP", "GAME", "EOS0123456789abcdef"))); self.assertIn("rescan", lines)
            a.last_psp = 0; lines.clear(); self._index(); a.beat()
            self.assertFalse(os.path.exists(os.path.join(ms, "PSP", "GAME", "EOS0123456789abcdef"))); self.assertIn("rescan", lines)
        finally: psphome.ctl, psphome.run_paths = saved

    def test_rescan_asks_the_patched_emulator_and_reads_its_answer(self):
        saved = psphome.ctl
        try:
            psphome.ctl = lambda s, l, timeout=3: {"ok": True, "rescanning": True} if l == "rescan" else None
            self.assertTrue(psphome.rescan("x.sock"))
            psphome.ctl = lambda s, l, timeout=3: {"ok": False, "error": "bad_command"}; self.assertFalse(psphome.rescan("x.sock"))
            psphome.ctl = lambda s, l, timeout=3: None; self.assertFalse(psphome.rescan("x.sock"))
            psphome.ctl = lambda s, l, timeout=3: {"ok": True, "rescanning": False, "why": "game"}; self.assertTrue(psphome.rescan("x.sock"))   # a title runs: the XMB lists the folder when it exits
        finally: psphome.ctl = saved

    def test_a_tap_on_the_lower_screen_reaches_the_emulator_as_a_control_line(self):
        import pspbottom, struct
        self._running(); r, w = os.pipe(); lines = []
        saved = (psphome.ctl, pspbottom.open_touch, self.rt.sway_outputs, self.rt.load_screens)
        psphome.ctl = lambda sock, line, timeout=3: lines.append((sock, line)) or {"ok": True}
        outs = [{"name": "A", "active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"name": "B", "active": True, "rect": {"x": 640, "y": 0, "width": 640, "height": 480}}]
        self.rt.sway_outputs = lambda: outs; self.rt.load_screens = lambda: {"bottom": {"output": "B"}, "touch": {"bottom": "ts"}}
        opened = []
        pspbottom.open_touch = lambda name, region, path=None, proc=None: opened.append((name, region, path)) or (r, pspbottom.Touch((0, 639), (0, 479), pspbottom.own_region()))
        try:
            a = self.ag.Agent(self.root); self.assertTrue(a.beat()); self.assertTrue(a.bottom)
            ok = next(z for z in pspbottom.ZONES if z.id == "ok")
            ev = lambda t, c, v: struct.pack("llHHi", 0, 0, t, c, v)
            os.write(w, ev(3, 0, int((ok.x0 + ok.x1) / 2 * 639)) + ev(3, 1, int((ok.y0 + ok.y1) / 2 * 479)) + ev(1, 0x14a, 1) + ev(0, 0, 0))
            t = time.time() + 3
            while not [l for l in lines if l[1] == "key cross"] and time.time() < t: time.sleep(0.02)
            self.assertIn((os.path.join(self.rt.RUN, "ppsspp.sock"), "key cross"), lines); self.assertEqual(opened[0][0], "ts")
            self.rt.pids = lambda n: []; a.beat()                                         # PPSSPP gone: the reader stops
            self.assertIsNone(a.bottom)
        finally:
            psphome.ctl, pspbottom.open_touch, self.rt.sway_outputs, self.rt.load_screens = saved
            if a.bottom: a.bottom.stop()
            os.close(w)

    def test_no_touch_device_is_not_an_error(self):
        import pspbottom
        self._running(); saved = (pspbottom.open_touch, self.rt.sway_outputs)
        self.rt.sway_outputs = lambda: []
        try: a = self.ag.Agent(self.root); self.assertTrue(a.beat()); self.assertIsNone(a.bottom)
        finally: pspbottom.open_touch, self.rt.sway_outputs = saved

    def test_the_keeper_looks_nowhere_with_a_stock_ppsspp(self):
        self.rt.pids = lambda n: [os.getpid()] if n == "PPSSPPSDL" else []
        json.dump({"mode": "psp", "game": None, "title_id": "psp"}, open(os.path.join(self.rt.RUN, "launch.json"), "w"))
        orig = psphome.ctl
        psphome.ctl = lambda *a, **k: self.fail("no control socket on a stock PPSSPP")
        try: self.assertTrue(self.ag.Agent(self.root).beat())
        finally: psphome.ctl = orig

    def test_home_and_close_leave_the_psp_menu_for_the_default_home(self):
        plan = ml.return_plan(None, "psp", MODES)
        self.assertEqual((plan["mode"], plan["game"], plan["native"]), (MODES["default"], None, False))
        self.assertEqual(ml.next_switch("return", None, None, None, "psp", MODES)[:2], (MODES["default"], None))
        self.assertTrue(ml.agent_handles_home("psp", MODES, plan))    # the keeper takes the HOME key: PPSSPP has no binding for it


class Switching(unittest.TestCase):
    class Ctl:
        def __init__(self, running=None): self.log = []; self.running = running; self.modes = MODES
        def current_running(self): return self.running
        def stop(self, kind): self.log.append(("stop", kind)); self.running = None; return True
        def prepare(self, mode): self.log.append(("prepare", mode))
        def write_config(self, mode, game): self.log.append(("config", mode, game))
        def start(self, mode, game): self.log.append(("start", mode, game)); self.running = "ppsspp"
        def set_mode(self, mode): self.log.append(("mode", mode))
        def agent(self, on): self.log.append(("agent", on))

    def test_from_3ds_to_psp_stops_azahar_prepares_configs_starts_and_keeps_a_keeper(self):
        c = self.Ctl("azahar"); ml.switch("psp", MODES, c, caps={"psp-home"})
        self.assertEqual(c.log, [("stop", "azahar"), ("prepare", "psp"), ("config", "psp", None), ("start", "psp", None), ("mode", "psp"), ("agent", True)])

    def test_from_psp_back_to_3ds(self):
        c = self.Ctl("ppsspp"); ml.switch("3ds", MODES, c)
        self.assertEqual(c.log, [("agent", False), ("stop", "ppsspp"), ("start", "3ds", None), ("mode", "3ds")])

    def test_psp_takes_no_game_yet(self):
        with self.assertRaises(ml.SwitchError): ml.switch("psp", MODES, self.Ctl(), game="/g/a.iso", caps={"psp-home"})

    def test_missing_updater_refuses_before_stopping_anything(self):
        c = self.Ctl("azahar")
        with self.assertRaises(ml.SwitchError): ml.switch("psp", MODES, c, missing=lambda m: ["updater"], caps={"psp-home"})
        self.assertEqual(c.log, [])

    def test_a_prepare_that_refuses_stops_the_start(self):
        c = self.Ctl("azahar")
        def refuse(mode): raise ml.SwitchError("no good")
        c.prepare = refuse
        with self.assertRaises(ml.SwitchError): ml.switch("psp", MODES, c, caps={"psp-home"})
        self.assertNotIn("start", [x[0] for x in c.log])


if __name__ == "__main__":
    unittest.main()
