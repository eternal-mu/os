"""TWiLight Menu++ home: modes.json entry, melonDS config, the composed SD folder (pack, settings.ini, game links), the saves bridge to the
per-game save files (D6), the switch and the way back. Run: python3 -m unittest discover -s modes/tests"""
import json, os, sys, tempfile, tomllib, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import modelib as ml, twilight as tw  # noqa: E402

MODES = ml.load_modes()


def put(path, data=b"x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f: f.write(data)
    return path


class Env(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="twl-"); self.storage = self.t + "/storage"
        self.pack = self.t + "/pack"; self.work = self.t + "/work"
        put(self.pack + "/BOOT.NDS", b"boot"); put(self.pack + "/_nds/TWiLightMenu/main.srldr", b"main"); put(self.pack + "/_nds/nds-bootstrap-release.nds", b"nb")
        put(self.pack + "/version.txt", b"TWiLight Menu++: v1\n")
        self.modes = json.loads(json.dumps(MODES)); self.modes["modes"]["twilight"]["twilight"]["pack"] = self.pack
        old = os.environ.get("ETERNALOS_TWILIGHT_WORK"); os.environ["ETERNALOS_TWILIGHT_WORK"] = self.work
        self.addCleanup(lambda: os.environ.__setitem__("ETERNALOS_TWILIGHT_WORK", old) if old is not None else os.environ.pop("ETERNALOS_TWILIGHT_WORK", None))
        self.log = []
        self.sd = self.work + "/sd"; self.rom = self.sd + "/roms/nds"

    def game(self, rel, data=b"rom"): return put(f"{self.storage}/eternalos/games/{rel}", data)
    def canon(self, system, stem): return f"{self.storage}/eternalos/saves/{system}/{stem}.sav"
    def prep(self): return tw.prepare(self.storage, self.modes, log=self.log.append)



class Config(Env):
    def test_entry(self):
        m = MODES["modes"]["twilight"]
        self.assertEqual((m["label"], m["emulator"], m["console_type"], m["games"]), ("TWiLight Menu++", "melonds", 1, []))
        self.assertEqual(m["files"], MODES["modes"]["dsi"]["files"])          # it needs exactly the DSi files
        self.assertEqual(MODES["origins"]["twilight"], {"mode": "twilight", "label": "Return to TWiLight Menu++"})
        self.assertNotIn("/Users/", json.dumps(m))

    def test_config_uses_its_own_sd_not_the_music_folder(self):
        text, env = ml.build_config("twilight", MODES, {}, storage="/storage", game=self.work + "/sd/BOOT.NDS")
        c = tomllib.loads(text)
        self.assertEqual(c["Emu"]["ConsoleType"], 1); self.assertTrue(c["Emu"]["DirectBoot"])
        sd = c["DSi"]["SD"]
        self.assertEqual((sd["Enable"], sd["FolderSync"]), (True, True))
        self.assertEqual(sd["FolderPath"], self.work + "/sd"); self.assertEqual(sd["ImagePath"], self.work + "/sd.bin")
        self.assertEqual(c["DSi"]["NANDPath"], "/storage/eternalos/state/dsi/nand.bin")   # the DSi working copy, never the user's file
        d, _ = ml.build_config("dsi", MODES, {}, storage="/storage")
        self.assertEqual(tomllib.loads(d)["DSi"]["SD"]["FolderPath"], "/storage/eternalos/dsi-sd")

    def test_home_is_ours_not_the_dsi_power_button(self):
        text, _ = ml.build_config("twilight", MODES, {}, storage="/storage", game="/x/BOOT.NDS")
        self.assertNotIn("HK_PowerButton", text)
        self.assertTrue(ml.agent_handles_home("twilight", MODES, ml.return_plan(None, "twilight", MODES)))


class Ini(unittest.TestCase):
    def test_forced_keys_replace_and_seed_keys_only_fill(self):
        old = "[SRLOADER]\nROM_FOLDER = sd:/somewhere/\nLANGUAGE = 3\nTHEME = 2\n[NDS-BOOTSTRAP]\nA = 1\n"
        new = tw.edit_ini(old, tw.FORCED, tw.SEED); p = tw.parse_ini(new)["SRLOADER"]
        self.assertEqual((p["ROM_FOLDER"], p["SAVE_LOCATION"], p["LANGUAGE"], p["THEME"], p["LANGUAGE_SET"]), ("sd:/roms/nds/", "1", "3", "2", "1"))
        self.assertEqual(tw.parse_ini(new)["NDS-BOOTSTRAP"], {"A": "1"})
        self.assertEqual(tw.edit_ini(new, tw.FORCED, tw.SEED), new)          # idempotent

    def test_empty_file_is_seeded_so_the_first_start_skips_the_wizard(self):
        p = tw.parse_ini(tw.edit_ini("", tw.FORCED, tw.SEED))["SRLOADER"]
        self.assertEqual((p["LANGUAGE_SET"], p["REGION_SET"], p["SAVE_LOCATION"]), ("1", "1", "1"))


class Compose(Env):
    def test_pack_is_copied_once_and_user_settings_survive(self):
        r = self.prep(); self.assertEqual(r["boot"], self.sd + "/BOOT.NDS")
        self.assertEqual(open(self.sd + "/BOOT.NDS", "rb").read(), b"boot"); self.assertTrue(os.path.isfile(self.sd + "/_nds/TWiLightMenu/main.srldr"))
        ini = self.sd + "/_nds/TWiLightMenu/settings.ini"
        with open(ini, "a") as f: f.write("THEME = 5\n")
        open(self.sd + "/_nds/TWiLightMenu/main.srldr", "wb").write(b"edited")      # same pack version: not copied again
        self.prep(); self.assertEqual(open(self.sd + "/_nds/TWiLightMenu/main.srldr", "rb").read(), b"edited")
        self.assertIn("THEME = 5", open(ini).read())
        put(self.pack + "/version.txt", b"TWiLight Menu++: v2\n"); self.prep()          # a new pack: files refreshed, settings kept
        self.assertEqual(open(self.sd + "/_nds/TWiLightMenu/main.srldr", "rb").read(), b"main"); self.assertIn("THEME = 5", open(ini).read())

    def test_no_pack_is_an_error(self):
        os.remove(self.pack + "/BOOT.NDS")
        with self.assertRaises(tw.TwilightError): self.prep()

    def test_games_are_symlinks_never_copies(self):
        g = self.game("ds/Alpha.nds"); self.game("dsi/Beta.dsi"); self.game("ds/sub/Gamma.srl"); self.game("ds/readme.txt"); self.game("3ds/x.3dsx")
        self.assertEqual(self.prep()["games"], 3)
        self.assertEqual(sorted(os.listdir(self.rom)), ["Alpha.nds", "Beta.dsi", "Gamma.srl"])
        for n in os.listdir(self.rom): self.assertTrue(os.path.islink(f"{self.rom}/{n}"), n)
        self.assertEqual(os.readlink(self.rom + "/Alpha.nds"), g)

    def test_gone_games_lose_their_link_and_foreign_files_stay(self):
        self.game("ds/A.nds"); b = self.game("ds/B.nds"); self.prep()
        put(self.rom + "/Own.nds", b"user's own")                  # not ours
        os.remove(b); self.prep()
        self.assertEqual(sorted(os.listdir(self.rom)), ["A.nds", "Own.nds"])

    def test_a_clashing_name_gets_a_suffix_and_a_real_file_of_the_name_is_not_replaced(self):
        self.game("ds/Same.nds", b"1"); self.game("dsi/Same.nds", b"2"); self.prep()
        names = sorted(os.listdir(self.rom)); self.assertEqual(len(names), 2); self.assertIn("Same.nds", names)
        put(self.rom + "/New.nds", b"real"); self.game("ds/New.nds", b"card"); self.prep()
        self.assertFalse(os.path.islink(self.rom + "/New.nds")); self.assertEqual(open(self.rom + "/New.nds", "rb").read(), b"real")

    def test_symlinks_in_the_games_folder_are_ignored(self):
        self.game("ds/A.nds"); os.symlink("/etc/passwd", self.storage + "/eternalos/games/ds/Evil.nds")
        self.assertEqual(self.prep()["games"], 1)

    def test_the_image_is_dropped_so_it_never_holds_a_second_copy(self):
        put(self.work + "/sd.bin", b"image"); self.prep(); self.assertFalse(os.path.exists(self.work + "/sd.bin"))
        put(self.work + "/sd.bin", b"image"); tw.finish(self.storage, self.modes); self.assertFalse(os.path.exists(self.work + "/sd.bin"))


class Saves(Env):
    """D6: a game's save is one file per game (saves/ds|dsi/<stem>.sav); TWiLight's copy next to the game in its SD is bridged to it."""
    def setUp(self):
        super().setUp(); self.game("ds/Alpha.nds"); self.game("dsi/Beta.dsi"); self.prep()
        self.tsav = lambda stem: f"{self.rom}/{stem}.sav"
        self.sync = lambda: tw.sync_saves(self.storage, self.modes, log=self.log.append)

    def read(self, p): return open(p, "rb").read()

    def test_a_save_made_in_twilight_lands_in_the_per_game_file(self):
        put(self.tsav("Alpha"), b"S1"); self.assertEqual(self.sync(), {"Alpha.nds": "to_canon"})
        self.assertEqual(self.read(self.canon("ds", "Alpha")), b"S1")
        put(self.tsav("Beta"), b"B1"); self.sync(); self.assertEqual(self.read(self.canon("dsi", "Beta")), b"B1")      # each system's own folder

    def test_a_save_from_direct_boot_is_given_to_twilight(self):
        put(self.canon("ds", "Alpha"), b"D1"); self.assertEqual(self.sync(), {"Alpha.nds": "to_twilight"}); self.assertEqual(self.read(self.tsav("Alpha")), b"D1")

    def test_prepare_brings_the_per_game_save_before_twilight_lists_the_game(self):
        put(self.canon("ds", "Alpha"), b"D1"); self.prep(); self.assertEqual(self.read(self.tsav("Alpha")), b"D1")

    def test_round_trip_both_ways_keeps_one_current_file(self):
        put(self.tsav("Alpha"), b"S1"); self.sync()
        put(self.canon("ds", "Alpha"), b"D2"); self.sync(); self.assertEqual(self.read(self.tsav("Alpha")), b"D2")
        put(self.tsav("Alpha"), b"S3"); self.sync(); self.assertEqual(self.read(self.canon("ds", "Alpha")), b"S3")
        self.assertEqual(self.sync(), {})                                              # nothing changed: nothing copied

    def test_both_changed_keeps_the_per_game_save_and_never_loses_twilights(self):
        put(self.tsav("Alpha"), b"S1"); self.sync()
        put(self.tsav("Alpha"), b"S2"); put(self.canon("ds", "Alpha"), b"D2")
        self.assertEqual(self.sync(), {"Alpha.nds": "conflict"})
        self.assertEqual(self.read(self.canon("ds", "Alpha")), b"D2"); self.assertEqual(self.read(self.canon("ds", "Alpha") + ".twilight"), b"S2")
        self.assertEqual(self.read(self.tsav("Alpha")), b"D2"); self.assertTrue(any("both saves" in l for l in self.log))

    def test_a_save_of_a_game_that_is_not_linked_is_never_touched(self):
        put(self.rom + "/Stranger.sav", b"?"); self.sync(); self.assertFalse(os.path.exists(self.canon("ds", "Stranger")))

    def test_a_symlink_where_a_save_should_be_is_not_followed(self):
        put(self.t + "/secret", b"secret"); os.symlink(self.t + "/secret", self.tsav("Alpha")); self.sync()
        self.assertFalse(os.path.exists(self.canon("ds", "Alpha")))

    def test_a_crash_leaves_the_save_in_the_folder_and_the_next_prepare_banks_it(self):
        put(self.tsav("Alpha"), b"S1"); self.prep(); self.assertEqual(self.read(self.canon("ds", "Alpha")), b"S1")

    def test_finish_after_stop_banks_saves(self):
        put(self.tsav("Alpha"), b"S9"); tw.finish(self.storage, self.modes, log=self.log.append)
        self.assertEqual(self.read(self.canon("ds", "Alpha")), b"S9")


class FakeCtl:
    def __init__(self, running=None):
        self.log = []; self.running = running
    def current_running(self): return self.running
    def stop(self, kind): self.log.append(("stop", kind)); self.running = None; return True
    def prepare(self, mode): self.log.append(("prepare", mode))
    def boot_game(self, mode): return "/work/sd/BOOT.NDS" if MODES["modes"][mode].get("twilight") else None
    def write_config(self, mode, game): self.log.append(("config", mode, game))
    def start(self, mode, game): self.log.append(("start", mode, game)); self.running = "melonds"
    def set_mode(self, mode): self.log.append(("mode", mode))
    def agent(self, on): self.log.append(("agent", on))


class Switch(unittest.TestCase):
    def test_switch_boots_twilights_own_boot_nds_after_preparing(self):
        c = FakeCtl("azahar"); ml.switch("twilight", MODES, c)
        self.assertEqual(c.log, [("stop", "azahar"), ("prepare", "twilight"), ("config", "twilight", "/work/sd/BOOT.NDS"),
                                 ("start", "twilight", "/work/sd/BOOT.NDS"), ("mode", "twilight"), ("agent", True)])

    def test_dsi_to_twilight_and_back_stop_melonds_each_time(self):
        c = FakeCtl("melonds"); ml.switch("twilight", MODES, c); self.assertEqual(c.log[0], ("stop", "melonds"))
        c.log.clear(); ml.switch("dsi", MODES, c); self.assertEqual(c.log[0], ("stop", "melonds")); self.assertEqual(c.log[-3], ("start", "dsi", None))

    def test_a_game_cannot_be_forced_on_it_but_the_applet_can_open(self):
        with self.assertRaises(ml.SwitchError): ml.switch("twilight", MODES, FakeCtl(), game="/x/a.nds")
        applet = ml.applet_path(MODES, "twilight"); self.assertTrue(applet.endswith("eternalos-settings-dsi.nds"))   # the DSi applet runs in it
        c = FakeCtl("melonds"); ml.switch("twilight", MODES, c, game=applet); self.assertEqual(c.log[2], ("config", "twilight", applet))

    def test_off_when_the_dsi_files_are_missing(self):
        with self.assertRaises(ml.SwitchError) as e: ml.switch("twilight", MODES, FakeCtl(), missing=lambda m: ["nand"])
        self.assertIn("TWiLight Menu++ is off", str(e.exception))


class Home(unittest.TestCase):
    def test_home_inside_twilight_restarts_it(self):
        p = ml.return_plan(None, "twilight", MODES, exists=lambda p: False)
        self.assertEqual((p["mode"], p["game"], p["native"], p["label"]), ("twilight", None, False, "Return to TWiLight Menu++"))   # the overlay row sends mode.return
        self.assertEqual(ml.next_switch("return", None, None, None, "twilight", MODES)[0], "twilight")

    def test_a_game_started_from_twilight_returns_to_it_from_any_home(self):
        self.assertEqual(ml.return_plan("twilight", "dsi", MODES)["mode"], "twilight")
        self.assertEqual(ml.return_plan("twilight", "ds", MODES)["label"], "Return to TWiLight Menu++")
        self.assertEqual(ml.next_switch("return", None, None, "twilight", "dsi", MODES)[:2], ("twilight", None))

    def test_origin_twilight_is_accepted_when_switching_into_a_melonds_mode(self):
        self.assertEqual(ml.next_switch("dsi", "/g/a.nds", "twilight", None, "twilight", MODES), ("dsi", "/g/a.nds", "twilight"))


if __name__ == "__main__":
    unittest.main()
