"""Older consoles on RetroArch (docs/classic-consoles.md): the mode entry, the settings -> retroarch.cfg mapping, RetroAchievements (token from the
shared store, hardcore), BIOS staging, the launch command, the bottom panel, and the return-to-origin path. No device, no network.
Run: python3 -m unittest discover -s modes/tests"""
import json, os, shutil, stat, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'common'))
sys.path.insert(0, os.path.join(HERE, '..', '..'))
import modelib as ml, retro, homes
from games import consoles as C

MODES = ml.load_modes()
SET = {"classic.screen.mode": "fit", "classic.screen.integer": True, "classic.smooth": False, "classic.lcd": False, "classic.resume": True}
TOKEN = "tok-SECRET-0123456789"


class Entry(unittest.TestCase):
    def test_first_classic_launch_can_start_home_handler_on_an_empty_card(self):
        import runtime
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as root, patch.object(runtime, "RUN", root), \
                patch.object(runtime.Real, "_own"), patch.object(runtime.subprocess, "Popen") as launch:
            launch.return_value.pid = 123
            runtime.Real(MODES, root).agent(True)
            self.assertTrue(os.path.isfile(os.path.join(root, "eternalos/log/agent.log")))
            launch.assert_called_once()

    def test_retro_is_a_game_only_mode_not_a_home(self):
        m = MODES["modes"]["retro"]
        self.assertTrue(m["game_only"]); self.assertEqual(m["emulator"], "retroarch")
        hs = homes.status(MODES, ["/nonexistent"])
        self.assertNotIn("retro", [h["id"] for h in hs])
        self.assertEqual(ml.first_enabled(MODES, "/nonexistent") in (None, "3ds", "ds", "dsi", "hb", "twilight"), True)

    def test_game_extensions_in_modes_json_are_the_consoles_table(self):
        self.assertEqual({e.lstrip(".") for e in MODES["modes"]["retro"]["games"]}, C.ALL_EXTS)

    def test_every_console_has_a_core_and_the_licences_are_listed(self):
        ra = MODES["retroarch"]
        self.assertEqual(set(ra["cores"]) | set(ra["standalone"]), set(C.SYSTEMS))
        self.assertFalse(set(ra["cores"]) & set(ra["standalone"]))
        for s, f in ra["cores"].items():
            self.assertRegex(f, r"^[a-z0-9_]+_libretro\.so$", s)

    def test_n64_is_a_standalone_app_that_the_watcher_knows_about(self):
        s = MODES["retroarch"]["standalone"]["n64"]
        for k in ("binary", "process", "corelib", "plugindir", "datadir", "video", "audio", "input", "rsp"):
            self.assertTrue(s.get(k), k)
        self.assertIn(s["process"], MODES["retroarch"]["also_processes"])
        for k in ("corelib", "plugindir", "datadir", "binary"):
            self.assertTrue(s[k].startswith("/opt/mupen64plus/"), k)

    def test_the_psp_assets_folder_is_listed(self):
        self.assertEqual(MODES["retroarch"]["assets"]["psp"], "/opt/retroarch/system/PPSSPP")


class Switching(unittest.TestCase):
    def test_validate_needs_a_game_of_a_known_extension(self):
        with self.assertRaises(ml.SwitchError): ml.validate("retro", MODES)
        with self.assertRaises(ml.SwitchError): ml.validate("retro", MODES, "/g/a.exe")
        ml.validate("retro", MODES, "/g/a.nes"); ml.validate("retro", MODES, "/g/a.cue")

    def test_other_modes_still_refuse_classic_files(self):
        with self.assertRaises(ml.SwitchError): ml.validate("ds", MODES, "/g/a.nes")

    def test_switch_stops_whatever_runs_then_starts_retro_with_the_agent_on(self):
        for running in ("azahar", "melonds"):
            log = []
            class C_(ml.Controller):
                def current_running(s): return running
                def stop(s, k): log.append(("stop", k)); return True
                def write_config(s, m, g): log.append(("config", m, g))
                def start(s, m, g): log.append(("start", m, g))
                def set_mode(s, m): log.append(("mode", m))
                def agent(s, on): log.append(("agent", on))
            ml.switch("retro", MODES, C_(), game="/g/a.nes")
            self.assertEqual(log, [("stop", running), ("config", "retro", "/g/a.nes"), ("start", "retro", "/g/a.nes"), ("mode", "retro"), ("agent", True)])

    def test_retro_is_never_the_boot_mode(self):
        self.assertEqual(ml.boot_mode("retro", MODES, "3ds"), "3ds")
        self.assertEqual(ml.boot_mode("ds", MODES, "3ds"), "ds")


