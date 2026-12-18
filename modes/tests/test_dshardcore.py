"""DS/DSi hardcore through RetroArch + the approved melonDS DS core (docs/ra-hardcore.md option a, docs/retroachievements.md "Hardcore"): which emulator a launch
uses, the retroarch.cfg and core options we generate, the staged system folder, the one-save-per-game bridge, the two-screen window, and the side paths that
must stay shut while a hardcore session runs. No device, no network, no RetroAchievements: the token is a fixture.
Run: python3 -m unittest discover -s modes/tests -p 'test_dshardcore.py'"""
import json, os, shutil, stat, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 'common'))
sys.path.insert(0, os.path.join(HERE, '..', '..'))
import modelib as ml, retro, dshardcore as dh

MODES = ml.load_modes()
TOKEN = "tok-SECRET-0123456789"
PASSWORD = "hunter2-PASSWORD-9876"
ON = {"ra.hardcore": True, "ra.enabled": True}
FILES = {"bios9": b"9" * 16, "bios7": b"7" * 16, "firmware": b"F" * 16, "bios9i": b"I9", "bios7i": b"I7", "nand": b"NAND-ORIGINAL"}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.storage = self.d + "/storage"; self.ra = self.storage + "/eternalos/ra"; self.run = self.d + "/run"
        os.makedirs(self.ra); os.makedirs(self.run)
        self.flag = ml.RA_HARDCORE_ALLOWED
        ml.RA_HARDCORE_ALLOWED = True

    def tearDown(self):
        ml.RA_HARDCORE_ALLOWED = self.flag
        shutil.rmtree(self.d, ignore_errors=True)

    def sign_in(self, user="alice", token=TOKEN):
        # a password beside the token in the file (RetroArch's own file never has one): the config must not copy it
        with open(self.ra + "/token.json", "w") as f: json.dump({"user": user, "token": token, "password": PASSWORD}, f)

    def put_files(self, mode):
        """The user's own system files and the work copies, as modelib.file_path / workcopy_path name them."""
        m = MODES["modes"][mode]
        for role in m["files"]:
            p = ml.file_path(self.storage, m, role); os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, "wb").write(FILES[role])
        for key in ("workcopy", "fwcopy"):
            if m.get(key):
                p = f"{self.storage}/eternalos/{m[key]}"; os.makedirs(os.path.dirname(p), exist_ok=True)
                open(p, "wb").write(b"WORK-" + key.encode())


class Decision(Base):
    def go(self, mode="ds", game="/g/a.nds", settings=ON, **kw):
        return dh.engine_for(mode, game, MODES, settings, self.ra, **kw)

    def test_signed_in_hardcore_ds_and_dsi_games_go_to_retroarch(self):
        self.sign_in()
        self.assertEqual(self.go("ds", "/g/a.nds"), "retroarch")
        self.assertEqual(self.go("dsi", "/g/a.dsi"), "retroarch")
        self.assertEqual(self.go("dsi", "/g/a.srl"), "retroarch")

    def test_every_other_case_stays_on_the_patched_melonds(self):
        self.sign_in()
        self.assertEqual(self.go(settings={}), "melonds")                                 # hardcore off (default)
        self.assertEqual(self.go(settings={"ra.hardcore": True, "ra.enabled": False}), "melonds")   # achievements off
        self.assertEqual(self.go(settings={"ra.hardcore": "yes"}), "melonds")             # junk is not True
        self.assertEqual(self.go(settings={"ra.classic.hardcore": True}), "melonds")      # the classic key is another row
        self.assertEqual(self.go(game=None), "melonds")                                   # the firmware menu / DSi Menu: no game named at launch
        self.assertEqual(self.go(game="/g/a.gba"), "melonds")                             # not a DS file (validate refuses it anyway)

    def test_signed_out_or_a_broken_token_is_softcore_on_melonds(self):
        self.assertEqual(self.go(), "melonds")                                            # no token file
        self.sign_in(token="bad token with spaces"); self.assertEqual(self.go(), "melonds")
        open(self.ra + "/token.json", "w").write("{not json"); self.assertEqual(self.go(), "melonds")

    def test_the_flag_is_on_and_mirrors_the_schema(self):
        sys.path.insert(0, os.path.join(HERE, '..', '..', 'sysbridge'))
        import schema
        self.assertIs(self.flag, True); self.assertIs(schema.RA_HARDCORE_ALLOWED, self.flag)

    def test_flag_off_means_no_hardcore_even_with_everything_set(self):
        self.sign_in(); ml.RA_HARDCORE_ALLOWED = False
        self.assertEqual(self.go(), "melonds")

    def test_the_games_cart_the_applets_and_twilight_are_homes_not_games(self):
        self.sign_in()
        ap = self.d + "/applets"
        for g in (f"{ap}/eternalos-games-ds.nds", f"{ap}/eternalos-games-dsi.nds", f"{ap}/eternalos-settings-ds.nds", f"{ap}/eternalos-settings-dsi.nds"):
            self.assertEqual(self.go("ds" if g.endswith("ds.nds") else "dsi", g, applets_dir=ap), "melonds", g)
        self.assertEqual(self.go("twilight", None), "melonds")
        self.assertEqual(self.go("twilight", "/g/a.nds"), "melonds")

    def test_other_modes_keep_their_own_emulator(self):
        self.sign_in()
        self.assertEqual(self.go("3ds", "/g/a.3dsx"), "azahar")
        self.assertEqual(self.go("hb", None), "azahar")
        self.assertEqual(self.go("retro", "/g/a.nes"), "retroarch")                       # already RetroArch, its own (classic) hardcore row

    def test_controller_default_engine_is_the_modes_emulator(self):
        self.assertEqual(ml.Controller().engine("ds", "/g/a.nds"), "melonds")
        self.assertEqual(ml.Controller().engine("3ds", None), "azahar")

    def test_switch_runs_a_hardcore_ds_game_as_retroarch_with_the_workcopy_prepared(self):
        log = []
        class C_(ml.Controller):
            def current_running(s): return "melonds"
            def engine(s, mode, game): return "retroarch"
            def stop(s, k): log.append(("stop", k)); return True
            def prepare(s, m): log.append(("prepare", m))
            def write_config(s, m, g): log.append(("config", m, g))
            def start(s, m, g): log.append(("start", m, g))
            def set_mode(s, m): log.append(("mode", m))
            def agent(s, on): log.append(("agent", on))
        ml.switch("dsi", MODES, C_(), game="/g/a.nds")
        self.assertEqual(log, [("stop", "melonds"), ("prepare", "dsi"), ("config", "dsi", "/g/a.nds"), ("start", "dsi", "/g/a.nds"), ("mode", "dsi"), ("agent", True)])

    def test_switch_never_runs_the_firmware_menu_path_for_a_retroarch_ds_game(self):
        calls = []
        class C_(ml.Controller):
            def current_running(s): return None
            def engine(s, mode, game): return "retroarch"
            def music_sync(s): calls.append("music")
            def boot_game(s, m): calls.append("boot")
            def write_config(s, m, g): pass
            def start(s, m, g): pass
            def set_mode(s, m): pass
            def agent(s, on): pass
        ml.switch("dsi", MODES, C_(), game="/g/a.nds")
        self.assertEqual(calls, [])           # SD folder music sync and TWiLight's boot file are melonDS things


