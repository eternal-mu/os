"""Unit tests for the DS/DSi mode layer: config generator (modelib) and the switch logic. Run: python3 -m unittest discover -s modes/tests"""
import json, os, sys, tomllib, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'common'))
import modelib as ml

MODES = ml.load_modes()
SET = {"time.zone": "Asia/Tokyo", "audio.mic": True, "audio.volume": 40, "gfx.resolution": "2x", "screen.swap": False}


def cfg(mode, settings=SET, **kw):
    text, env = ml.build_config(mode, MODES, settings, storage="/storage", **kw)
    return tomllib.loads(text), env


class ModesFile(unittest.TestCase):
    def test_the_homes_and_defaults(self):
        self.assertEqual(sorted(k for k, m in MODES["modes"].items() if not m.get("game_only")), ["3ds", "ds", "dsi", "hb", "psp", "twilight", "other"])   # + retro, a game-only mode
        self.assertEqual(MODES["default"], "3ds")

    def test_every_melonds_mode_has_files_and_a_home_action(self):
        for k, m in MODES["modes"].items():
            if m["emulator"] == "melonds":
                self.assertIn(m["home"], ("relaunch", "power_button"), k)
                self.assertIn("bios9", m["files"]); self.assertIn("firmware", m["files"])

    def test_no_personal_or_absolute_user_paths(self):
        self.assertNotIn("/Users/", open(os.path.join(os.path.dirname(ml.__file__), "..", "modes.json")).read())