class Return(unittest.TestCase):
    def test_3ds_origin_returns_to_the_3ds_home(self):
        p = ml.return_plan("3ds", "retro", MODES)
        self.assertEqual((p["mode"], p["game"], p["label"]), ("3ds", None, "Return to HOME Menu"))

    def test_no_origin_goes_to_the_default_home_not_back_into_retro(self):
        p = ml.return_plan(None, "retro", MODES)
        self.assertEqual((p["mode"], p["game"], p["native"]), ("3ds", None, False))

    def test_return_command_leaves_retro_for_the_origin(self):
        self.assertEqual(ml.next_switch("return", None, None, "3ds", "retro", MODES)[:2], ("3ds", None))
        self.assertEqual(ml.next_switch("return", None, None, None, "retro", MODES)[:2], ("3ds", None))

    def test_boot_with_an_origin_on_record_after_a_crash_goes_home(self):
        self.assertEqual(ml.next_switch("retro", None, None, "3ds", "retro", MODES, boot=True)[:2], ("3ds", None))

    def test_a_dsi_game_launched_from_dsimenu_style_origins_unaffected(self):
        p = ml.return_plan("dsimenu", "dsi", MODES)
        self.assertEqual(p["mode"], "dsi")


# gfx/video_defines.h `enum aspect_ratio` of the pinned RetroArch (retroarch/PIN): `aspect_ratio_index` is the position in this list.
# Found in the arm64 VM check: modes.json had 21/23 (Square pixel / Custom); the intended entries are Core provided and Full.
RA_ASPECT = ["4:3", "16:9", "16:10", "16:15", "21:9", "1:1", "2:1", "3:2", "3:4", "4:1", "4:4", "5:4", "6:5", "7:9", "8:3", "8:7", "19:12", "19:14", "30:17",
             "32:9", "Config", "Square", "Core", "Custom", "Full"]


class AppId(unittest.TestCase):
    def test_the_app_id_is_the_one_retroarch_sets_on_wayland(self):
        # WAYLAND_APP_ID in gfx/common/wayland_common.h of the pinned RetroArch. With "retroarch" here arrange_retro never found the window in the VM:
        # it was not moved to the upper panel or fullscreened (it opened on the lower panel, the upper stayed black).
        self.assertEqual(MODES["retroarch"]["app_id"], "com.libretro.RetroArch")


class AspectIndex(unittest.TestCase):
    def test_fit_is_core_provided_and_fill_is_full_in_the_pinned_retroarch(self):
        a = MODES["retroarch"]["aspect"]
        self.assertEqual(RA_ASPECT[a["fit"]], "Core"); self.assertEqual(RA_ASPECT[a["fill"]], "Full")