class ModelibEnv(Base):
    def test_the_patched_melonds_stays_softcore_even_with_the_flag_on(self):
        for mode in ("ds", "dsi"):
            _, env = ml.build_config(mode, MODES, {"ra.hardcore": True}, storage=self.storage)
            self.assertEqual((env["ETERNALOS_RA_HARDCORE"], env["ETERNALOS_RA_HARDCORE_ALLOWED"]), ("0", "0"), mode)   # hardcore runs in the RetroArch core only


class Config(Base):
    def cfg(self, mode="ds", settings=None, game="/g/a.nds", **kw):
        s = dict(ON, **(settings or {}))
        return dh.build_cfg(s, mode, self.storage, game, MODES, ra_dir=self.ra, system_dir=self.run + "/sys", stage_dir=self.run + "/saves", run=self.run, sysfs=self.d + "/nosys", **kw)

    def test_hardcore_on_with_the_token_and_never_the_password(self):
        self.sign_in()
        c = self.cfg()
        self.assertEqual((c["cheevos_enable"], c["cheevos_hardcore_mode_enable"]), ("true", "true"))
        self.assertEqual((c["cheevos_username"], c["cheevos_token"]), ("alice", TOKEN))
        self.assertFalse([k for k in c if "password" in k])
        self.assertNotIn(PASSWORD, " ".join(map(str, c.values())))    # (was the substring "pw": a random temp dir name like tmpw94 contains it)

    def test_leaderboards_and_rich_presence_stay_on_in_hardcore(self):
        self.sign_in(); c = self.cfg()
        self.assertEqual((c["cheevos_leaderboards_enable"], c["cheevos_richpresence_enable"]), ("true", "true"))

    def test_no_side_door_into_retroarch(self):
        self.sign_in(); c = self.cfg()
        for k in ("network_cmd_enable", "stdin_cmd_enable", "rewind_enable", "savestate_auto_load", "savestate_auto_save", "menu_enable_widgets"): self.assertEqual(c[k], "false", k)
        self.assertEqual(c["menu_driver"], "null")
        for k in ("input_load_state", "input_save_state", "input_rewind", "input_slowmotion", "input_slowmotion_hold", "input_frame_advance", "input_cheat_toggle",
                  "input_cheat_index_plus", "input_cheat_index_minus", "input_state_slot_increase", "input_state_slot_decrease", "input_menu_toggle", "input_exit_emulator"):
            self.assertEqual(c[k], "nul", k)

    def test_the_ra_osd_can_draw_and_the_core_options_dir_is_found(self):
        self.sign_in(); c = self.cfg()
        self.assertEqual(c["video_font_enable"], "true")                      # RA's own hardcore indicator and unlock popups are OSD text
        self.assertTrue(c["rgui_config_directory"].endswith("/retroarch/config"))   # where write_opts puts "melonDS DS/melonDS DS.opt"

    def test_fast_forward_stays_available(self):
        self.sign_in(); c = self.cfg(settings={"ff.speed": "3x"})
        self.assertEqual(c["fastforward_ratio"], "3.000000")

    def test_the_log_summary_hides_the_token_and_the_user(self):
        self.sign_in()
        self.assertNotIn(TOKEN, retro.describe(self.cfg())); self.assertNotIn("alice", retro.describe(self.cfg()))

    def test_screen_fit_fill_and_integer_follow_the_ds_settings(self):
        self.sign_in()
        fit = self.cfg(settings={"screen.top.mode": "fit", "screen.bottom.mode": "fit", "screen.integer": True})
        self.assertEqual((fit["aspect_ratio_index"], fit["video_scale_integer"]), (str(MODES["retroarch"]["aspect"]["fit"]), "true"))
        fill = self.cfg(settings={"screen.top.mode": "fill", "screen.bottom.mode": "fill", "screen.integer": True})
        self.assertEqual((fill["aspect_ratio_index"], fill["video_scale_integer"]), (str(MODES["retroarch"]["aspect"]["fill"]), "false"))   # integer is for Fit only
        mixed = self.cfg(settings={"screen.top.mode": "fill", "screen.bottom.mode": "fit"})
        self.assertEqual(mixed["aspect_ratio_index"], str(MODES["retroarch"]["aspect"]["fit"]))   # one window cannot stretch half of itself: Fit
        self.assertEqual(self.cfg(settings={})["video_scale_integer"], "false")                 # screen.integer default is off (schema)

    def test_the_pad_comes_from_padmap_and_the_keyboard_keys_are_ours(self):
        self.sign_in()
        c = self.cfg()
        self.assertEqual(c["input_player1_a"], "x"); self.assertEqual(c["input_player1_start"], "enter")      # modes.json input.keyboard (Qt codes -> RA names)
        prof = {"inputs": {"gamepad": True}}
        c = self.cfg(profile=prof)
        self.assertEqual(c["input_joypad_driver"], "sdl2"); self.assertIn("input_player1_a_btn", c)

    def test_paths_are_the_stage_and_the_run_dir_never_the_card_saves(self):
        self.sign_in(); c = self.cfg()
        self.assertEqual(c["savefile_directory"], self.run + "/saves")
        self.assertEqual(c["system_directory"], self.run + "/sys")
        self.assertTrue(c["savestate_directory"].startswith(self.run))
        self.assertEqual(c["cache_directory"], self.run + "/retro-cache")
        self.assertEqual(c["libretro_directory"], MODES["retroarch"]["cores_dir"])

    def test_cfg_is_written_0600_and_only_the_count_is_logged(self):
        self.sign_in(); logged = []
        p = self.run + "/retroarch.cfg"; retro.write_cfg(p, self.cfg(), log=logged.append)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        self.assertNotIn(TOKEN, "".join(logged)); self.assertNotIn("alice", "".join(logged))


