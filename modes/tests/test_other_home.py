"""The Other Menu (Other) home: capability gate, firmware detection and its actionable message, the launch line and settings, the switch wiring,
the control-socket status reader. Run: python3 -m unittest discover -s modes/tests -p 'test_other_home.py'
No Nintendo file is used: the fake MLC below is empty directories and one-byte placeholders."""
import json, os, sys, tempfile, time, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
COMMON = os.path.join(HERE, "..", "common")
sys.path.insert(0, COMMON)
import otherhome, homes, modelib  # noqa: E402

MODES = modelib.load_modes()
W = MODES["modes"]["other"]


def title(mlc, tid, parts=("code", "content", "meta"), appxml=True):
    d = os.path.join(mlc, "sys", "title", tid[:8], tid[8:])
    for p in parts: os.makedirs(os.path.join(d, p), exist_ok=True)
    if appxml and "code" in parts:
        with open(os.path.join(d, "code", "app.xml"), "w") as f: f.write("x")


def fw(mlc, region="US", data=True):
    menu, ver = homes.OTHER_REGIONS[region]
    title(mlc, "00050010" + menu); title(mlc, "00050010" + ver, parts=("code", "content"), appxml=False) if data else None


class Tmp(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="otherhome-")
        self.storage = self.t
        self.mlc = otherhome.mlc_path(self.storage, W)
        os.makedirs(self.mlc)


class ModesJson(unittest.TestCase):
    def test_other_is_a_other_home_that_needs_the_capability(self):
        self.assertEqual(W["emulator"], "other")
        self.assertEqual(W["requires"], ["other-home"])
        self.assertNotIn("game_only", W)

    def test_the_binary_and_process_are_declared_once(self):
        self.assertTrue(MODES["other"]["binary"].startswith("/opt/other/"))
        self.assertEqual(MODES["other"]["process"], W["process"])
        self.assertEqual(W["process"], "other")      # Other names its own process in lower case (pgrep -x on the Deck): `Other` would never match a running one

    def test_no_nintendo_file_names_are_shipped_as_defaults(self):
        txt = json.dumps(MODES["modes"]["other"])
        for bad in ("otp.bin", "seeprom.bin", ".zip", "keys.txt"): self.assertNotIn(bad, txt)


class CapabilityGate(Tmp):
    def prof(self, caps):
        p = os.path.join(self.t, "device.json")
        with open(p, "w") as f: json.dump({"name": "x", "capabilities": caps} if caps is not None else {"name": "x"}, f)
        return p

    def test_capabilities_read_from_the_device_profile(self):
        self.assertEqual(homes.capabilities(self.prof(["other-home", "b"])), {"other-home", "b"})
        self.assertEqual(homes.capabilities(self.prof(None)), set())

    def test_unreadable_or_odd_profile_is_no_capability(self):
        self.assertEqual(homes.capabilities(os.path.join(self.t, "none.json")), set())
        p = os.path.join(self.t, "bad.json"); open(p, "w").write("{")
        self.assertEqual(homes.capabilities(p), set())
        p2 = self.prof(None); open(p2, "w").write(json.dumps({"capabilities": "other-home"}))
        self.assertEqual(homes.capabilities(p2), set())
        open(p2, "w").write(json.dumps({"capabilities": ["ok", 3, None]}))
        self.assertEqual(homes.capabilities(p2), {"ok"})

    def test_home_is_not_listed_without_the_capability(self):
        fw(self.mlc)
        ids = [h["id"] for h in homes.status(MODES, [os.path.join(self.storage, "eternalos/system")], caps=set())]
        self.assertNotIn("other", ids)
        ids = [h["id"] for h in homes.status(MODES, [os.path.join(self.storage, "eternalos/system")], caps={"other-home"})]
        self.assertIn("other", ids)

    def test_rg_ds_profile_never_has_it(self):
        with open(os.path.join(HERE, "..", "..", "devices", "rgds", "device.json")) as f: prof = json.load(f)
        self.assertNotIn("other-home", prof.get("capabilities", []))

    def test_deck_profile_has_it(self):
        with open(os.path.join(HERE, "..", "..", "devices", "deck", "device.json")) as f: prof = json.load(f)
        self.assertIn("other-home", prof["capabilities"])

    def test_switch_is_refused_without_the_capability(self):
        with self.assertRaises(modelib.SwitchError) as c: modelib.validate("other", MODES, caps=set())
        self.assertIn("not available on this device", str(c.exception))

    def test_switch_with_the_capability_and_firmware_passes(self):
        modelib.validate("other", MODES, caps={"other-home"})

    def test_a_home_without_requires_is_unaffected(self):
        modelib.validate("3ds", MODES, caps=set())

    def test_the_mode_is_not_in_any_listing_for_rgds(self):
        # the default listing on a host with no device profile at all
        old = os.environ.get("ETERNALOS_DEVICE_PROFILE"); os.environ["ETERNALOS_DEVICE_PROFILE"] = os.path.join(self.t, "nothing.json")
        try: ids = [h["id"] for h in homes.status(MODES, [self.t])]
        finally:
            if old is None: os.environ.pop("ETERNALOS_DEVICE_PROFILE")
            else: os.environ["ETERNALOS_DEVICE_PROFILE"] = old
        self.assertNotIn("other", ids)