class RetroAchievementsEnv(unittest.TestCase):
    def test_defaults_enabled_softcore_with_token_dir_on_the_data_partition(self):
        _, env = cfg("ds", {})
        self.assertEqual((env["ETERNALOS_RA_ENABLED"], env["ETERNALOS_RA_HARDCORE"], env["ETERNALOS_RA_DIR"]), ("1", "0", "/storage/eternalos/ra"))

    def test_settings_map_through_in_both_melonds_modes(self):
        for mode in ("ds", "dsi"):
            _, env = cfg(mode, {"ra.enabled": False, "ra.hardcore": True})
            self.assertEqual((env["ETERNALOS_RA_ENABLED"], env["ETERNALOS_RA_HARDCORE"], env["ETERNALOS_RA_HARDCORE_ALLOWED"]), ("0", "0", "0"), mode)   # softcore only: a stored hardcore is ignored

    def test_hardcore_never_reaches_the_patched_melonds(self):
        # hardcore DS/DSi games run in RetroArch's approved core (modes/common/dshardcore.py, tests/test_dshardcore.py); melonDS stays softcore even with the flag on
        old = ml.RA_HARDCORE_ALLOWED; ml.RA_HARDCORE_ALLOWED = True
        try:
            _, env = cfg("ds", {"ra.hardcore": True})
            self.assertEqual((env["ETERNALOS_RA_HARDCORE"], env["ETERNALOS_RA_HARDCORE_ALLOWED"]), ("0", "0"))
        finally: ml.RA_HARDCORE_ALLOWED = old   # restore, never force: later suites (test_psphome) read the real value

    def test_flag_mirrors_the_schema(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', 'sysbridge'))
        import schema
        self.assertIs(ml.RA_HARDCORE_ALLOWED, schema.RA_HARDCORE_ALLOWED)

    def test_junk_values_never_turn_hardcore_on_and_no_secret_reaches_env_or_toml(self):
        text, env = ml.build_config("ds", MODES, {"ra.hardcore": "yes", "ra.token": "TOKEN123", "ra.password": "pw"}, storage="/storage")
        self.assertEqual(env["ETERNALOS_RA_HARDCORE"], "0")
        self.assertNotIn("TOKEN123", text + json.dumps(env)); self.assertNotIn("pw", json.dumps(env))

    def test_no_debug_stub_in_the_generated_config(self):
        text, _ = ml.build_config("ds", MODES, {"ra.hardcore": True}, storage="/storage")
        self.assertNotIn("GDB", text)


class DsConfig(unittest.TestCase):
    def test_console_type_and_bios_paths(self):
        c, _ = cfg("ds")
        self.assertEqual(c["Emu"]["ConsoleType"], 0)
        self.assertTrue(c["Emu"]["ExternalBIOSEnable"])
        self.assertEqual(c["DS"]["BIOS9Path"], "/storage/eternalos/system/ds/bios9.bin")
        self.assertEqual(c["DS"]["BIOS7Path"], "/storage/eternalos/system/ds/bios7.bin")
        self.assertEqual(c["DS"]["FirmwarePath"], "/storage/eternalos/state/ds/firmware.bin")   # melonDS writes the firmware back: a work copy
        self.assertNotIn("NANDPath", c.get("DSi", {}))

    def test_menu_boot_has_no_direct_boot(self):
        c, _ = cfg("ds")
        self.assertFalse(c["Emu"]["DirectBoot"])

    def test_game_boot_direct(self):
        c, _ = cfg("ds", game="/storage/games/x.nds")
        self.assertTrue(c["Emu"]["DirectBoot"])

    def test_windows_top_and_bottom_only(self):
        c, _ = cfg("ds"); i = c["Instance0"]
        self.assertEqual(i["Window0"]["ScreenSizing"], 4); self.assertEqual(i["Window1"]["ScreenSizing"], 5)
        self.assertTrue(i["Window1"]["Enabled"])

    def test_single_output_session_gets_one_window(self):
        c, _ = cfg("ds", dual=False); i = c["Instance0"]
        self.assertFalse(i["Window1"]["Enabled"]); self.assertEqual(i["Window0"]["ScreenSizing"], 0)

    def test_states_per_mode(self):
        a, _ = cfg("ds"); b, _ = cfg("dsi")
        self.assertEqual(a["Instance0"]["SavestatePath"], "/storage/eternalos/states/ds")
        self.assertEqual(b["Instance0"]["SavestatePath"], "/storage/eternalos/states/dsi")


class DsiConfig(unittest.TestCase):
    def test_paths_and_switches(self):
        c, _ = cfg("dsi")
        self.assertEqual(c["Emu"]["ConsoleType"], 1)
        self.assertTrue(c["Emu"]["ExternalBIOSEnable"], "DS BIOS switch is checked in DSi mode too (doc 6.1)")
        self.assertTrue(c["DSi"]["ExternalBIOSEnable"])
        self.assertEqual(c["DSi"]["NANDPath"], "/storage/eternalos/state/dsi/nand.bin")
        self.assertEqual(c["DSi"]["BIOS9Path"], "/storage/eternalos/system/dsi/bios9i.bin")
        self.assertEqual(c["DSi"]["FirmwarePath"], "/storage/eternalos/state/dsi/firmware.bin")
        self.assertFalse(c["Emu"]["DirectBoot"])

    def test_power_button_hotkey_on_home_key(self):
        c, _ = cfg("dsi")
        self.assertEqual(c["Instance0"]["Keyboard"]["HK_PowerButton"], 66)
        d, _ = cfg("ds"); self.assertNotIn("HK_PowerButton", d["Instance0"]["Keyboard"])

    def test_fullscreen_hotkey_bound_for_both_modes(self):
        for m in ("ds", "dsi"): self.assertEqual(cfg(m)[0]["Instance0"]["Keyboard"]["HK_FullscreenToggle"], 0x100003a)

    def test_dsi_volume_sync_off_and_full_volume(self):
        c, _ = cfg("dsi"); a = c["Instance0"]["Audio"]
        self.assertFalse(a["DSiVolumeSync"]); self.assertEqual(a["Volume"], 256)


class Hooks(unittest.TestCase):
    def test_tz_into_environment_and_rtc_synced_to_host(self):
        c, env = cfg("ds")
        self.assertEqual(env["TZ"], "Asia/Tokyo")
        self.assertTrue(c["Instance0"]["RTC"]["SyncToHost"])

    def test_bad_zone_falls_back_to_utc(self):
        _, env = cfg("ds", {"time.zone": "../../etc/passwd"}); self.assertEqual(env["TZ"], "UTC")
        _, env = cfg("ds", {}); self.assertEqual(env["TZ"], "UTC")

    def test_mic_follows_setting(self):
        self.assertEqual(cfg("ds", {"audio.mic": True})[0]["Mic"]["InputType"], 1)
        self.assertEqual(cfg("ds", {"audio.mic": False})[0]["Mic"]["InputType"], 0)

    def test_render_size_from_gfx_resolution(self):
        c, _ = cfg("ds", SET, renderer="opengl"); self.assertEqual(c["3D"]["Renderer"], 1); self.assertEqual(c["3D"]["GL"]["ScaleFactor"], 2)
        c, _ = cfg("ds", SET); self.assertEqual(c["3D"]["Renderer"], 0)
        c, _ = cfg("ds", {"gfx.resolution": "auto"}, renderer="opengl"); self.assertEqual(c["3D"]["GL"]["ScaleFactor"], 1)

    def test_firmware_override_only_when_user_keys_exist(self):
        c, _ = cfg("ds"); self.assertFalse(c["Instance0"]["Firmware"]["OverrideSettings"])
        c, _ = cfg("ds", dict(SET, **{"user.nickname": "Ada", "user.language": "fr", "user.birthday": "07-04", "user.colour": 5}))
        f = c["Instance0"]["Firmware"]
        self.assertTrue(f["OverrideSettings"]); self.assertEqual(f["Username"], "Ada"); self.assertEqual(f["Language"], 2)
        self.assertEqual((f["BirthdayMonth"], f["BirthdayDay"]), (7, 4)); self.assertEqual(f["FavouriteColour"], 5)

    def test_dsi_override_needs_nickname_and_language_because_melonds_writes_every_field(self):
        # melonDS' DSi path overwrites nickname, language, colour, birthday and message in the NAND unconditionally: a partial set would blank the rest
        c, _ = cfg("dsi", dict(SET, **{"user.nickname": "Ada"})); self.assertFalse(c["Instance0"]["Firmware"]["OverrideSettings"])
        c, _ = cfg("dsi", dict(SET, **{"user.language": "fr"})); self.assertFalse(c["Instance0"]["Firmware"]["OverrideSettings"])
        c, _ = cfg("dsi", dict(SET, **{"user.nickname": "Ada", "user.language": "fr", "user.birthday": "7-4"}))
        f = c["Instance0"]["Firmware"]
        self.assertTrue(f["OverrideSettings"]); self.assertEqual((f["Username"], f["Language"], f["BirthdayMonth"], f["BirthdayDay"]), ("Ada", 2, 7, 4))

    def test_bad_user_values_ignored(self):
        c, _ = cfg("ds", dict(SET, **{"user.nickname": "", "user.language": "klingon", "user.birthday": "13-45", "user.colour": 99}))
        f = c["Instance0"]["Firmware"]; self.assertFalse(f["OverrideSettings"])

    def test_toml_string_escaping(self):
        c, _ = cfg("ds", dict(SET, **{"user.nickname": 'A"b\\c'})); self.assertEqual(c["Instance0"]["Firmware"]["Username"], 'A"b\\c')

    def test_gamepad_profile(self):
        c, _ = cfg("ds", SET, profile={"inputs": {"gamepad": "dualsense"}}); self.assertEqual(c["Instance0"]["Joystick"]["Up"], 257)
        c, _ = cfg("ds", SET, profile={"inputs": {"keyboard": "virtio"}}); self.assertNotIn("Joystick", c["Instance0"])

    def test_battery_static_defaults(self):
        c, _ = cfg("dsi"); self.assertEqual(c["Instance0"]["DSi"]["Battery"]["Level"], 15)


class MissingFiles(unittest.TestCase):
    def test_reports_missing_roles_per_mode(self):
        have = {"ds/bios9.bin", "ds/bios7.bin"}
        self.assertEqual(ml.missing_files("ds", MODES, "/s", exists=lambda p: p[len("/s/eternalos/system/"):] in have), ["firmware"])
        self.assertEqual(sorted(ml.missing_files("dsi", MODES, "/s", exists=lambda p: False)),
                         sorted(["bios9", "bios7", "bios9i", "bios7i", "firmware", "nand"]))
        self.assertEqual(ml.missing_files("3ds", MODES, "/s", exists=lambda p: False), [])


class FastForward(unittest.TestCase):
    """ff.key / ff.speed -> melonDS (Keyboard.HK_FastForward, FastForwardFPS) and Azahar (Turbo Mode (Hold) shortcut, turbo_limit).
    melonDS keys per Config.cpp (HKKey_FastForward = Keyboard.HK_FastForward, hold; FastForwardFPS, base TargetFPS 60); Azahar per config.cpp
    (Shortcuts\\Main Window\\Turbo Mode (Hold)), turbo_limit in percent, 0 = unlimited (perf_stats.cpp)."""
    PROF = {"reserved_keys": ["f12", "f10"]}
    F10, F12 = 0x1000030 + 9, 0x1000030 + 11

    def mel(self, st, prof=PROF):
        return cfg("ds", st, profile=prof)[0]

    def test_melonds_default_is_the_last_reserved_key_at_2x(self):
        c = self.mel({})
        self.assertEqual(c["Instance0"]["Keyboard"]["HK_FastForward"], self.F10)
        self.assertEqual(c["FastForwardFPS"], 120.0)

    def test_melonds_speeds(self):
        for sp, fps in (("2x", 120.0), ("3x", 180.0), ("unlimited", 1000.0)):
            self.assertEqual(self.mel({"ff.speed": sp})["FastForwardFPS"], fps, sp)

    def test_melonds_explicit_key(self):
        self.assertEqual(self.mel({"ff.key": "f12", "overlay.hotkey": "f10"})["Instance0"]["Keyboard"]["HK_FastForward"], self.F12)

    def test_ff_key_never_the_overlay_key(self):
        self.assertIsNone(ml.ff_key({}, {"reserved_keys": ["f12"]}))                      # only one reserved key: nothing to bind
        self.assertNotIn("HK_FastForward", self.mel({}, {"reserved_keys": ["f12"]}).get("Instance0", {}).get("Keyboard", {}))
        self.assertEqual(ml.ff_key({"overlay.hotkey": "f10"}, self.PROF), "f12")            # default skips the overlay's key

    def test_unmappable_key_binds_nothing(self):
        self.assertNotIn("HK_FastForward", self.mel({"ff.key": "select+r"}, {"reserved_keys": ["f12", "select+r"]})["Instance0"]["Keyboard"])

    def test_bad_values_fall_back(self):
        c = self.mel({"ff.speed": "9x", "ff.key": "nope"})
        self.assertEqual(c["FastForwardFPS"], 120.0); self.assertEqual(c["Instance0"]["Keyboard"]["HK_FastForward"], self.F10)

    def test_azahar_ini(self):
        t = ml.azahar_ff_ini({}, self.PROF)
        self.assertIn("[Renderer]\nturbo_limit\\default=false\nturbo_limit=200", t)
        self.assertIn("[UI]\nShortcuts\\Main%20Window\\Turbo%20Mode%20%28Hold%29\\KeySeq\\default=false\nShortcuts\\Main%20Window\\Turbo%20Mode%20%28Hold%29\\KeySeq=F10", t)
        self.assertIn("turbo_limit=300", ml.azahar_ff_ini({"ff.speed": "3x"}, self.PROF))
        self.assertIn("turbo_limit=0", ml.azahar_ff_ini({"ff.speed": "unlimited"}, self.PROF))
        self.assertNotIn("KeySeq", ml.azahar_ff_ini({}, {"reserved_keys": ["f12"]}))

    def test_azahar_device_ini(self):
        """A device profile's `azahar` block (section -> key -> value) becomes non-default qt-config.ini keys; the RG DS turns on background
        shader building and turns off accurate shader math (Kyle 2026-12-16: HOME lagged)."""
        t = ml.azahar_device_ini({"azahar": {"Renderer": {"async_shader_compilation": True, "shaders_accurate_mul": False}}})
        self.assertIn("[Renderer]\nasync_shader_compilation\\default=false\nasync_shader_compilation=true\n", t)
        self.assertIn("shaders_accurate_mul\\default=false\nshaders_accurate_mul=false\n", t)
        self.assertEqual(ml.azahar_device_ini({}), "")
        self.assertEqual(ml.azahar_device_ini(None), "")
        self.assertEqual(ml.azahar_device_ini({"azahar": "junk"}), "")
        self.assertEqual(ml.azahar_device_ini({"azahar": {"Renderer": "junk", "UI": {"bad key": 1, "ok": "x\ny"}}}), "")   # no bad keys or newlines

    def test_rgds_profile_speeds_up_azahar(self):
        import json, os
        prof = json.load(open(os.path.join(os.path.dirname(__file__), "..", "..", "devices", "rgds", "device.json")))
        merged = ml.merge_ini("[Renderer]\nasync_shader_compilation=false\nshaders_accurate_mul=true\n", ml.azahar_ff_ini({}, prof) + ml.azahar_device_ini(prof))
        self.assertIn("async_shader_compilation=true", merged); self.assertIn("shaders_accurate_mul=false", merged)
        self.assertIn("turbo_limit=200", merged)
        self.assertNotIn("async_shader_compilation=false", merged)

    def test_azahar_motion_ini(self):
        """3DS motion comes from sysbridge's local DSU server: the input profile's motion device is otherhook UDP on 127.0.0.1:26760 (docs/input.md)."""
        t = ml.azahar_motion_ini({}, {"motion": {"iio": "icm42607p"}})
        self.assertIn("[Controls]\nprofiles\\1\\motion_device\\default=false\nprofiles\\1\\motion_device=engine:otherhookudp", t)
        self.assertIn("profiles\\1\\udp_input_address=127.0.0.1", t); self.assertIn("profiles\\1\\udp_input_port=26760", t)
        self.assertIn("profiles\\size=1", ml.azahar_motion_ini({}, {"motion": {"iio": "x"}}, base=""))
        self.assertNotIn("profiles\\size", ml.azahar_motion_ini({}, {"motion": {"iio": "x"}}, base="[Controls]\nprofiles\\size=2\n"))

    def test_azahar_motion_ini_off_or_no_imu_leaves_the_stock_motion_device(self):
        self.assertEqual(ml.azahar_motion_ini({}, {}), "")                                                   # no IMU on this device
        self.assertEqual(ml.azahar_motion_ini({}, {"motion": {"iio": None}}), "")
        t = ml.azahar_motion_ini({"input.motion": False}, {"motion": {"iio": "icm42607p"}})
        self.assertIn("motion_device=engine:motion_emu", t); self.assertNotIn("otherhookudp", t)            # off: nothing listens, no stray UDP client

    def test_azahar_motion_ini_merges_into_an_existing_config(self):
        base = "[Controls]\nprofile=0\nprofiles\\size=1\nprofiles\\1\\motion_device=engine:motion_emu,update_period:100\nprofiles\\1\\name=Default\n\n[Renderer]\nfoo=1\n"
        prof = {"motion": {"iio": "icm42607p"}}
        out = ml.merge_ini(base, ml.azahar_ff_ini({}, {"reserved_keys": ["f12"]}) + ml.azahar_motion_ini({}, prof, base=base))
        self.assertIn("profiles\\1\\motion_device=engine:otherhookudp\n", out)
        self.assertNotIn("motion_emu", out)
        self.assertEqual(out.count("profiles\\size=1"), 1); self.assertIn("profiles\\1\\name=Default", out); self.assertIn("foo=1", out)
        back = ml.merge_ini(out, ml.azahar_motion_ini({"input.motion": False}, prof, base=out))   # turning it off puts the stock device back
        self.assertIn("motion_device=engine:motion_emu", back); self.assertNotIn("otherhookudp", back)

    def test_merge_ini_replaces_in_section(self):
        base = "[Renderer]\nturbo_limit=200\nfoo=1\n\n[Layout]\na=b\n"
        out = ml.merge_ini(base, "[Renderer]\nturbo_limit=300\n\n[Shortcuts]\nk=v\n")
        self.assertEqual(out.count("turbo_limit"), 1); self.assertIn("turbo_limit=300", out); self.assertIn("foo=1", out)
        self.assertIn("[Shortcuts]\nk=v", out); self.assertIn("[Layout]\na=b", out)

    def test_azahar_ff_cli_merges_in_place_and_keeps_the_rest(self):
        import subprocess, tempfile
        f = tempfile.mktemp(suffix=".ini"); open(f, "w").write("[Core]\nuse_cpu_jit=true\n\n[Renderer]\nturbo_limit=500\nresolution_factor=1\n")
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(ml.__file__), "..", "eternalos-mode"), "azahar-ff", f, "--game", f],
                           capture_output=True, text=True, env=dict(os.environ, ETERNALOS_SOCK="/nonexistent"))
        t = open(f).read()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("use_cpu_jit=true", t); self.assertIn("resolution_factor=1", t); self.assertIn("turbo_limit=200", t); self.assertNotIn("turbo_limit=500", t)