class CoreOptions(Base):
    def opts(self, mode="ds", settings=None, **kw): return dh.core_options(mode, MODES, dict(ON, **(settings or {})), **kw)

    def test_direct_boot_native_files_software_renderer(self):
        o = self.opts()
        self.assertEqual((o["melonds_boot_mode"], o["melonds_sysfile_mode"], o["melonds_render_mode"], o["melonds_jit_enable"]), ("direct", "native", "software", "disabled"))
        self.assertEqual(o["melonds_console_mode"], "ds"); self.assertEqual(self.opts("dsi")["melonds_console_mode"], "dsi")

    def test_two_screens_top_over_bottom_swap_flips_them(self):
        o = self.opts()
        self.assertEqual((o["melonds_number_of_screen_layouts"], o["melonds_screen_layout1"], o["melonds_screen_gap"]), ("1", "top-bottom", "0"))
        self.assertEqual(self.opts(settings={"screen.swap": True})["melonds_screen_layout1"], "bottom-top")
        # panels side by side (the arm64 VM, 2 x 640x480): the two screens go left and right so each fills one panel (512x192 in 1280x480 is the same shape)
        self.assertEqual(self.opts(wide=True)["melonds_screen_layout1"], "left-right")
        self.assertEqual(self.opts(settings={"screen.swap": True}, wide=True)["melonds_screen_layout1"], "right-left")

    def test_audio_and_mic_follow_the_applet_settings(self):
        self.assertEqual(self.opts(settings={"audio.mic": False})["melonds_mic_input"], "silence")
        self.assertEqual(self.opts(settings={"audio.mic.input": "blow"})["melonds_mic_input"], "blow")
        self.assertEqual(self.opts(settings={"audio.mic.input": "device"})["melonds_mic_input"], "microphone")
        self.assertEqual(self.opts(settings={"audio.interp": "none"})["melonds_audio_interpolation"], "disabled")
        self.assertEqual(self.opts(settings={"audio.interp": "cubic"})["melonds_audio_interpolation"], "cubic")

    def test_clock_follows_the_host_and_the_dsi_sd_card_is_off(self):
        o = self.opts("dsi")
        self.assertEqual(o["melonds_sync_time_mode"], "sync"); self.assertEqual(o["melonds_dsi_sdcard"], "disabled")

    def test_text_is_one_quoted_pair_per_line_and_has_no_secret(self):
        t = dh.to_opt(self.opts())
        self.assertIn('melonds_boot_mode = "direct"\n', t); self.assertNotIn("alice", t); self.assertNotIn("token", t.lower())

    def test_the_opt_file_lands_where_retroarch_reads_it(self):
        p = dh.write_opts(self.d + "/xdg", self.opts())
        self.assertEqual(p, self.d + "/xdg/retroarch/config/melonDS DS/melonDS DS.opt")
        self.assertIn('melonds_console_mode = "ds"', open(p).read())