class Firmware(Tmp):
    root = property(lambda s: os.path.join(s.storage, "eternalos/system"))

    def miss(self, **kw): return homes.missing("other", MODES, [self.root])

    def test_empty_store_misses_the_menu(self):
        self.assertEqual(self.miss(), ["other_menu"])

    def test_no_store_at_all_misses_the_menu(self):
        self.assertEqual(homes.missing("other", MODES, [os.path.join(self.t, "nope")]), ["other_menu"])

    def test_each_region_is_found(self):
        for r, (menu, ver) in homes.OTHER_REGIONS.items():
            with self.subTest(r):
                d = tempfile.mkdtemp(prefix="otherhome-"); m = os.path.join(d, "eternalos/system/other/mlc01"); os.makedirs(m); fw(m, r)
                self.assertEqual(homes.missing("other", MODES, [os.path.join(d, "eternalos/system")]), [])
                found = homes.other_menu(m)[0]
                self.assertEqual((found["region"], found["title_id"], found["data_id"]), (r, "00050010" + menu, "00050010" + ver))

    def test_menu_without_its_version_data_title_is_named_so(self):
        fw(self.mlc, "US", data=False)
        self.assertEqual(self.miss(), ["other_version_data"])

    def test_another_complete_region_wins_over_a_broken_one(self):
        fw(self.mlc, "US", data=False); fw(self.mlc, "EU")
        self.assertEqual(self.miss(), [])
        self.assertEqual(homes.other_menu(self.mlc)[0]["region"], "EU")

    def test_preferred_region_wins_when_complete(self):
        fw(self.mlc, "US"); fw(self.mlc, "JP")
        self.assertEqual(homes.other_menu(self.mlc, prefer="JP")[0]["region"], "JP")
        self.assertEqual(homes.other_menu(self.mlc)[0]["region"], "US")
        self.assertEqual(homes.other_menu(self.mlc, prefer="XX")[0]["region"], "US")

    def test_a_menu_dir_without_app_xml_is_not_a_menu(self):
        title(self.mlc, "0005001010040100", appxml=False)
        self.assertEqual(self.miss(), ["other_menu"])

    def test_symlinks_are_never_followed(self):
        real = os.path.join(self.t, "elsewhere"); os.makedirs(real)
        fw(real)
        os.rmdir(self.mlc); os.symlink(real, self.mlc)
        self.assertEqual(self.miss(), ["other_menu"])
        os.unlink(self.mlc); os.makedirs(self.mlc)
        os.makedirs(os.path.join(self.mlc, "sys", "title")); os.symlink(os.path.join(real, "sys", "title", "00050010"), os.path.join(self.mlc, "sys", "title", "00050010"))
        self.assertEqual(self.miss(), ["other_menu"])

    def test_status_row_lists_the_missing_role(self):
        row = [h for h in homes.status(MODES, [self.root], caps={"other-home"}) if h["id"] == "other"][0]
        self.assertEqual((row["enabled"], row["missing"], row["label"]), (False, ["other_menu"], "Other"))
        fw(self.mlc)
        row = [h for h in homes.status(MODES, [self.root], caps={"other-home"}) if h["id"] == "other"][0]
        self.assertTrue(row["enabled"])

    def test_other_never_makes_setup_ready_on_its_own(self):
        fw(self.mlc)
        hs = homes.status(MODES, [self.root], caps={"other-home"})
        self.assertFalse(homes.ready([h for h in hs if h["id"] == "other"], MODES))

    def test_absent_message_is_actionable_and_not_a_guest_code(self):
        msg = modelib.refusal("other", MODES, ["other_menu"])
        for want in ("Other", "other/mlc01", "Connect"): self.assertIn(want, msg)
        self.assertNotIn("157-9999", msg)         # the guest's generic code is never the message
        msg2 = modelib.refusal("other", MODES, ["other_version_data"])
        self.assertIn("157-9999", msg2)           # named as the cause it prevents, with the title to look for
        self.assertIn("version data", msg2)

    def test_validate_refuses_with_that_message(self):
        miss = lambda m: homes.missing(m, MODES, [self.root]) if m == "other" else []
        with self.assertRaises(modelib.SwitchError) as c: modelib.validate("other", MODES, None, miss, caps={"other-home"})
        self.assertIn("other/mlc01", str(c.exception))

    def test_other_homes_keep_the_generic_message(self):
        with self.assertRaises(modelib.SwitchError) as c: modelib.validate("ds", MODES, None, lambda m: ["bios9"])
        self.assertIn("Add them from EternalOS Connect", str(c.exception))