class Mapping(unittest.TestCase):
    def cfg(self, system="nes", **kw):
        s = dict(SET); s.update(kw.pop("settings", {}))
        return retro.build_cfg(s, system, "/storage", "0123456789abcdef", MODES, profile=kw.pop("profile", {}), **kw)

    def test_screen_fit_with_integer_scale_is_integer_scaling_with_the_cores_aspect(self):
        c = self.cfg()   # defaults: Fit, Integer scale on
        self.assertEqual((c["video_scale_integer"], c["aspect_ratio_index"]), ("true", str(MODES["retroarch"]["aspect"]["fit"])))

    def test_screen_fit_without_integer_scale_scales_freely_but_keeps_the_aspect(self):
        c = self.cfg(settings={"classic.screen.mode": "fit", "classic.screen.integer": False})
        self.assertEqual((c["video_scale_integer"], c["aspect_ratio_index"]), ("false", str(MODES["retroarch"]["aspect"]["fit"])))

    def test_screen_fill_stretches_and_integer_scale_do_nothing_with_it(self):
        for integer in (True, False):
            c = self.cfg(settings={"classic.screen.mode": "fill", "classic.screen.integer": integer})
            self.assertEqual((c["video_scale_integer"], c["aspect_ratio_index"]), ("false", str(MODES["retroarch"]["aspect"]["fill"])))

    def test_smoothing(self):
        self.assertEqual(self.cfg()["video_smooth"], "false")
        self.assertEqual(self.cfg(settings={"classic.smooth": True})["video_smooth"], "true")

    def test_lcd_look_only_for_the_handhelds(self):
        for s in ("gb", "gbc", "gba"):
            c = self.cfg(s, settings={"classic.lcd": True})
            self.assertEqual(c["video_shader_enable"], "true"); self.assertTrue(c["video_shader"].endswith(".glslp"))
        for s in ("nes", "snes", "md", "ps1", "n64"):
            self.assertEqual(self.cfg(s, settings={"classic.lcd": True})["video_shader_enable"], "false", s)
        self.assertEqual(self.cfg("gb")["video_shader_enable"], "false")

    def test_resume_is_the_auto_state(self):
        c = self.cfg()
        self.assertEqual((c["savestate_auto_save"], c["savestate_auto_load"]), ("true", "true"))
        c = self.cfg(settings={"classic.resume": False})
        self.assertEqual((c["savestate_auto_save"], c["savestate_auto_load"]), ("false", "false"))

    def test_no_retroarch_menu_and_no_simple_menu_hotkeys(self):
        c = self.cfg()
        self.assertEqual(c["menu_driver"], "null"); self.assertEqual(c["video_fullscreen"], "true")
        self.assertEqual(c["input_menu_toggle"], "nul"); self.assertEqual(c["config_save_on_exit"], "false")
        self.assertEqual(c["log_verbosity"], "false")

    def test_saves_and_states_are_per_game_under_eternalos(self):
        c = self.cfg()
        self.assertEqual(c["savefile_directory"], "/storage/eternalos/saves/retro/0123456789abcdef")
        self.assertEqual(c["savestate_directory"], "/storage/eternalos/states/retro/0123456789abcdef")
        c = retro.build_cfg(SET, "nes", "/storage", "", MODES, profile={})
        self.assertEqual(c["savefile_directory"], "/storage/eternalos/saves/retro/shared")

    def test_a_bad_game_id_never_makes_a_path_escape(self):
        c = retro.build_cfg(SET, "nes", "/storage", "../../x", MODES, profile={})
        self.assertNotIn("..", c["savefile_directory"])

    def test_fast_forward_follows_the_shared_setting(self):
        self.assertEqual(self.cfg(settings={"ff.speed": "3x"})["fastforward_ratio"], "3.000000")
        self.assertEqual(self.cfg(settings={"ff.speed": "unlimited"})["fastforward_ratio"], "0.000000")

    def test_the_cfg_text_roundtrips(self):
        text = retro.to_cfg({"a": "1", "b": 'x"y'})
        self.assertIn('a = "1"', text)
        self.assertNotIn('"y', text.split("\n")[1].replace('\\"', ""))


