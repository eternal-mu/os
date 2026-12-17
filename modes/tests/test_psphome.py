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
        self.assertEqual(psphome.network_settings({"net.wifi": "x"}), {"EnableWlan": "False"})      # offline for now; the settings work replaces this one function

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


class ModeEntry(unittest.TestCase):
    def test_the_psp_home_is_defined(self):
        m = MODES["modes"]["psp"]
        self.assertEqual(m["emulator"], "ppsspp"); self.assertEqual(m["label"], "PSP"); self.assertTrue(m.get("optional"))
        self.assertEqual(m["games"], [])
        self.assertEqual(MODES["origins"]["psp"], {"mode": "psp", "label": "Return to the PSP menu"})

    def test_it_is_off_until_the_updater_is_there(self):
        with tempfile.TemporaryDirectory() as t:
            h = {x["id"]: x for x in homes.status(MODES, [t])}["psp"]
            self.assertFalse(h["enabled"]); self.assertEqual(h["missing"], ["updater"])
            p = os.path.join(t, MODES["modes"]["psp"]["files"]["updater"]); os.makedirs(os.path.dirname(p))
            with open(p, "wb") as f: f.write(b"\0PBP"); f.truncate(2 * MIB)
            self.assertTrue({x["id"]: x for x in homes.status(MODES, [t])}["psp"]["enabled"])

    def test_it_never_makes_setup_ready_alone(self):
        hs = [{"id": "psp", "enabled": True}]
        self.assertFalse(homes.ready(hs, MODES))


class RealRuntime(Scratch):
    """modes/common/runtime.py Real with PPSSPP: what runs, how it stops, its prepare/config/start and the window."""
    def setUp(self):
        super().setUp()
        import runtime
        self.rt = runtime
        self.saved = (runtime.swaymsg, runtime.pids, runtime.alive, runtime.RUN, psphome.ctl, runtime.outputs)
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
        a = self.ag.Agent(self.root); self.assertTrue(a.beat()); self.assertEqual(self.beats, [])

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
        c = self.Ctl("azahar"); ml.switch("psp", MODES, c)
        self.assertEqual(c.log, [("stop", "azahar"), ("prepare", "psp"), ("config", "psp", None), ("start", "psp", None), ("mode", "psp"), ("agent", True)])

    def test_from_psp_back_to_3ds(self):
        c = self.Ctl("ppsspp"); ml.switch("3ds", MODES, c)
        self.assertEqual(c.log, [("agent", False), ("stop", "ppsspp"), ("start", "3ds", None), ("mode", "3ds")])

    def test_psp_takes_no_game_yet(self):
        with self.assertRaises(ml.SwitchError): ml.switch("psp", MODES, self.Ctl(), game="/g/a.iso")

    def test_missing_updater_refuses_before_stopping_anything(self):
        c = self.Ctl("azahar")
        with self.assertRaises(ml.SwitchError): ml.switch("psp", MODES, c, missing=lambda m: ["updater"])
        self.assertEqual(c.log, [])

    def test_a_prepare_that_refuses_stops_the_start(self):
        c = self.Ctl("azahar")
        def refuse(mode): raise ml.SwitchError("no good")
        c.prepare = refuse
        with self.assertRaises(ml.SwitchError): ml.switch("psp", MODES, c)
        self.assertNotIn("start", [x[0] for x in c.log])


if __name__ == "__main__":
    unittest.main()