class Launch(Tmp):
    def setUp(self):
        super().setUp(); fw(self.mlc, "EU")
        self.found = homes.other_menu(self.mlc)[0]

    def test_argv_boots_the_installed_menu_by_region(self):
        a = otherhome.argv(MODES, self.mlc, self.found)
        self.assertEqual(a[0], MODES["other"]["binary"])
        self.assertEqual(a[a.index("--title-id") + 1], "0005001010040200")
        self.assertEqual(a[a.index("--mlc") + 1], self.mlc)
        self.assertEqual(a[a.index("--offline-menu-eula-version") + 1], "65535")
        self.assertIn("--return-to-menu", a)
        self.assertIn("-f", a)

    def test_argv_never_asks_for_online(self):
        a = " ".join(otherhome.argv(MODES, self.mlc, self.found))
        for bad in ("nintendo", "pretendo", "online", "account"): self.assertNotIn(bad, a.lower())

    def test_env_keeps_everything_in_the_user_store(self):
        e = otherhome.env(self.storage, "/run/eternalos")
        base = os.path.join(self.storage, "eternalos", "states", "other")
        for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"): self.assertTrue(e[k].startswith(base), (k, e[k]))
        self.assertEqual(e["ETERNALOS_RUN"], "/run/eternalos")
        self.assertEqual(e["ETERNALOS_CTL"], "/run/eternalos/other.sock")

    def test_settings_written_offline_with_the_store_and_fullscreen(self):
        cfg = os.path.join(self.t, "cfg"); os.makedirs(cfg)
        otherhome.write_settings(cfg, self.mlc)
        import xml.etree.ElementTree as ET
        r = ET.parse(os.path.join(cfg, "Other", "settings.xml")).getroot()
        self.assertEqual(r.findtext("mlc_path"), self.mlc)
        self.assertEqual(r.findtext("fullscreen"), "true")
        self.assertEqual(r.findtext("check_update"), "false")
        self.assertEqual(r.findtext("Account/OnlineEnabled"), "false")
        sel = r.findall("AccountService/SelectedService")
        self.assertTrue(sel and all(s.get("Service") == "0" for s in sel))

    def test_settings_turn_online_back_off_and_keep_the_users_other_choices(self):
        cfg = os.path.join(self.t, "cfg"); d = os.path.join(cfg, "Other"); os.makedirs(d)
        open(os.path.join(d, "settings.xml"), "w").write(
            '<?xml version="1.0" encoding="UTF-8"?><content><mlc_path>/elsewhere</mlc_path><check_update>true</check_update><Audio><TVVolume>33</TVVolume></Audio>'
            '<Account><PersistentId>2147483650</PersistentId><OnlineEnabled>true</OnlineEnabled></Account>'
            '<AccountService><SelectedService PersistentId="2147483650" Service="2"/></AccountService></content>')
        otherhome.write_settings(cfg, self.mlc)
        import xml.etree.ElementTree as ET
        r = ET.parse(os.path.join(d, "settings.xml")).getroot()
        self.assertEqual(r.findtext("Audio/TVVolume"), "33")
        self.assertEqual(r.findtext("mlc_path"), self.mlc)
        self.assertEqual(r.findtext("Account/OnlineEnabled"), "false")
        self.assertEqual([s.get("Service") for s in r.findall("AccountService/SelectedService")], ["0"])

    def test_a_broken_settings_file_is_replaced_not_fatal(self):
        cfg = os.path.join(self.t, "cfg"); d = os.path.join(cfg, "Other"); os.makedirs(d)
        open(os.path.join(d, "settings.xml"), "w").write("<content><oops")
        otherhome.write_settings(cfg, self.mlc)
        import xml.etree.ElementTree as ET
        self.assertEqual(ET.parse(os.path.join(d, "settings.xml")).getroot().findtext("mlc_path"), self.mlc)