class FakeCtl:
    """Records what the switcher asks the system to do."""
    def __init__(self, running=None, stop_ok=True):
        self.log = []; self.running = running; self.stop_ok = stop_ok
    def current_running(self): return self.running
    def stop(self, kind): self.log.append(("stop", kind)); self.running = None; return self.stop_ok
    def write_config(self, mode, game): self.log.append(("config", mode, game))
    def start(self, mode, game): self.log.append(("start", mode, game)); self.running = MODES["modes"][mode]["emulator"]
    def set_mode(self, mode): self.log.append(("mode", mode))
    def agent(self, on): self.log.append(("agent", on))


class Switch(unittest.TestCase):
    def test_3ds_to_ds(self):
        c = FakeCtl("azahar"); ml.switch("ds", MODES, c)
        self.assertEqual(c.log, [("stop", "azahar"), ("config", "ds", None), ("start", "ds", None), ("mode", "ds"), ("agent", True)])

    def test_ds_to_dsi_stops_melonds_first(self):
        c = FakeCtl("melonds"); ml.switch("dsi", MODES, c)
        self.assertEqual(c.log[0], ("stop", "melonds")); self.assertEqual(c.log[2], ("start", "dsi", None))

    def test_back_to_3ds_turns_agent_off_and_writes_no_config(self):
        c = FakeCtl("melonds"); ml.switch("3ds", MODES, c)
        self.assertEqual(c.log, [("agent", False), ("stop", "melonds"), ("start", "3ds", None), ("mode", "3ds")])

    def test_game_passed_through(self):
        c = FakeCtl(None); ml.switch("ds", MODES, c, game="/g/a.nds"); self.assertIn(("start", "ds", "/g/a.nds"), c.log)

    def test_game_rejected_for_3ds_and_wrong_type(self):
        with self.assertRaises(ml.SwitchError): ml.switch("3ds", MODES, FakeCtl(), game="/g/a.nds")
        with self.assertRaises(ml.SwitchError): ml.switch("3ds", MODES, FakeCtl(), game="/g/a.3ds")
        with self.assertRaises(ml.SwitchError): ml.switch("ds", MODES, FakeCtl(), game="/g/a.3dsx")

    def test_3ds_mode_runs_a_3dsx_homebrew_file(self):
        c = FakeCtl("azahar"); ml.switch("3ds", MODES, c, game="/g/Hello.3DSX")
        self.assertEqual(c.log, [("agent", False), ("stop", "azahar"), ("start", "3ds", "/g/Hello.3DSX"), ("mode", "3ds")])
        self.assertNotIn(("write_config", "3ds", "/g/Hello.3DSX"), c.log)

    def test_azahar_start_appends_the_game_file_to_its_launcher(self):
        import runtime
        seen = []
        real = runtime.Real.__new__(runtime.Real); real.modes = MODES
        old = runtime.swaymsg
        runtime.swaymsg = lambda *a: seen.append(a) or type("R", (), {"returncode": 0, "stderr": "", "stdout": ""})()
        try:
            real.start("3ds", "/g/it's here.3dsx"); real.start("3ds", None)
        finally:
            runtime.swaymsg = old
        self.assertEqual(seen[0][1], "/usr/local/bin/eternalos-azahar dual '/g/it'\"'\"'s here.3dsx'")
        self.assertEqual(seen[1][1], "/usr/local/bin/eternalos-azahar dual")

    def test_unknown_mode(self):
        with self.assertRaises(ml.SwitchError): ml.switch("gba", MODES, FakeCtl())

    def test_stop_failure_aborts_before_start(self):
        c = FakeCtl("melonds", stop_ok=False)
        with self.assertRaises(ml.SwitchError): ml.switch("ds", MODES, c)
        self.assertNotIn("start", [x[0] for x in c.log])

    def test_missing_files_refuse_before_stopping_anything(self):
        c = FakeCtl("azahar")
        with self.assertRaises(ml.SwitchError) as e: ml.switch("dsi", MODES, c, missing=lambda m: ["nand"])
        self.assertIn("nand", str(e.exception)); self.assertEqual(c.log, [])

    def test_restart_same_mode_is_a_restart(self):
        c = FakeCtl("melonds"); ml.switch("ds", MODES, c); self.assertEqual(c.log[0], ("stop", "melonds"))