class StagedSystem(Base):
    def test_ds_stages_the_ds_files_under_the_cores_names(self):
        self.put_files("ds")
        root = dh.stage_system("ds", MODES, self.storage, self.run)
        sub = os.path.join(root, "melonDS DS")
        self.assertEqual(sorted(os.listdir(sub)), ["bios7.bin", "bios9.bin", "firmware.bin"])
        self.assertEqual(open(sub + "/bios9.bin", "rb").read(), FILES["bios9"])
        self.assertEqual(open(sub + "/firmware.bin", "rb").read(), b"WORK-fwcopy")           # the firmware work copy, not the user's file

    def test_dsi_points_the_nand_at_the_work_copy_never_the_original(self):
        self.put_files("dsi")
        sub = os.path.join(dh.stage_system("dsi", MODES, self.storage, self.run), "melonDS DS")
        self.assertEqual(sorted(os.listdir(sub)), ["bios7.bin", "bios9.bin", "dsi_bios7.bin", "dsi_bios9.bin", "dsi_firmware.bin", "dsi_nand.bin"])
        self.assertEqual(os.path.realpath(sub + "/dsi_nand.bin"), os.path.realpath(f"{self.storage}/eternalos/state/dsi/nand.bin"))
        self.assertNotEqual(os.path.realpath(sub + "/dsi_nand.bin"), os.path.realpath(ml.file_path(self.storage, MODES["modes"]["dsi"], "nand")))
        self.assertEqual(open(sub + "/dsi_nand.bin", "rb").read(), b"WORK-workcopy")

    def test_no_work_copy_yet_refuses_instead_of_using_the_original_nand(self):
        self.put_files("dsi"); os.remove(f"{self.storage}/eternalos/state/dsi/nand.bin")
        with self.assertRaises(ml.SwitchError): dh.stage_system("dsi", MODES, self.storage, self.run)

    def test_a_missing_system_file_refuses(self):
        self.put_files("ds"); os.remove(ml.file_path(self.storage, MODES["modes"]["ds"], "bios7"))
        with self.assertRaises(ml.SwitchError): dh.stage_system("ds", MODES, self.storage, self.run)

    def test_restaging_replaces_the_folder_and_leaves_the_users_files_alone(self):
        self.put_files("ds")
        a = dh.stage_system("ds", MODES, self.storage, self.run); open(a + "/melonDS DS/stray", "w").write("x")
        b = dh.stage_system("ds", MODES, self.storage, self.run)
        self.assertFalse(os.path.exists(b + "/melonDS DS/stray"))
        self.assertEqual(open(ml.file_path(self.storage, MODES["modes"]["ds"], "bios9"), "rb").read(), FILES["bios9"])