class Wiring(unittest.TestCase):
    class Ctl(modelib.Controller):
        def __init__(self): self.calls = []; self.modes = MODES
        def current_running(self): return "other"
        def stop(self, kind): self.calls.append(("stop", kind)); return True
        def write_config(self, mode, game): self.calls.append(("write_config", mode, game))
        def start(self, mode, game): self.calls.append(("start", mode, game))
        def set_mode(self, mode): self.calls.append(("set_mode", mode))
        def agent(self, on): self.calls.append(("agent", on))

    def test_switch_to_other_writes_config_starts_then_runs_the_keeper(self):
        c = self.Ctl()
        modelib.switch("other", MODES, c, caps={"other-home"})
        self.assertEqual(c.calls, [("stop", "other"), ("write_config", "other", None), ("start", "other", None), ("set_mode", "other"), ("agent", True)])

    def test_switch_from_other_to_3ds_stops_the_keeper_first(self):
        c = self.Ctl(); c.current_running = lambda: "other"
        modelib.switch("3ds", MODES, c)
        self.assertEqual(c.calls[0], ("agent", False)); self.assertIn(("stop", "other"), c.calls)

    def test_other_takes_no_game(self):
        with self.assertRaises(modelib.SwitchError): modelib.validate("other", MODES, "x.wud", caps={"other-home"})

    def test_switch_refused_without_capability_stops_nothing(self):
        c = self.Ctl()
        with self.assertRaises(modelib.SwitchError): modelib.switch("other", MODES, c, caps=set())
        self.assertEqual(c.calls, [])


class Status(Tmp):
    def test_status_file_must_be_fresh_and_name_the_running_other(self):
        import time
        p = os.path.join(self.t, "other-status.json")
        with open(p, "w") as f: json.dump({"ts": int(time.time() * 1000), "pid": 4242, "ticks": 5}, f)
        self.assertEqual(otherhome.read_status(p, pids=lambda: [4242])["pid"], 4242)
        self.assertIsNone(otherhome.read_status(p, pids=lambda: [1]))
        with open(p, "w") as f: json.dump({"ts": int(time.time() * 1000) - 6000, "pid": 4242}, f)
        self.assertIsNone(otherhome.read_status(p, pids=lambda: [4242]))
        with open(p, "w") as f: f.write("{")
        self.assertIsNone(otherhome.read_status(p, pids=lambda: [4242]))
        self.assertIsNone(otherhome.read_status(os.path.join(self.t, "none"), pids=lambda: [4242]))

    def test_ctl_query_parses_one_json_line(self):
        import socket, threading
        sock = os.path.join(self.t, "c.sock"); s = socket.socket(socket.AF_UNIX); s.bind(sock); s.listen(1)
        def serve():
            c, _ = s.accept(); got = c.recv(100); c.sendall(b'{"ok":true,"cmd":"' + got.strip() + b'"}\n'); c.close()
        threading.Thread(target=serve, daemon=True).start()
        self.assertEqual(otherhome.ctl(sock, "status"), {"ok": True, "cmd": "status"})
        s.close()

    def test_ctl_to_a_dead_socket_is_none(self):
        self.assertIsNone(otherhome.ctl(os.path.join(self.t, "dead.sock"), "status"))

    def test_ctl_refuses_lines_with_newlines(self):
        with self.assertRaises(ValueError): otherhome.ctl(os.path.join(self.t, "x"), "status\nlid closed")


if __name__ == "__main__":
    unittest.main()