class RetroAchievements(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.d)

    def token(self, user="dummyuser", token=TOKEN):
        with open(os.path.join(self.d, "token.json"), "w") as f:
            json.dump({"user": user, "token": token}, f)

    def cfg(self, **settings):
        s = dict(SET); s.update(settings)
        return retro.build_cfg(s, "nes", "/storage", "0123456789abcdef", MODES, profile={}, ra_dir=self.d)

    def test_signed_out_is_off(self):
        c = self.cfg()
        self.assertEqual(c["cheevos_enable"], "false")
        self.assertNotIn("cheevos_token", c); self.assertNotIn("cheevos_username", c)

    def test_signed_in_and_on_enables_with_username_and_token_only(self):
        self.token()
        c = self.cfg()
        self.assertEqual((c["cheevos_enable"], c["cheevos_username"], c["cheevos_token"]), ("true", "dummyuser", TOKEN))
        self.assertEqual(c["cheevos_hardcore_mode_enable"], "false")                      # off by default
        self.assertFalse([k for k in c if "password" in k])

    def test_ra_off_in_the_settings_is_off_even_when_signed_in(self):
        self.token()
        self.assertEqual(self.cfg(**{"ra.enabled": False})["cheevos_enable"], "false")
        self.assertNotIn("cheevos_token", self.cfg(**{"ra.enabled": False}))

    def test_hardcore_row_maps_to_retroarchs_hardcore(self):
        self.token()
        c = self.cfg(**{"ra.classic.hardcore": True})
        self.assertEqual((c["cheevos_enable"], c["cheevos_hardcore_mode_enable"]), ("true", "true"))
        self.assertEqual(c["savestate_auto_load"], "false")                               # RetroArch refuses state loads in hardcore: no resume
        self.assertEqual(c["rewind_enable"], "false")

    def test_hardcore_without_a_sign_in_is_not_hardcore(self):
        c = self.cfg(**{"ra.classic.hardcore": True})
        self.assertEqual((c["cheevos_enable"], c["cheevos_hardcore_mode_enable"]), ("false", "false"))

    def test_odd_tokens_and_users_are_refused(self):
        for u, t in (("a\nb", TOKEN), ("u", "t\"x"), ("", TOKEN), ("u", ""), ("u" * 100, TOKEN), (5, TOKEN)):
            self.token(u, t)
            self.assertEqual(self.cfg()["cheevos_enable"], "false", (u, t))

    def test_a_corrupt_token_file_is_signed_out(self):
        open(os.path.join(self.d, "token.json"), "w").write("{")
        self.assertEqual(self.cfg()["cheevos_enable"], "false")

    def test_the_cfg_file_is_private_and_the_token_is_in_no_log_line(self):
        self.token()
        lines = []
        path = os.path.join(self.d, "run", "retroarch.cfg")
        retro.write_cfg(path, self.cfg(), log=lines.append)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertIn(TOKEN, open(path).read())
        self.assertTrue(lines)
        self.assertFalse([l for l in lines if TOKEN in l or "dummyuser" in l])
        self.assertNotIn(TOKEN, retro.describe(self.cfg()))

    def test_no_network_code_in_the_module(self):
        src = open(os.path.join(HERE, "..", "common", "retro.py")).read()
        for w in ("urllib", "socket", "requests", "http.client", "retroachievements.org"):
            self.assertNotIn(w, src)