class Saves(Base):
    """One save file per game across both paths: melonDS writes saves/<mode>/<stem>.sav (raw bytes), the core hands RetroArch the same raw bytes as <stem>.srm
    (melonds-ds src/libretro/sram.cpp: the cart's save memory, no header or footer), so the bridge is a copy; the canonical .sav is never lost."""
    def setUp(self):
        super().setUp()
        self.canon_dir = f"{self.storage}/eternalos/saves/ds"; os.makedirs(self.canon_dir)
        self.stage = f"{self.storage}/eternalos/state/ds/ra-saves"
        self.game = "/games/ds/My Game.nds"
        self.sav = self.canon_dir + "/My Game.sav"; self.srm = self.stage + "/My Game.srm"

    def rd(self, p): return open(p, "rb").read()
    def wr(self, p, b): os.makedirs(os.path.dirname(p), exist_ok=True); open(p, "wb").write(b)

    def test_paths_use_the_game_stem_and_the_per_mode_folder(self):
        self.assertEqual(dh.save_paths(self.storage, "ds", self.game), (self.sav, self.stage, self.srm))
        self.assertEqual(dh.save_paths(self.storage, "dsi", "/x/Other.dsi")[0], f"{self.storage}/eternalos/saves/dsi/Other.sav")

    def test_melonds_save_goes_to_retroarch_before_launch(self):
        self.wr(self.sav, b"SAVE-1")
        dh.save_in(self.storage, "ds", self.game)
        self.assertEqual(self.rd(self.srm), b"SAVE-1"); self.assertEqual(self.rd(self.sav), b"SAVE-1")

    def test_retroarchs_save_comes_home_after_the_run(self):
        self.wr(self.sav, b"SAVE-1"); dh.save_in(self.storage, "ds", self.game)
        self.wr(self.srm, b"SAVE-2")
        self.assertEqual(dh.save_out(self.storage, "ds", self.game), "to_canon")
        self.assertEqual(self.rd(self.sav), b"SAVE-2")
        self.assertEqual(dh.save_out(self.storage, "ds", self.game), None)          # nothing changed since

    def test_a_new_game_with_no_save_yet_gets_one_after_the_run(self):
        dh.save_in(self.storage, "ds", self.game)
        self.assertFalse(os.path.exists(self.srm) and os.path.getsize(self.srm))
        self.wr(self.srm, b"FIRST")
        dh.save_out(self.storage, "ds", self.game); self.assertEqual(self.rd(self.sav), b"FIRST")

    def test_a_crash_leaves_the_srm_and_the_next_launch_brings_it_home_first(self):
        self.wr(self.sav, b"SAVE-1"); dh.save_in(self.storage, "ds", self.game)
        self.wr(self.srm, b"SAVE-CRASH")                                            # RetroArch autosaved, then the session died
        dh.save_in(self.storage, "ds", self.game)                                   # next launch
        self.assertEqual(self.rd(self.sav), b"SAVE-CRASH"); self.assertEqual(self.rd(self.srm), b"SAVE-CRASH")

    def test_the_melonds_save_changed_meanwhile_wins_and_the_ra_copy_is_kept(self):
        self.wr(self.sav, b"SAVE-1"); dh.save_in(self.storage, "ds", self.game)
        self.wr(self.srm, b"RA-SIDE"); self.wr(self.sav, b"MELON-SIDE")             # both changed since the last sync
        dh.save_in(self.storage, "ds", self.game)
        self.assertEqual(self.rd(self.sav), b"MELON-SIDE"); self.assertEqual(self.rd(self.sav + ".ra"), b"RA-SIDE"); self.assertEqual(self.rd(self.srm), b"MELON-SIDE")

    def test_an_empty_or_missing_srm_never_overwrites_a_real_save(self):
        self.wr(self.sav, b"SAVE-1"); dh.save_in(self.storage, "ds", self.game)
        os.remove(self.srm); self.assertEqual(dh.save_out(self.storage, "ds", self.game), None); self.assertEqual(self.rd(self.sav), b"SAVE-1")
        self.wr(self.srm, b""); self.assertEqual(dh.save_out(self.storage, "ds", self.game), None); self.assertEqual(self.rd(self.sav), b"SAVE-1")

    def test_a_save_in_the_other_modes_folder_is_not_touched(self):
        other = f"{self.storage}/eternalos/saves/dsi/My Game.sav"; self.wr(other, b"DSI")
        self.wr(self.sav, b"DS"); dh.save_in(self.storage, "ds", self.game); self.wr(self.srm, b"DS2"); dh.save_out(self.storage, "ds", self.game)
        self.assertEqual(self.rd(other), b"DSI")

    def test_hostile_game_names_never_escape_the_folders(self):
        for g in ("/g/../../etc/passwd.nds", "/g/a/../b.nds", "/g/.nds", "/g/ \x00x.nds", ""):
            try: s, st, r = dh.save_paths(self.storage, "ds", g)
            except ml.SwitchError: continue
            self.assertTrue(s.startswith(self.canon_dir + "/") and r.startswith(self.stage + "/"), g)
            self.assertNotIn("..", os.path.relpath(s, self.canon_dir)); self.assertNotIn("\x00", s)

    def test_a_symlinked_save_is_replaced_never_followed(self):
        victim = self.d + "/victim"; open(victim, "w").write("keep")
        os.symlink(victim, self.sav)
        self.wr(self.srm, b"NEW")
        dh.save_out(self.storage, "ds", self.game)
        self.assertEqual(open(victim).read(), "keep")