class RealStart(Tmp):
    """runtime.Real for the Other home with the session replaced by a recorder (no sway on the test host)."""
    def setUp(self):
        super().setUp()
        import runtime
        self.rt = runtime
        self.run = os.path.join(self.t, "run"); self._old = runtime.RUN; runtime.RUN = self.run
        self.addCleanup(lambda: setattr(runtime, "RUN", self._old))
        self.sent = []
        outer = self
        class R(runtime.Real):
            def _exec(self, cmd):
                outer.sent.append(cmd)
                return type("P", (), {"returncode": 0, "stderr": "", "stdout": ""})()
            def _own(self, path): pass
        self.real = R(MODES, self.storage, log=lambda *a: None)

    def test_write_config_refuses_without_firmware_and_starts_nothing(self):
        with self.assertRaises(modelib.SwitchError) as c: self.real.write_config("other", None)
        self.assertIn("other/mlc01", str(c.exception)); self.assertEqual(self.sent, [])

    def test_start_runs_other_with_the_store_the_menu_and_the_control_env(self):
        fw(self.mlc, "JP")
        self.real.write_config("other", None); self.real.start("other", None)
        cmd = self.sent[0]
        for want in ("--title-id 0005001010040000", f"--mlc {self.mlc}", "--return-to-menu", "XDG_CONFIG_HOME=", "ETERNALOS_CTL=" + self.run + "/other.sock", "other.log"):
            self.assertIn(want, cmd)
        self.assertTrue(os.path.isfile(os.path.join(self.storage, "eternalos/states/other/config/Other/settings.xml")))
        with open(os.path.join(self.run, "launch.json")) as f: info = json.load(f)
        self.assertEqual((info["mode"], info["title_id"]), ("other", "0005001010040000"))

    def test_region_preference_from_the_environment(self):
        fw(self.mlc, "US"); fw(self.mlc, "EU")
        os.environ["ETERNALOS_OTHER_REGION"] = "EU"; self.addCleanup(os.environ.pop, "ETERNALOS_OTHER_REGION", None)
        self.real.write_config("other", None); self.real.start("other", None)
        self.assertIn("--title-id 0005001010040200", self.sent[0])

    def test_a_failed_exec_is_a_switch_error(self):
        fw(self.mlc)
        self.real.write_config("other", None)
        self.real._exec = lambda cmd: type("P", (), {"returncode": 1, "stderr": "no session", "stdout": ""})()
        with self.assertRaises(modelib.SwitchError): self.real.start("other", None)


class KeeperGate(Tmp):
    """The mode keeper beats for a Other session only until the patched Other says it beats itself."""
    def setUp(self):
        super().setUp()
        import runtime, agent
        self.rt, self.agent = runtime, agent
        self.run = os.path.join(self.t, "run"); os.makedirs(self.run)
        self._old = runtime.RUN; runtime.RUN = self.run
        self.addCleanup(lambda: setattr(runtime, "RUN", self._old))
        self._pids = runtime.pids; runtime.pids = lambda name: [4242] if name == MODES["other"]["process"] else []
        self.addCleanup(lambda: setattr(runtime, "pids", self._pids))

    def test_the_watched_process_is_other_in_the_other_home(self):
        self.assertEqual(self.agent.emulator_process({"mode": "other"}), "other")
        self.assertEqual(self.agent.emulator_process({"mode": "3ds"}), MODES["melonds"]["process"])

    def test_stock_other_gets_the_stand_in_beat_a_patched_one_beats_itself(self):
        a = self.agent.Agent.__new__(self.agent.Agent)
        self.assertFalse(a.self_beating({"mode": "other"}))
        with open(os.path.join(self.run, "other-status.json"), "w") as f: json.dump({"pid": 4242, "ts": int(time.time() * 1000)}, f)
        self.assertTrue(a.self_beating({"mode": "other"}))
        with open(os.path.join(self.run, "other-status.json"), "w") as f: json.dump({"pid": 4242, "ts": int(time.time() * 1000) - 9000}, f)
        self.assertFalse(a.self_beating({"mode": "other"}))      # a stale file (hung or gone) never counts

    def test_melonds_gate_is_unchanged(self):
        a = self.agent.Agent.__new__(self.agent.Agent)
        self.assertFalse(a.self_beating({"mode": "ds"}))        # no melonds-status.json