class GameIdOf(unittest.TestCase):
    """modelib.game_id_of: the games-index id of the launched file (the overlay's per-game state folder); '' when unknown."""
    def setUp(self):
        import tempfile
        self.t = tempfile.TemporaryDirectory(); self.root = self.t.name
        os.makedirs(self.root + "/games/ds"); os.makedirs(self.root + "/state")
        open(self.root + "/games/ds/a.nds", "w").write("x"); open(self.root + "/games/ds/b.nds", "w").write("x")
        json.dump({"schema": 1, "games": {"aa11": {"id": "aa11", "system": "ds", "path": "ds/a.nds"},
                                          "bb22": {"id": "bb22", "system": "ds", "path": "ds/c.nds", "dupes": ["ds/b.nds"]}}},
                  open(self.root + "/state/games.json", "w"))
    def tearDown(self): self.t.cleanup()
    def test_found_by_path_and_by_dupe(self):
        self.assertEqual(ml.game_id_of(self.root, self.root + "/games/ds/a.nds"), "aa11")
        self.assertEqual(ml.game_id_of(self.root, self.root + "/games/ds/b.nds"), "bb22")
    def test_unknown_gives_empty(self):
        open(self.root + "/games/ds/new.nds", "w").write("x")
        for g in (None, "", self.root + "/games/ds/new.nds", "/etc/passwd", self.root + "/games/../state/games.json", self.root + "/games/ds/missing.nds"):
            self.assertEqual(ml.game_id_of(self.root, g), "", g)
    def test_bad_index_gives_empty(self):
        open(self.root + "/state/games.json", "w").write("{not json")
        self.assertEqual(ml.game_id_of(self.root, self.root + "/games/ds/a.nds"), "")
        os.unlink(self.root + "/state/games.json")
        self.assertEqual(ml.game_id_of(self.root, self.root + "/games/ds/a.nds"), "")
        json.dump({"schema": 1, "games": {"x": 5, "aa11": {"id": "aa11", "path": ["ds/a.nds"]}}}, open(self.root + "/state/games.json", "w"))
        self.assertEqual(ml.game_id_of(self.root, self.root + "/games/ds/a.nds"), "")
    def test_ids_that_are_not_safe_names_are_dropped(self):
        json.dump({"schema": 1, "games": {"../x": {"id": "../x", "path": "ds/a.nds"}}}, open(self.root + "/state/games.json", "w"))
        self.assertEqual(ml.game_id_of(self.root, self.root + "/games/ds/a.nds"), "")