class Window(Base):
    def test_one_floating_window_across_both_stacked_outputs(self):
        outs = [{"name": "A", "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"name": "B", "rect": {"x": 0, "y": 480, "width": 640, "height": 480}}]
        self.assertEqual(dh.window_rect(outs), (0, 0, 640, 960))
        self.assertEqual(dh.window_rect(list(reversed(outs))), (0, 0, 640, 960))

    def test_side_by_side_outputs_and_a_single_output(self):
        side = [{"name": "A", "rect": {"x": 0, "y": 0, "width": 800, "height": 480}}, {"name": "B", "rect": {"x": 800, "y": 0, "width": 800, "height": 480}}]
        self.assertEqual(dh.window_rect(side), (0, 0, 1600, 480))
        self.assertIsNone(dh.window_rect([side[0]]))     # one output: plain fullscreen
        self.assertIsNone(dh.window_rect([]))

    def test_the_sway_commands_float_resize_and_move(self):
        self.assertEqual(dh.window_cmds("retroarch", (0, 0, 640, 960)),
                         ['[app_id="retroarch"] floating enable', '[app_id="retroarch"] border none',
                          '[app_id="retroarch"] resize set 640 960', '[app_id="retroarch"] move absolute position 0 0'])


class WrongShapeStatus(Base):
    """launch.json / melonds-status.json that parse but are not the object the keeper reads: the keeper keeps its defaults, never raises."""
    def test_launch_info_defaults_for_wrong_shapes(self):
        import agent, runtime
        old = runtime.RUN; runtime.RUN = self.run
        try:
            os.makedirs(self.run, exist_ok=True)
            for junk in ("[]", "null", "7", '"x"', "{}", '{"mode": 5}', '{"mode": null, "game": 3}'):
                open(self.run + "/launch.json", "w").write(junk)
                info = agent.launch_info()
                self.assertIsInstance(info["mode"], str, junk)
                agent.state_file(info, self.storage)
        finally: runtime.RUN = old

    def test_patched_status_of_the_wrong_shape_is_none(self):
        import agent, runtime
        old = runtime.RUN; runtime.RUN = self.run
        try:
            os.makedirs(self.run, exist_ok=True)
            for junk in ("[]", "null", "7", '{"ts": "x"}', '{"ts": null, "pid": []}'):
                open(self.run + "/melonds-status.json", "w").write(junk)
                self.assertIsNone(agent.patched(), junk)
        finally: runtime.RUN = old


class SideDoors(Base):
    """While a hardcore RetroArch session runs, nothing of ours may load a state, poke memory, replay input or resume a save: the keeper's state keeper, the
    deep-sleep save, the control channel (RetroArch's network commands are off in the config, above) and the overlay rows."""
    def launch(self, **kw):
        info = {"mode": "ds", "game": "/g/a.nds", "title_id": "a", "engine": "retroarch", "hardcore": True}; info.update(kw)
        os.makedirs(self.run, exist_ok=True); json.dump(info, open(self.run + "/launch.json", "w"))

    def test_the_session_is_hardcore_only_when_launch_json_says_so(self):
        self.assertFalse(dh.hardcore_session(self.run))                      # no file
        self.launch(); self.assertTrue(dh.hardcore_session(self.run))
        self.launch(hardcore=False); self.assertFalse(dh.hardcore_session(self.run))
        self.launch(engine="melonds"); self.assertFalse(dh.hardcore_session(self.run))
        open(self.run + "/launch.json", "w").write("junk"); self.assertFalse(dh.hardcore_session(self.run))

    def test_launch_info_for_a_hardcore_game_names_the_engine_and_the_mode(self):
        info = dh.launch_info("dsi", "/g/a.dsi", "gid1", hardcore=True)
        self.assertEqual((info["engine"], info["hardcore"], info["mode"], info["game"], info["game_id"]), ("retroarch", True, "dsi", "/g/a.dsi", "gid1"))
        self.assertEqual(info["title_id"], "retro")

    def test_the_agent_refuses_state_save_and_load_in_hardcore(self):
        sys.path.insert(0, os.path.join(HERE, '..', 'common'))
        import agent, runtime
        old = runtime.RUN; runtime.RUN = self.run
        try:
            self.launch()
            a = agent.Agent(self.storage)
            self.assertIsNone(a.save_state(timeout=0.1))
            self.assertEqual(a.load_state(), "hardcore_blocked")
            self.assertTrue(a.hardcore())
        finally: runtime.RUN = old

    def test_the_agent_watches_retroarch_not_melonds_for_a_hardcore_ds_game(self):
        import agent
        self.assertEqual(agent.emulator_process({"mode": "ds", "engine": "retroarch"}), MODES["retroarch"]["process"])
        self.assertEqual(agent.emulator_process({"mode": "ds"}), MODES["melonds"]["process"])

    def test_the_agent_never_answers_the_sleep_poll_for_retroarch(self):
        import agent, runtime
        calls = []
        old = runtime.RUN; runtime.RUN = self.run; real = agent.sbclient.call
        agent.sbclient.call = lambda *a, **k: calls.append(a) or {"ok": True, "result": {"want": {"op": "save", "seq": 1}}}
        try:
            self.launch(); a = agent.Agent(self.storage); a.sleep_poll()
        finally: runtime.RUN = old; agent.sbclient.call = real
        self.assertEqual(calls, [])

    def test_eternalos_mode_state_commands_refuse(self):
        import importlib.machinery, importlib.util
        spec = importlib.util.spec_from_loader("eternalos_mode", importlib.machinery.SourceFileLoader("eternalos_mode", os.path.join(HERE, "..", "eternalos-mode")))
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        import runtime
        old = runtime.RUN; runtime.RUN = self.run
        try:
            self.launch()
            self.assertEqual(mod.main(["state", "load", "--storage", self.storage]), 1)
            self.assertEqual(mod.main(["state", "save", "--storage", self.storage]), 1)
        finally: runtime.RUN = old


class RealLaunch(Base):
    def test_the_window_app_id_is_the_one_retroarch_really_sets(self):
        # seen in the arm64 VM: RetroArch's Wayland driver sets app_id "com.libretro.RetroArch" (not "retroarch"); sway commands and arrange_retro match on it
        self.assertEqual(MODES["retroarch"]["app_id"], "com.libretro.RetroArch")

    """runtime.Real end to end on a temp card and run dir: engine choice, the config/options/staged files, launch.json, the exit path. sway, sbclient and
    the compositor's processes are faked; nothing is started and nothing is sent anywhere."""
    def setUp(self):
        super().setUp()
        import runtime as rt
        self.rt = rt
        self.saved = (rt.RUN, rt.sbclient.settings, rt.swaymsg, rt.watched, rt.Real._own, rt.time.sleep)
        rt.RUN = self.run
        self.settings = dict(ON)
        rt.sbclient.settings = lambda *a, **k: self.settings
        self.sway = []
        class R:                                   # a swaymsg result
            returncode, stdout, stderr = 0, "[]", ""
        rt.swaymsg = lambda *a: (self.sway.append(" ".join(map(str, a))), R)[1]
        rt.watched = lambda name, argv: argv
        rt.Real._own = lambda s, p: None
        self.logs = []
        self.real = rt.Real(MODES, storage=self.storage, log=self.logs.append)
        self.game = self.storage + "/eternalos/games/a.nds"
        os.makedirs(os.path.dirname(self.game), exist_ok=True); open(self.game, "wb").write(b"homebrew")
        self.sign_in()

    def tearDown(self):
        rt = self.rt
        rt.RUN, rt.sbclient.settings, rt.swaymsg, rt.watched, rt.Real._own, rt.time.sleep = self.saved
        super().tearDown()

    def test_a_signed_in_hardcore_ds_game_picks_retroarch_and_everything_else_stays(self):
        self.assertEqual(self.real.engine("ds", self.game), "retroarch")
        self.settings["ra.hardcore"] = False
        self.assertEqual(self.real.engine("ds", self.game), "melonds")
        self.assertEqual(self.real.engine("ds", None), "melonds")

    def test_a_window_the_client_resized_back_gets_its_size_again(self):
        # seen in the arm64 VM: RetroArch resized itself to 640x480 after the first arrange; the commands are sent again until the size holds
        self.real.engine("ds", self.game); self.put_files("ds"); self.real.write_config("ds", self.game)
        outs = [{"active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"active": True, "rect": {"x": 640, "y": 0, "width": 640, "height": 480}}]
        size = {"w": 640}                                                          # the window's current width; it only takes our resize on the second try
        class R:
            returncode, stderr = 0, ""
            def __init__(s, o): s.stdout = json.dumps(o)
        def sway(*a):
            c = " ".join(map(str, a)); self.sway.append(c)
            if "get_tree" in c: return R({"nodes": [{"app_id": MODES["retroarch"]["app_id"], "rect": {"x": 0, "y": 0, "width": size["w"], "height": 480}}]})
            if "get_outputs" in c: return R(outs)
            if "resize set" in c and len([x for x in self.sway if "resize set" in x]) >= 2: size["w"] = 1280
            return R([])
        self.rt.swaymsg = sway; self.rt.time.sleep = lambda s: None
        self.real.arrange_retro(wait=1)
        self.assertGreaterEqual(len([c for c in self.sway if "resize set 1280 480" in c]), 2)
        self.assertEqual(size["w"], 1280)

    def test_the_launch_writes_cfg_opts_stage_and_the_command(self):
        self.put_files("ds"); self.settings["ra.hardcore"] = True
        self.assertEqual(self.real.engine("ds", self.game), "retroarch")
        self.real.write_config("ds", self.game)
        cfg = open(self.run + "/retro/retroarch.cfg").read()
        self.assertIn('cheevos_hardcore_mode_enable = "true"', cfg); self.assertNotIn("password", cfg)
        self.assertEqual(stat.S_IMODE(os.stat(self.run + "/retro/retroarch.cfg").st_mode), 0o600)
        opt = open(self.run + "/retro/xdg/retroarch/config/melonDS DS/melonDS DS.opt").read()
        self.assertIn('melonds_console_mode = "ds"', opt)
        self.assertTrue(os.path.islink(self.run + "/retro/ra-system/melonDS DS/bios7.bin"))
        argv = self.real.retro["argv"]
        self.assertEqual((argv[1], argv[-1]), ("-L", self.game)); self.assertTrue(argv[2].endswith("/melondsds_libretro.so"))
        self.assertEqual(self.real.retro["system"], "nds")

    def test_start_marks_the_session_hardcore_for_every_side_path_and_stop_clears_it(self):
        self.put_files("ds")
        self.real.engine("ds", self.game); self.real.write_config("ds", self.game)
        self.real.start("ds", self.game)
        info = json.load(open(self.run + "/launch.json"))
        self.assertEqual((info["engine"], info["hardcore"], info["mode"]), ("retroarch", True, "ds"))
        self.assertTrue(dh.hardcore_session(self.run)); self.assertEqual(self.real.started_engine, "retroarch")
        self.assertTrue(any(c.startswith("exec ") and "melondsds_libretro.so" in c for c in self.sway))
        self.assertFalse(any("output" in c and "bg" in c for c in self.sway))      # no console panel: the game spans both screens
        self.real._finish_ds_hardcore()
        self.assertFalse(dh.hardcore_session(self.run))

    def test_exit_brings_the_save_home_and_the_next_softcore_launch_is_clean(self):
        self.put_files("ds")
        canon, stage, srm = dh.save_paths(self.storage, "ds", self.game)
        os.makedirs(os.path.dirname(canon), exist_ok=True); open(canon, "wb").write(b"OLD")
        self.real.engine("ds", self.game); self.real.write_config("ds", self.game); self.real.start("ds", self.game)
        self.assertEqual(open(srm, "rb").read(), b"OLD")                       # staged in before launch
        open(srm, "wb").write(b"NEW-PROGRESS")                                  # RetroArch wrote its save
        self.real._finish_ds_hardcore()
        self.assertEqual(open(canon, "rb").read(), b"NEW-PROGRESS")           # one save per game across both paths
        self.settings["ra.hardcore"] = False
        self.real.engine("ds", self.game); self.assertFalse(dh.hardcore_session(self.run))

    def test_a_crashed_session_is_recovered_when_melonds_opens_next(self):
        self.put_files("ds")
        canon, stage, srm = dh.save_paths(self.storage, "ds", self.game)
        os.makedirs(os.path.dirname(canon), exist_ok=True); open(canon, "wb").write(b"OLD")
        self.real.engine("ds", self.game); self.real.write_config("ds", self.game); self.real.start("ds", self.game)
        open(srm, "wb").write(b"CRASH-SAVE")
        self.settings["ra.hardcore"] = False; self.real.engine("ds", self.game)
        try: self.real.write_config("ds", self.game)
        except Exception: pass                                                  # the melonDS config part needs more of the device than this fake gives
        self.assertEqual(open(canon, "rb").read(), b"CRASH-SAVE"); self.assertFalse(dh.hardcore_session(self.run))

    def test_a_missing_work_copy_refuses_the_launch_instead_of_touching_the_original(self):
        self.put_files("dsi")
        os.remove(self.storage + "/eternalos/" + MODES["modes"]["dsi"]["workcopy"])
        self.real.engine("dsi", self.game)
        with self.assertRaises(ml.SwitchError): self.real.write_config("dsi", self.game)
        self.assertEqual(open(ml.file_path(self.storage, MODES["modes"]["dsi"], "nand"), "rb").read(), FILES["nand"])

    def test_the_ds_window_spans_both_outputs_and_a_single_output_goes_fullscreen(self):
        self.real.engine("ds", self.game); self.put_files("ds"); self.real.write_config("ds", self.game)
        outs = [{"active": True, "rect": {"x": 0, "y": 0, "width": 640, "height": 480}}, {"active": True, "rect": {"x": 0, "y": 480, "width": 640, "height": 480}}]
        tree = {"nodes": [{"app_id": MODES["retroarch"]["app_id"]}]}
        class R:
            returncode, stderr = 0, ""
            def __init__(s, o): s.stdout = json.dumps(o)
        def sway(*a):
            c = " ".join(map(str, a)); self.sway.append(c)
            return R(tree if "get_tree" in c else outs if "get_outputs" in c else [])
        self.rt.swaymsg = sway
        self.assertEqual(self.real.arrange_retro(wait=1), 1)
        self.assertTrue(any("floating enable" in c for c in self.sway)); self.assertFalse(any("fullscreen enable" in c for c in self.sway))
        self.assertTrue(any("resize set" in c and "960" in c for c in self.sway))
        outs.pop(); self.sway.clear()
        self.assertEqual(self.real.arrange_retro(wait=1), 1)
        self.assertTrue(any("fullscreen enable" in c for c in self.sway))


class Sysbridge(Base):
    def setUp(self):
        super().setUp()
        sys.path.insert(0, os.path.join(HERE, '..', '..', 'sysbridge'))

    def test_overlay_rows_are_hardcore_while_the_session_says_so(self):
        import overlay
        schema = {"keys": [], "actions": [], "choice_labels": {}}
        r = {x["id"]: x for x in overlay.rows(schema, hardcore=True)}
        self.assertEqual(r["state.load"]["disabled"], "Off in hardcore"); self.assertEqual(r["cheats"]["disabled"], "Off in hardcore")
        self.assertNotIn("disabled", r["fast.forward"])

    def test_the_overlay_states_hardcore(self):
        import overlay
        self.assertEqual(overlay.HARDCORE_BADGE, "Hardcore")
        self.assertEqual(overlay.badge(True), "Hardcore"); self.assertIsNone(overlay.badge(False))

    def test_sysbridge_reads_the_hardcore_flag_from_the_launch_file_for_ds_and_retro(self):
        import sysbridge as sb
        info = {"mode": "dsi", "engine": "retroarch", "hardcore": True}
        self.assertTrue(sb.hardcore_running(info, signed_in=True))
        self.assertFalse(sb.hardcore_running(info, signed_in=False))                 # same guard as the classic rows
        self.assertFalse(sb.hardcore_running({"mode": "dsi", "engine": "melonds"}, signed_in=True))
        self.assertTrue(sb.hardcore_running({"mode": "retro"}, signed_in=True, classic=True))


if __name__ == "__main__":
    unittest.main()