class Origin(KeeperGate):
    """Slice 2: a title running inside the Other Menu makes `other` the recorded origin, so HOME / Return (eternalos-mode return) restarts the menu and a
    crash restart after a game lands in the menu, not in a blank home. Back at the menu the origin is spent."""
    def status(self, **kw):
        d = {"pid": 4242, "ts": int(time.time() * 1000), "title_running": True, "in_menu": False, "title_id": "00050000dc0dc8a0"}
        with open(os.path.join(self.run, "other-status.json"), "w") as f: json.dump(dict(d, **kw), f)

    def agent_obj(self):
        a = self.agent.Agent.__new__(self.agent.Agent); a.storage = self.storage; return a

    def test_other_is_an_origin_that_returns_to_the_other_home(self):
        self.assertTrue(modelib.valid_origin("other"))
        p = modelib.return_plan("other", "other", MODES)
        self.assertEqual((p["origin"], p["mode"], p["game"], p["label"]), ("other", "other", None, "Return to Other Menu"))

    def test_return_from_a_running_title_switches_to_the_other_home(self):
        self.assertEqual(modelib.next_switch("return", None, None, "other", "other", MODES)[:2], ("other", None))

    def test_a_crash_restart_with_the_origin_on_record_boots_the_menu(self):
        # --boot into the Other home after a game died: the origin's home (a fresh menu), and the record is spent
        self.assertEqual(modelib.next_switch("other", None, None, "other", "other", MODES, boot=True), ("other", None, None))

    def test_a_title_in_the_menu_records_the_origin_and_the_menu_clears_it(self):
        a = self.agent_obj()
        self.status(); a.sync_origin({"mode": "other"})
        self.assertEqual(self.rt.read_origin(self.storage), "other")
        self.status(in_menu=True, title_id="0005001010040100"); a.sync_origin({"mode": "other"})
        self.assertIsNone(self.rt.read_origin(self.storage))

    def test_other_origins_and_other_homes_are_left_alone(self):
        a = self.agent_obj()
        self.rt.write_origin(self.storage, "dscart", self.rt.modelib.return_plan("dscart", "ds", MODES))
        self.status(in_menu=True); a.sync_origin({"mode": "other"})
        self.assertEqual(self.rt.read_origin(self.storage), "dscart")       # only a "other" origin is cleared
        self.status(); a.sync_origin({"mode": "ds"})
        self.assertEqual(self.rt.read_origin(self.storage), "dscart")       # and only Other's session writes one

    def test_a_stock_or_stale_other_changes_nothing(self):
        a = self.agent_obj()
        a.sync_origin({"mode": "other"})                                       # no status file
        self.assertIsNone(self.rt.read_origin(self.storage))
        self.status(ts=int(time.time() * 1000) - 9000); a.sync_origin({"mode": "other"})
        self.assertIsNone(self.rt.read_origin(self.storage))

    def test_the_origin_survives_for_eternalos_mode_when_other_is_started_with_one(self):
        # eternalos-mode records an origin for a Other start too (a title started from another home), like melonDS and RetroArch
        src = open(os.path.join(HERE, "..", "eternalos-mode")).read()
        self.assertIn('("melonds", "retroarch", "other")', src)


class RefreshHook(Tmp):
    """games/other.refresh_running: after an install or removal the library tells a running patched Other to rescan its title list."""
    def serve(self, sock, reply):
        import socket, threading
        s = socket.socket(socket.AF_UNIX); s.bind(sock); s.listen(1); got = []
        def run():
            c, _ = s.accept(); got.append(c.makefile().readline().strip()); c.sendall(reply); c.close(); s.close()
        threading.Thread(target=run, daemon=True).start()
        return got

    def test_sends_refresh_to_the_control_line(self):
        sys.path.insert(0, os.path.join(HERE, "..", ".."))
        from games import other as W_
        sock = os.path.join(self.t, "other.sock"); got = self.serve(sock, b'{"ok":true}\n')
        self.assertTrue(W_.refresh_running(sock))
        self.assertEqual(got, ["refresh"])

    def test_nobody_listening_is_quiet_false(self):
        from games import other as W_
        self.assertFalse(W_.refresh_running(os.path.join(self.t, "none.sock")))

    def test_a_other_that_does_not_know_refresh_is_false(self):
        from games import other as W_
        sock = os.path.join(self.t, "old.sock"); self.serve(sock, b'{"ok":false,"error":"bad_command"}\n')
        self.assertFalse(W_.refresh_running(sock))