class RunMode(unittest.TestCase):
    def test_run_mode_file_written_for_every_mode(self):
        import tempfile, runtime
        with tempfile.TemporaryDirectory() as d:
            runtime.RUN = d
            for m in ("3ds", "ds", "dsi", "3ds"):
                runtime.write_run_mode(m)
                self.assertEqual(open(os.path.join(d, "mode")).read(), m + "\n")




class AppletSettings(unittest.TestCase):
    """The settings the DS/DSi applets write reach melonDS's config (key names checked against the pinned melonDS, Config.cpp / Screen.h)."""
    def test_defaults_match_the_schema_defaults(self):
        c, _ = cfg("ds", {})
        self.assertFalse(c["Screen"]["Filter"]); self.assertEqual(c["Audio"]["Interpolation"], 3); self.assertEqual(c["Mic"]["InputType"], 1)
        w0 = c["Instance0"]["Window0"]
        self.assertEqual((w0["ScreenAspectTop"], w0["IntegerScaling"]), (0, False))

    def test_filter_and_sound_quality(self):
        c, _ = cfg("ds", dict(SET, **{"gfx.filter": "smooth", "audio.interp": "none"}))
        self.assertTrue(c["Screen"]["Filter"]); self.assertEqual(c["Audio"]["Interpolation"], 0)
        for name, n in (("linear", 1), ("cosine", 2), ("cubic", 3)):
            self.assertEqual(cfg("dsi", {"audio.interp": name})[0]["Audio"]["Interpolation"], n)

    def test_microphone_input(self):
        for v, n in (("device", 1), ("blow", 2), ("off", 0)):
            self.assertEqual(cfg("ds", {"audio.mic": True, "audio.mic.input": v})[0]["Mic"]["InputType"], n, v)
        self.assertEqual(cfg("ds", {"audio.mic": False, "audio.mic.input": "blow"})[0]["Mic"]["InputType"], 0)   # the master switch wins

    def test_screen_modes_per_window(self):
        c, _ = cfg("ds", {"screen.top.mode": "fill", "screen.bottom.mode": "fit", "screen.integer": True})
        i = c["Instance0"]
        self.assertEqual((i["Window0"]["ScreenAspectTop"], i["Window0"]["IntegerScaling"]), (3, False))   # melonDS aspect id 3 = window size; Fill ignores Integer scale
        self.assertEqual((i["Window1"]["ScreenAspectBot"], i["Window1"]["IntegerScaling"]), (0, True))
        c, _ = cfg("ds", {})
        self.assertEqual((c["Instance0"]["Window0"]["IntegerScaling"], c["Instance0"]["Window0"]["ScreenAspectTop"]), (False, 0))

    RGDS = {"top": {"w_px": 640, "h_px": 480, "w_mm": 81.28, "h_mm": 60.96}, "bottom": {"w_px": 640, "h_px": 480, "w_mm": 81.28, "h_mm": 60.96}}
    THOR = {"top": {"w_px": 1920, "h_px": 1080, "w_mm": 132.8, "h_mm": 74.7}, "bottom": {"w_px": 1240, "h_px": 1080, "w_mm": 74.7, "h_mm": 65.06}}
    M = {"screen.top.mode": "matched", "screen.bottom.mode": "matched"}

    def test_matched_sets_the_pictures_size_per_window(self):
        i = cfg("ds", self.M, panels=self.RGDS)[0]["Instance0"]
        for w in ("Window0", "Window1"):
            self.assertEqual((i[w]["MatchedW"], i[w]["MatchedH"]), (1.0, 1.0)); self.assertFalse(i[w]["IntegerScaling"])
        i = cfg("dsi", dict(self.M, **{"screen.integer": True}), panels=self.RGDS)[0]["Instance0"]
        self.assertEqual((i["Window0"]["MatchedW"], i["Window1"]["MatchedH"]), (0.8, 0.8))
        i = cfg("ds", self.M, panels=self.THOR)[0]["Instance0"]
        self.assertAlmostEqual(i["Window1"]["MatchedW"], 1.0, places=3)             # the bottom panel limits
        self.assertAlmostEqual(i["Window0"]["MatchedW"], 1085 / 1920, delta=0.005)  # the top picture is smaller than its panel

    def test_matched_without_panels_or_in_one_window_behaves_as_fit(self):
        for kw in ({}, {"panels": self.RGDS, "dual": False}):
            i = cfg("ds", dict(self.M, **{"screen.integer": True}), **kw)[0]["Instance0"]
            self.assertEqual((i["Window1"]["ScreenAspectBot"], i["Window1"]["IntegerScaling"], i["Window1"].get("MatchedW", 0)), (0, True, 0))

    def test_fit_and_fill_clear_the_matched_scale(self):
        i = cfg("ds", {"screen.top.mode": "fit", "screen.bottom.mode": "fill"}, panels=self.RGDS)[0]["Instance0"]
        self.assertEqual((i["Window0"]["MatchedW"], i["Window1"]["MatchedW"]), (0.0, 0.0))

    def test_applet_is_a_direct_boot(self):
        for m in ("ds", "dsi"):
            c, _ = cfg(m, game="/usr/share/eternalos/applets/eternalos-settings-%s.nds" % m)
            self.assertTrue(c["Emu"]["DirectBoot"], m)
        self.assertEqual(ml.applet_path(MODES, "dsi"), "/usr/share/eternalos/applets/eternalos-settings-dsi.nds")
        self.assertEqual(ml.applet_path(MODES, "ds", "/x"), "/x/eternalos-settings-ds.nds")
        with self.assertRaises(ml.SwitchError): ml.applet_path(MODES, "3ds")
        for m in ("ds", "dsi"): ml.check_game(m, MODES, ml.applet_path(MODES, m))   # a game file the mode accepts