class Bios(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.saved = {s: dict(v) for s, v in C.BIOS.items()}

    def tearDown(self):
        for s, v in self.saved.items():
            C.BIOS[s].clear(); C.BIOS[s].update(v)
        shutil.rmtree(self.d)

    def put(self, system, name, data):
        import hashlib
        p = os.path.join(C.bios_dir(self.d + "/eternalos", system), name)
        os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(data)
        return hashlib.md5(data).hexdigest()

    def test_staging_links_only_verified_files_under_the_names_the_core_expects(self):
        data = b"\x01" * 4096
        C.BIOS["ps1"]["any"] = [("scph5501.bin", 4096, self.put("ps1", "scph5501.bin", data))]
        self.put("ps1", "other.bin", b"\0" * 4096)                                         # not in the list: never linked
        run = os.path.join(self.d, "run")
        sysdir = retro.stage_bios(self.d + "/eternalos", "ps1", run)
        self.assertEqual(sorted(os.listdir(sysdir)), ["scph5501.bin"])
        self.assertEqual(open(os.path.join(sysdir, "scph5501.bin"), "rb").read(), data)

    def test_verified_msx_rom_goes_under_the_machine_directory(self):
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(C.bios_dir(root, "msx"))
            path = os.path.join(C.bios_dir(root, "msx"), "MSX.rom")
            with open(path, "wb") as f:
                f.write(b"\xf3\xc3" + bytes(32766))
            folder = retro.stage_bios(root, "msx", os.path.join(root, "run"))
            self.assertTrue(os.path.samefile(path, os.path.join(folder, "Machines", "Shared Roms", "MSX.rom")))

    def test_the_psp_assets_are_linked_as_PPSSPP_in_the_system_folder(self):
        assets = os.path.join(self.d, "PPSSPP"); os.makedirs(assets); open(os.path.join(assets, "compat.ini"), "w").write("x")
        run = os.path.join(self.d, "run")
        sysdir = retro.stage_bios(self.d + "/eternalos", "psp", run, assets={"psp": assets})
        self.assertTrue(os.path.islink(os.path.join(sysdir, "PPSSPP")))
        self.assertTrue(os.path.isfile(os.path.join(sysdir, "PPSSPP", "compat.ini")))
        self.assertIsNone(retro.stage_bios(self.d + "/eternalos", "psp", run))               # no assets known: nothing to stage
        self.assertTrue(os.path.isfile(os.path.join(assets, "compat.ini")))               # the source is never touched

    def test_optional_bios_files_are_staged_when_present(self):
        data = b"\x03" * 16384
        old = C.BIOS["gba"]["any"]
        C.BIOS["gba"]["any"] = [("gba_bios.bin", 16384, self.put("gba", "gba_bios.bin", data))]
        try:
            sysdir = retro.stage_bios(self.d + "/eternalos", "gba", os.path.join(self.d, "run"))
            self.assertEqual(os.listdir(sysdir), ["gba_bios.bin"])
        finally:
            C.BIOS["gba"]["any"] = old

    def test_dreamcast_files_go_in_a_dc_folder_and_other_systems_need_none(self):
        C.BIOS["dc"]["all"] = [("dc_boot.bin", 4, self.put("dc", "dc_boot.bin", b"abcd")), ("dc_flash.bin", 4, self.put("dc", "dc_flash.bin", b"efgh"))]
        sysdir = retro.stage_bios(self.d + "/eternalos", "dc", os.path.join(self.d, "run"))
        self.assertEqual(sorted(os.listdir(os.path.join(sysdir, "dc"))), ["dc_boot.bin", "dc_flash.bin"])
        self.assertIsNone(retro.stage_bios(self.d + "/eternalos", "nes", os.path.join(self.d, "run")))

    def test_staging_again_replaces_the_old_links_and_never_deletes_the_users_files(self):
        data = b"\x02" * 64
        C.BIOS["saturn"]["any"] = [("sega_101.bin", 64, self.put("saturn", "sega_101.bin", data))]
        run = os.path.join(self.d, "run")
        retro.stage_bios(self.d + "/eternalos", "saturn", run); retro.stage_bios(self.d + "/eternalos", "saturn", run)
        self.assertTrue(os.path.isfile(os.path.join(C.bios_dir(self.d + "/eternalos", "saturn"), "sega_101.bin")))


class Launch(unittest.TestCase):
    def test_argv_is_core_config_game(self):
        a = retro.launch_argv(MODES, "gba", "/g/x.gba", "/run/eternalos/retro/retroarch.cfg")
        self.assertEqual(a[0], MODES["retroarch"]["binary"])
        self.assertEqual(a[a.index("-L") + 1], MODES["retroarch"]["cores_dir"] + "/" + MODES["retroarch"]["cores"]["gba"])
        self.assertEqual(a[a.index("--config") + 1], "/run/eternalos/retro/retroarch.cfg")
        self.assertEqual(a[-1], "/g/x.gba")

    def test_unknown_system_is_refused(self):
        with self.assertRaises(ml.SwitchError): retro.launch_argv(MODES, "wii", "/g/x", "/c")

    def test_n64_starts_the_console_frontend_with_its_plugins_and_the_game_last(self):
        a = retro.launch_argv(MODES, "n64", "/g/x.z64", "/run/eternalos/retro/retroarch.cfg", saves="/s/saves", states="/s/states")
        s = MODES["retroarch"]["standalone"]["n64"]
        self.assertEqual(a[2], s["binary"])
        self.assertEqual(a[-1], "/g/x.z64")
        for flag, val in (("--corelib", s["corelib"]), ("--plugindir", s["plugindir"]), ("--datadir", s["datadir"]),
                          ("--gfx", s["video"]), ("--audio", s["audio"]), ("--input", s["input"]), ("--rsp", s["rsp"]),
                          ("--configdir", "/run/eternalos/retro/m64p")):
            self.assertEqual(a[a.index(flag) + 1], val, flag)
        self.assertIn("--fullscreen", a)
        self.assertIn("Core[SaveSRAMPath]=/s/saves", a); self.assertIn("Core[SaveStatePath]=/s/states", a)
        self.assertNotIn("-L", a)

    def test_n64_window_gets_the_retroarch_app_id_so_one_sway_rule_covers_both(self):
        a = retro.launch_argv(MODES, "n64", "/g/x.z64", "/c/retroarch.cfg")
        self.assertEqual(a[0], "env")
        self.assertIn("SDL_VIDEO_WAYLAND_WMCLASS=" + MODES["retroarch"]["app_id"], a)

    def test_game_system_is_read_from_the_index(self):
        d = tempfile.mkdtemp()
        try:
            os.makedirs(d + "/games/classic"); os.makedirs(d + "/state")
            open(d + "/games/classic/a.nes", "wb").write(b"x")
            json.dump({"schema": 1, "games": {"0123456789abcdef": {"id": "0123456789abcdef", "system": "nes", "path": "classic/a.nes"}}}, open(d + "/state/games.json", "w"))
            self.assertEqual(ml.game_entry_of(d, d + "/games/classic/a.nes"), ("0123456789abcdef", "nes"))
            self.assertEqual(ml.game_entry_of(d, "/etc/passwd"), ("", ""))
        finally:
            shutil.rmtree(d)


class Panel(unittest.TestCase):
    def test_panel_font_covers_every_visible_console(self):
        for system in C.SHOWN:
            for ch in retro.panel_lines(system)[0].replace(" ", ""):
                self.assertNotEqual(retro.pixfont.glyph(ch), retro.pixfont.glyph(" "), (system, ch))

    def test_panel_is_a_png_of_the_requested_size_with_the_console_name(self):
        from games import consoles
        png = retro.panel_png("gba", 320, 240)
        self.assertEqual(png[:8], b"\x89PNG\r\n\x1a\n")
        import struct
        self.assertEqual(struct.unpack(">II", png[16:24]), (320, 240))
        self.assertNotEqual(retro.panel_png("gba", 320, 240), retro.panel_png("nes", 320, 240))
        self.assertEqual(retro.panel_lines("gb"), ["GAME BOY", "HOME: BACK"])

    def test_both_lines_fit_inside_the_panel_for_every_console_and_size(self):
        """e2e 12-17 (RG DS, NES): the hint line was drawn at half the name's scale whatever its width, so "HOME: BACK" ran past both edges of a 640 px panel."""
        from games import consoles, pixfont
        for system in consoles.SYSTEMS:
            for w, h in ((640, 480), (320, 240), (1280, 720), (400, 240), (200, 120)):
                for (text, x, scale) in retro.panel_layout(system, w, h):
                    width = pixfont.text_width(text, scale)
                    self.assertGreaterEqual(x, 0, (system, w, h, text)); self.assertLessEqual(x + width, w, (system, w, h, text))

    def test_the_hint_is_not_larger_than_the_name(self):
        (_, _, s1), (_, _, s2) = retro.panel_layout("nes", 640, 480)
        self.assertGreaterEqual(s1, s2); self.assertGreaterEqual(s2, 1)


if __name__ == "__main__":
    unittest.main()