class EmulationSpeed(unittest.TestCase):
    """RG DS perf round (docs/performance.md section 8): melonDS ran on its interpreter because the generated toml never set JIT.Enable (default false).
    The DSi Menu idles at 26 fps interpreted and 42 fps recompiled on the device; the other keys are melonDS' own JIT defaults, written out so a default change upstream cannot switch them."""
    JIT = {"Enable": True, "MaxBlockSize": 32, "BranchOptimisations": True, "LiteralOptimisations": True, "FastMemory": True}

    def test_the_recompiler_is_on_for_both_homes(self):
        for mode in ("ds", "dsi"):
            self.assertEqual(cfg(mode)[0]["JIT"], self.JIT, mode)

    def test_modes_json_can_switch_it_off(self):
        m = json.loads(json.dumps(MODES)); m["melonds"]["jit"] = False
        text, _ = ml.build_config("dsi", m, SET, storage="/storage")
        self.assertEqual(tomllib.loads(text)["JIT"]["Enable"], False)

if __name__ == "__main__":
    unittest.main()


class Onboarding(unittest.TestCase):
    """docs/native-onboarding.md: while the start home runs its own first-run, the guest's settings are the user's answers, not ours."""
    def test_override_is_off_while_the_home_onboards(self):
        full = dict(SET, **{"user.nickname": "Ada", "user.language": "fr"})
        for mode in ("ds", "dsi"):
            c, _ = cfg(mode, full); self.assertTrue(c["Instance0"]["Firmware"]["OverrideSettings"], mode)
            c, _ = cfg(mode, full, onboarding=True); self.assertFalse(c["Instance0"]["Firmware"]["OverrideSettings"], mode)
            self.assertNotIn("Username", c["Instance0"]["Firmware"])

    def test_theme_write_runs_after_the_stop_and_before_the_start(self):
        calls = []
        class Ctl(ml.Controller):
            def current_running(self): return "azahar"
            def stop(self, k): calls.append("stop"); return True
            def theme_sync(self): calls.append("theme")
            def write_config(self, m, g): calls.append("config")
            def start(self, m, g): calls.append("start")
            def set_mode(self, m): pass
            def agent(self, on): pass
        ml.switch("3ds", MODES, Ctl(), missing=[])
        self.assertEqual(calls, ["stop", "theme", "start"])

    def test_switch_reads_back_the_stopped_home_then_the_target_before_its_config(self):
        calls = []
        class Ctl(ml.Controller):
            def current_running(self): return "azahar"
            def stop(self, k): calls.append("stop"); return True
            def settings_sync(self, phase, mode=None): calls.append("sync %s %s" % (phase, mode))
            def prepare(self, m): calls.append("prepare")
            def write_config(self, m, g): calls.append("config")
            def start(self, m, g): calls.append("start")
            def set_mode(self, m): pass
            def agent(self, on): pass
        ml.switch("ds", MODES, Ctl(), missing=[])
        self.assertEqual(calls, ["stop", "sync stop None", "prepare", "sync start ds", "config", "start"])

    def test_a_failing_read_back_never_stops_a_switch(self):
        seen = []
        class Ctl(ml.Controller):
            def current_running(self): return None
            def settings_sync(self, phase, mode=None): seen.append(phase); raise OSError("sysbridge is down")
            def write_config(self, m, g): pass
            def start(self, m, g): pass
            def set_mode(self, m): pass
            def agent(self, on): pass
        ml.switch("ds", MODES, Ctl(), missing=[])
        self.assertEqual(seen, ["stop", "start"])

    def test_runtime_asks_sysbridge_for_the_right_home(self):
        import runtime, sbclient
        got = []
        old = sbclient.call
        sbclient.call = lambda cmd, **a: got.append((cmd, a))
        try:
            runtime.Real.settings_sync(object.__new__(runtime.Real), "stop")
            runtime.Real.settings_sync(object.__new__(runtime.Real), "start", "twilight")
            runtime.Real.settings_sync(object.__new__(runtime.Real), "start", "hb")
            runtime.Real.settings_sync(object.__new__(runtime.Real), "start", "retro")
            runtime.Real.settings_sync(object.__new__(runtime.Real), "start", "other")
        finally: sbclient.call = old
        self.assertEqual(got, [("homes.sync", {"phase": "stop", "timeout": 30}), ("homes.sync", {"phase": "start", "home": "dsi", "timeout": 30}),
                               ("homes.sync", {"phase": "start", "home": "3ds", "timeout": 30}),
                               ("homes.sync", {"phase": "start", "home": "other", "timeout": 30})])    # a mode with no settings of its own asks for nothing

    def test_switch_syncs_after_the_stop_and_arms_the_target(self):
        calls = []
        class Ctl(ml.Controller):
            def current_running(self): return "melonds"
            def stop(self, k): calls.append("stop"); return True
            def onboard_sync(self): calls.append("sync")
            def onboard_arm(self, m): calls.append("arm " + m); return True
            def prepare(self, m): calls.append("prepare")
            def write_config(self, m, g): calls.append("config %s" % self.onboarding)
            def start(self, m, g): calls.append("start")
            def set_mode(self, m): pass
            def agent(self, on): pass
        ml.switch("ds", MODES, Ctl(), missing=[])
        self.assertEqual(calls, ["stop", "sync", "prepare", "arm ds", "config True", "start"])
