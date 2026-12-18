"""DSperate as the DSi home (modes/common/dsperatehome.py, dsperateshim.py, docs/dsperate-home.md): the backend pick, the private NAND copy, the command line and settings,
and the supervisor shim against a fake DSperate that speaks the OSPERATE contract.   python3 -m unittest modes.tests.test_dsperate"""
import json, os, signal, socket, sys, tempfile, textwrap, time, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "common"))
import dsperatehome as dh, dsperateshim as shim, modelib as ml, workcopy  # noqa: E402

MODES = ml.load_modes()
CAPS = {"dsperate-dsi", "psp-home"}


class Pick(unittest.TestCase):
    def test_default_is_melonds_whatever_the_device_offers(self):
        self.assertEqual(MODES["modes"]["dsi"]["home_backend"], "melonds")
        self.assertEqual(dh.pick(MODES, {}, CAPS), "melonds")
        self.assertEqual(dh.pick(MODES, {"dsi.home_backend": "melonds"}, CAPS), "melonds")

    def test_the_setting_flips_it_on_a_capable_device(self):
        self.assertEqual(dh.pick(MODES, {"dsi.home_backend": "dsperate"}, CAPS), "dsperate")

    def test_modes_json_default_can_be_dsperate_and_the_setting_still_wins(self):
        m = json.loads(json.dumps(MODES)); m["modes"]["dsi"]["home_backend"] = "dsperate"
        self.assertEqual(dh.pick(m, {}, CAPS), "dsperate")
        self.assertEqual(dh.pick(m, {"dsi.home_backend": "melonds"}, CAPS), "melonds")

    def test_never_dsperate_without_the_capability_or_the_section(self):
        s = {"dsi.home_backend": "dsperate"}
        self.assertEqual(dh.pick(MODES, s, set()), "melonds")
        self.assertEqual(dh.pick(MODES, s, {"psp-home"}), "melonds")
        self.assertEqual(dh.pick(MODES, s, None), "melonds")
        stripped = {k: v for k, v in MODES.items() if k != "dsperate"}      # what an image for another device carries
        self.assertEqual(dh.pick(stripped, s, CAPS), "melonds")

    def test_the_bench_env_wins_over_the_stored_setting_but_not_over_the_gate(self):
        os.environ["ETERNALOS_DSI_HOME_BACKEND"] = "dsperate"
        try:
            self.assertEqual(dh.pick(MODES, {}, CAPS), "dsperate"); self.assertEqual(dh.pick(MODES, {}, set()), "melonds")
            os.environ["ETERNALOS_DSI_HOME_BACKEND"] = "bogus"; self.assertEqual(dh.pick(MODES, {}, CAPS), "melonds")
        finally: os.environ.pop("ETERNALOS_DSI_HOME_BACKEND")

    def test_junk_is_melonds(self):
        for v in ("", "DSperate", None, 3, ["dsperate"], "other"):
            self.assertEqual(dh.pick(MODES, {"dsi.home_backend": v}, CAPS), "melonds", repr(v))
        self.assertEqual(dh.pick(None, {"dsi.home_backend": "dsperate"}, CAPS), "melonds")

    def test_only_the_dsi_menu_itself_runs_on_dsperate(self):
        self.assertEqual(dh.engine_for("dsi", None, "dsperate"), "dsperate")
        for mode, game in (("dsi", "/g/a.nds"), ("dsi", "/usr/share/eternalos/applets/eternalos-settings-dsi.nds"), ("ds", None), ("twilight", None), ("3ds", None), ("retro", None)):
            self.assertIsNone(dh.engine_for(mode, game, "dsperate"), (mode, game))
        self.assertIsNone(dh.engine_for("dsi", None, "melonds"))

    def test_the_applet_reached_from_the_dsperate_home_is_not_native(self):
        plan = {"origin": None, "mode": "dsi", "game": None, "label": None, "native": True}
        self.assertFalse(dh.home_plan(plan, "dsperate", "dsi", "/x/eternalos-settings-dsi.nds")["native"])
        self.assertTrue(dh.home_plan(plan, "melonds", "dsi", "/x/eternalos-settings-dsi.nds")["native"])
        self.assertTrue(dh.home_plan(plan, "dsperate", "dsi", None)["native"])
        self.assertTrue(plan["native"])      # a copy, never the caller's dict

    def test_the_gate_and_the_schema_agree_on_the_setting(self):
        sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
        import schema
        self.assertEqual(dh.SETTING, "dsi.home_backend")
        self.assertEqual(schema.DSI_HOME_BACKENDS, list(dh.BACKENDS))
        self.assertEqual(schema.KEYS[dh.SETTING][3], MODES["modes"]["dsi"]["home_backend"])


class Files(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.st = self.t.name
        self.sysd = f"{self.st}/eternalos/system"
        for rel, n in (("dsi/nand.bin", workcopy.MIN_NAND + 4096), ("dsi/firmware.bin", 131072), ("ds/bios9.bin", 4096), ("ds/bios7.bin", 16384), ("dsi/bios9i.bin", 65536), ("dsi/bios7i.bin", 65536)):
            os.makedirs(os.path.dirname(f"{self.sysd}/{rel}"), exist_ok=True)
            with open(f"{self.sysd}/{rel}", "wb") as f: f.write(bytes([n % 251]) * n)
        self.user = {rel: open(f"{self.sysd}/{rel}", "rb").read() for rel in ("dsi/nand.bin", "dsi/firmware.bin")}

    def tearDown(self): self.t.cleanup()

    def test_dsperate_gets_its_own_nand_and_firmware_and_no_tiles(self):
        d = dh.mode_def(MODES)
        self.assertEqual(d["tiles"], []); self.assertEqual(MODES["modes"]["dsi"]["workcopy"], "state/dsi/nand.bin")      # melonDS' entry untouched
        r = workcopy.prepare("dsi", MODES, self.st, m=d, run=lambda a: self.fail("no importer for DSperate's copy"))
        self.assertEqual(r["path"], dh.paths(MODES, self.st)["nand"]); self.assertTrue(r["copied"])
        fw = workcopy.prepare_firmware("dsi", MODES, self.st, m=d)
        self.assertEqual(fw, dh.paths(MODES, self.st)["firmware"])
        self.assertEqual(open(r["path"], "rb").read(), self.user["dsi/nand.bin"]); self.assertEqual(open(fw, "rb").read(), self.user["dsi/firmware.bin"])
        self.assertFalse(os.path.exists(f"{self.st}/eternalos/state/dsi/nand.bin"))      # melonDS' own copy is not made here
        for rel in self.user: self.assertEqual(open(f"{self.sysd}/{rel}", "rb").read(), self.user[rel])      # the user's files are only read

    def test_a_missing_or_empty_nand_is_refused_before_anything_is_written(self):
        os.remove(f"{self.sysd}/dsi/nand.bin")
        with self.assertRaises(workcopy.WorkcopyError): workcopy.prepare("dsi", MODES, self.st, m=dh.mode_def(MODES))
        open(f"{self.sysd}/dsi/nand.bin", "wb").close()
        with self.assertRaises(workcopy.WorkcopyError): workcopy.prepare("dsi", MODES, self.st, m=dh.mode_def(MODES))
        self.assertFalse(os.path.exists(f"{self.st}/eternalos/{dh.WORK}"))

    def test_the_copy_is_never_the_users_own_file(self):
        d = dict(dh.mode_def(MODES), workcopy="system/dsi/nand.bin")
        with self.assertRaises(workcopy.WorkcopyError): workcopy.prepare("dsi", MODES, self.st, m=d)
        d = dict(dh.mode_def(MODES), fwcopy="system/dsi/firmware.bin")
        with self.assertRaises(workcopy.WorkcopyError): workcopy.prepare_firmware("dsi", MODES, self.st, m=d)
        for rel in self.user: self.assertEqual(open(f"{self.sysd}/{rel}", "rb").read(), self.user[rel])

    def test_the_command_line_reads_the_users_bios_and_our_copies(self):
        a = dh.argv(MODES, self.st); p = dh.paths(MODES, self.st)
        self.assertEqual(a[0], "/opt/dsperate/dsperate")
        for flag, want in (("--dsi-nand", p["nand"]), ("--firmware", p["firmware"]), ("--bios9", f"{self.sysd}/ds/bios9.bin"), ("--bios7i", f"{self.sysd}/dsi/bios7i.bin"), ("--config", p["ini"]),
                           ("--saves", p["saves"]), ("--states", p["states"])):
            self.assertEqual(a[a.index(flag) + 1], want, flag)
        for flag in ("--dsi-mode", "--dual-window"): self.assertIn(flag, a)
        self.assertNotIn(f"{self.sysd}/dsi/nand.bin", a)      # never the user's NAND
        self.assertNotIn(f"{self.sysd}/dsi/firmware.bin", a)

    def test_the_ini_turns_the_supervisor_only_takeovers_off_and_keeps_the_rest(self):
        t = dh.ini_text("[video]\nscale = 3\n[emu]\nhost_leds = on\nspeed = 100\n")
        self.assertIn("scale = 3", t); self.assertIn("speed = 100", t); self.assertNotIn("host_leds = on", t)
        for line in ("jack = off", "host_backlight = off", "host_leds = off", "rtc_system_clock = false"): self.assertIn(line, t)
        self.assertEqual(dh.ini_text(None), dh.ini_text(""))
        self.assertEqual(dh.ini_text(dh.ini_text()), dh.ini_text())      # idempotent


FAKE = textwrap.dedent('''
    import json, os, socket, sys
    fd = int(os.environ["OSPERATE_CONTROL"])
    s = socket.socket(fileno=fd)
    script = json.loads(os.environ["FAKE_SCRIPT"])
    out = []
    for step in script:
        if "send" in step:
            s.send(step["send"].encode()); out.append(s.recv(16384).decode())
        if "write_next" in step:
            open(os.path.join(os.environ["OSPERATE_RUN"], "next"), "w").write(step["write_next"])
        if "sleep" in step:
            import time; time.sleep(step["sleep"])
    open(os.environ["FAKE_OUT"], "a").write(json.dumps({"replies": out, "argv": sys.argv[1:], "env": [os.environ.get("OSPERATE"), os.environ.get("OSPERATE_RUN")]}) + "\\n")
    sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
''')


class FakeSb:
    """sysbridge, as the shim sees it: records calls, answers from a table."""
    def __init__(self, **answers): self.calls, self.answers = [], answers

    def __call__(self, cmd, **kw):
        self.calls.append((cmd, kw))
        a = self.answers.get(cmd)
        return a(kw) if callable(a) else a if cmd in self.answers else {"ok": True, "result": {}}

    def names(self): return [c for c, _ in self.calls]


class ShimBase(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = self.t.name
        self.fake = f"{self.d}/fake.py"; open(self.fake, "w").write(FAKE)
        self.out = f"{self.d}/out.jsonl"; self.run_dir = f"{self.d}/run/dsperate"
        self.crashes, self.logs = [], []

    def tearDown(self): self.t.cleanup()

    def shim(self, script, exit_code=0, sb=None, **kw):
        os.environ["FAKE_SCRIPT"] = json.dumps(script); os.environ["FAKE_OUT"] = self.out; os.environ["FAKE_EXIT"] = str(exit_code)
        self.sb = sb or FakeSb()
        kw.setdefault("beat_every", 0.1); kw.setdefault("tick", 0.05); kw.setdefault("exe_len", 2)
        return shim.Shim([sys.executable, self.fake, "--home"], self.run_dir, sb=self.sb, log=self.logs.append, record_crash=self.crashes.append, **kw)

    def runs(self):
        try: return [json.loads(l) for l in open(self.out)]
        except OSError: return []


class ShimContract(ShimBase):
    def test_the_child_gets_the_contract_and_its_exit_code_comes_back(self):
        s = self.shim([], exit_code=0)
        self.assertEqual(s.run(), 0)
        r = self.runs()[0]
        self.assertEqual(r["env"], ["1", self.run_dir]); self.assertEqual(r["argv"], ["--home"])
        self.assertEqual(self.crashes, [])

    def test_a_crash_code_is_passed_on_and_recorded(self):
        s = self.shim([], exit_code=3)
        self.assertEqual(s.run(), 3); self.assertEqual(self.crashes, [3]); self.assertEqual(len(self.runs()), 1)

    def test_unknown_requests_answer_unknown(self):
        s = self.shim([{"send": "card-status"}, {"send": "frobnicate\nx"}])
        s.run()
        self.assertEqual(self.runs()[0]["replies"], ["unknown", "unknown"])

    def test_power_off_asks_the_system_and_does_not_relaunch(self):
        asked = []
        s = self.shim([], exit_code=70, power_off=lambda: asked.append(1) or False)
        self.assertEqual(s.run(), 0); self.assertEqual(asked, [1]); self.assertEqual(len(self.runs()), 1); self.assertEqual(self.crashes, [])

    def test_power_off_goes_through_sysbridge(self):
        os.environ.pop("ETERNALOS_DSPERATE_POWEROFF", None)
        s = self.shim([], exit_code=70)
        s.power_off = lambda: bool((s.sb("power.off") or {}).get("ok")) and False      # no 60 s wait in the test
        s.run()
        self.assertIn("power.off", self.sb.names())

    def test_power_off_can_be_logged_instead_of_done(self):
        os.environ["ETERNALOS_DSPERATE_POWEROFF"] = "log"
        try:
            s = self.shim([], exit_code=70); s.clock = lambda c=iter(range(0, 10 ** 6, 40)): next(c)      # the 60 s wait runs out at once
            s.run()
        finally: os.environ.pop("ETERNALOS_DSPERATE_POWEROFF")
        self.assertNotIn("power.off", self.sb.names()); self.assertTrue(any("logged only" in l for l in self.logs))

    def test_relaunch_reads_the_next_file_then_the_home_again(self):
        s = self.shim([{"write_next": "--ds-mode\n/g/a.nds\n"}], exit_code=72)
        n = {"i": 0}
        real = s.run_once
        def once(argv):
            n["i"] += 1
            if n["i"] == 2: os.environ["FAKE_EXIT"] = "0"
            return real(argv)
        s.run_once = once
        self.assertEqual(s.run(), 0)
        r = self.runs()
        self.assertEqual([x["argv"] for x in r], [["--home"], ["--ds-mode", "/g/a.nds"]])

    def test_relaunch_without_next_starts_the_home_again(self):
        s = self.shim([], exit_code=72)
        n = {"i": 0}; real = s.run_once
        def once(argv):
            n["i"] += 1
            if n["i"] == 2: os.environ["FAKE_EXIT"] = "0"
            return real(argv)
        s.run_once = once
        s.run()
        self.assertEqual([x["argv"] for x in self.runs()], [["--home"], ["--home"]])

    def test_a_relaunch_loop_ends(self):
        s = self.shim([], exit_code=72)
        self.assertEqual(s.run(), 1); self.assertEqual(len(self.runs()), shim.RELAUNCH_MAX + 1)

    def test_next_argv_never_takes_argv0_from_the_file(self):
        s = self.shim([])
        os.makedirs(self.run_dir); open(f"{self.run_dir}/next", "w").write("/bin/sh\n-c\nx\n")
        self.assertEqual(s.next_argv(), [sys.executable, self.fake, "/bin/sh", "-c", "x"])      # the binary is ours, the file only adds arguments


class ShimSleep(ShimBase):
    def test_suspend_waits_out_the_systems_own_sleep(self):
        states = iter(["sleeping", "sleeping", "awake"])
        sb = FakeSb(**{"sleep.status": lambda kw: {"ok": True, "result": {"state": next(states)}}})
        s = self.shim([{"send": "suspend"}], sb=sb)
        import time as _t; real = _t.sleep; _t.sleep = lambda x: real(min(x, 0.01))
        try: s.run()
        finally: _t.sleep = real
        self.assertEqual(self.runs()[0]["replies"], ["resumed"])
        self.assertEqual(sb.names().count("power.sleep"), 1); self.assertGreaterEqual(sb.names().count("sleep.status"), 3)

    def test_the_bench_can_ask_for_a_short_deep_sleep_timer(self):
        os.environ["ETERNALOS_DSPERATE_SLEEP_DEEP_S"] = "25"
        try: s = self.shim([{"send": "suspend"}], sb=FakeSb(**{"sleep.status": {"ok": True, "result": {"state": "awake"}}})); s.run()
        finally: os.environ.pop("ETERNALOS_DSPERATE_SLEEP_DEEP_S")
        self.assertEqual([kw for c, kw in s.sb.calls if c == "power.sleep"], [{"deep_after_s": 25}])

    def test_a_suspend_the_system_just_did_is_not_done_twice(self):
        offs = iter([0.0, 100.0])      # the second look: 100 s of suspend since the first
        s = self.shim([{"send": "suspend"}], offset=lambda: next(offs, 100.0))
        s.run()
        self.assertEqual(self.runs()[0]["replies"], ["resumed"]); self.assertNotIn("power.sleep", self.sb.names())

    def test_no_sysbridge_is_a_failed_suspend_not_a_resume(self):
        s = self.shim([{"send": "suspend"}], sb=FakeSb(**{"power.sleep": None}))
        s.run()
        self.assertEqual(self.runs()[0]["replies"], ["failed"])

    def test_the_sleep_poll_refuses_a_save_at_once(self):
        sb = FakeSb(**{"app.poll": {"ok": True, "result": {"want": {"op": "save", "seq": 4}}}})
        s = self.shim([{"sleep": 1.2}], sb=sb); s.run()
        acks = [kw for c, kw in sb.calls if c == "app.ack"]
        self.assertTrue(acks); self.assertEqual((acks[0]["seq"], acks[0]["ok"]), (4, False))

    def test_an_old_sysbridge_without_the_poll_is_left_alone(self):
        sb = FakeSb(**{"app.poll": {"ok": False, "error": "unknown_cmd"}})
        s = self.shim([{"sleep": 1.6}], sb=sb); s.run()
        self.assertEqual(sb.names().count("app.poll"), 1)      # backed off for 10 s


class ShimBeat(ShimBase):
    def test_it_beats_while_dsperate_works_and_stops_when_it_hangs(self):
        n = {"cpu": 0}
        def cpu(pid): n["cpu"] += 1; return n["cpu"]
        s = self.shim([{"sleep": 1.0}], cpu=cpu); s.run()
        self.assertGreaterEqual(self.sb.names().count("app.beat"), 10)
        s2 = self.shim([{"sleep": 1.0}], cpu=lambda pid: 5, beat_every=1.0)      # CPU time never moves
        s2.clock = lambda t0=time.monotonic(): (time.monotonic() - t0) * 100      # the 30 s hang limit passes in 0.3 s
        self.sb = s2.sb = FakeSb(); s2.run()
        self.assertLess(s2.sb.names().count("app.beat"), 10)      # stopped after ~0.3 s of the 1 s the child ran

    def test_an_unreadable_proc_fails_open(self):
        s = self.shim([{"sleep": 0.8}], cpu=lambda pid: None); s.run()
        self.assertGreaterEqual(self.sb.names().count("app.beat"), 3)

    def test_a_request_in_flight_counts_as_progress(self):
        s = self.shim([]); s.proc = type("P", (), {"pid": 1})(); s.cpu = lambda p: 5; s.clock = lambda: 1000.0
        s.last_cpu, s.last_move = 5, 0.0
        self.assertFalse(s.progress()); s.busy = 1; self.assertTrue(s.progress())


class ShimStop(ShimBase):
    def test_sigterm_style_stop_ends_without_relaunch_or_crash_record(self):
        s = self.shim([{"sleep": 30}], exit_code=72)
        import threading
        threading.Timer(0.6, s.stop).start()
        t0 = time.time(); rc = s.run()
        self.assertEqual(rc, 0); self.assertLess(time.time() - t0, 10); self.assertEqual(self.crashes, [])


class ShimWifi(ShimBase):
    NETS = [{"ssid": 'Home "5G"', "signal": 80, "security": "wpa2"}, {"ssid": "Cafe", "signal": 40, "security": "open"}, {"ssid": "New", "signal": 55, "security": "wpa3"},
            {"ssid": "tab\tname", "signal": 30, "security": "wep"}, {"ssid": "", "signal": 10, "security": "open"}]

    def test_status_connected_off_and_unavailable(self):
        for ans, want in (({"ok": True, "result": {"enabled": True, "linked": True, "ssid": "Home", "ip": "192.0.2.3"}}, "connected\tHome\t192.0.2.3"),
                          ({"ok": True, "result": {"enabled": True, "linked": False, "ssid": None}}, "off"), (None, "unknown")):
            s = self.shim([]); s.sb = FakeSb(**{"wifi.status": ans})
            self.assertEqual(s.handle(b"wifi-status").decode(), want)

    def test_scan_lines_are_signal_security_ssid_with_wpa_escapes(self):
        s = self.shim([]); s.sb = FakeSb(**{"wifi.scan": {"ok": True, "result": {"networks": self.NETS}}, "wifi.status": {"ok": True, "result": {"enabled": True}}})
        lines = s.handle(b"wifi-scan").decode().split("\n")
        self.assertEqual(lines[0], "ok")
        self.assertEqual(lines[1:], ['80\twpa\tHome \\"5G\\"', "40\topen\tCafe", "55\tsae\tNew", "30\twep\ttab\\x09name"])      # the empty name is dropped

    def test_scan_with_the_radio_off_or_no_sysbridge(self):
        s = self.shim([]); s.sb = FakeSb(**{"wifi.status": {"ok": True, "result": {"enabled": False}}})
        self.assertEqual(s.handle(b"wifi-scan"), b"failed\tradio")
        s.sb = FakeSb(**{"wifi.status": {"ok": True, "result": {"enabled": True}}, "wifi.scan": None})
        self.assertEqual(s.handle(b"wifi-scan"), b"failed")

    def test_join_unescapes_maps_security_and_answers_joined_with_the_address(self):
        s = self.shim([])
        s.sb = FakeSb(**{"wifi.join": {"ok": True, "result": {"slot": 1, "linked": True}}, "wifi.status": {"ok": True, "result": {"ip": "192.0.2.9"}}})
        self.assertEqual(s.handle('wifi-join\nHome \\"5G\\"\nhunter22secret\nwpa'.encode()), b"joined\t192.0.2.9")
        c = [kw for n, kw in s.sb.calls if n == "wifi.join"][0]
        self.assertEqual((c["ssid"], c["security"], c["passphrase"]), ('Home "5G"', "wpa2", "hunter22secret"))
        s.sb = FakeSb(**{"wifi.join": {"ok": True, "result": {"linked": True}}, "wifi.status": {"ok": True, "result": {"ip": "1.1.1.1"}}})
        s.handle(b"wifi-join\nNew\npassw0rd!!\nsae")
        self.assertEqual([kw for n, kw in s.sb.calls if n == "wifi.join"][0]["security"], "wpa3")

    def test_join_failures_use_the_words_dsperate_knows(self):
        s = self.shim([])
        for ans, want in (({"ok": True, "result": {"linked": False, "error": "bad_password"}}, b"failed\tauth"), ({"ok": True, "result": {"linked": False}}, b"failed\tnoanswer"),
                          ({"ok": False, "error": "rfkill"}, b"failed\tradio"), ({"ok": False, "error": "bad_value"}, b"failed\tpassphrase"), (None, b"unknown")):
            s.sb = FakeSb(**{"wifi.join": ans}); self.assertEqual(s.handle(b"wifi-join\nX\npassw0rd!!\nwpa"), want)
        self.assertEqual(s.handle(b"wifi-join\nX"), b"failed\tnoanswer")      # a short request

    def test_the_passphrase_is_never_logged(self):
        s = self.shim([]); s.sb = FakeSb(**{"wifi.join": RuntimeError("boom hunter22secret")})
        def boom(cmd, **kw): raise RuntimeError("hunter22secret")
        s.sb = boom
        self.assertEqual(s.handle(b"wifi-join\nX\nhunter22secret\nwpa"), b"unknown")
        self.assertFalse(any("hunter22secret" in l for l in self.logs)); self.assertTrue(self.logs)

    def test_ssid_escapes_round_trip(self):
        for name in ('plain', 'a"b', "a\\b", "t\tab", "line\nbreak", "ünï", "\x1bx"):
            self.assertEqual(shim.unesc_ssid(shim.esc_ssid(name)), name)
        self.assertEqual(shim.unesc_ssid("a\\x41\\n"), "aA\n")
        self.assertEqual(shim.unesc_ssid("bad\\xZZ"), "bad\\xZZ")


class Wiring(Files):
    """modelib.switch, runtime.Real and the keeper with DSperate as the DSi home (no sway on the test host: the session is a recorder)."""
    def setUp(self):
        super().setUp()
        import runtime, sbclient, homes
        self.rt, self.homes = runtime, homes
        for n in ("pids", "alive"): self.addCleanup(setattr, runtime, n, getattr(runtime, n))
        self.run = os.path.join(self.st, "run"); self._run = runtime.RUN; runtime.RUN = self.run
        self.addCleanup(lambda: setattr(runtime, "RUN", self._run))
        self.settings = {}
        self._s = sbclient.settings; sbclient.settings = lambda *a, **k: dict(self.settings)
        self.addCleanup(lambda: setattr(sbclient, "settings", self._s))
        self._caps = homes.capabilities; homes.capabilities = lambda *a, **k: set(CAPS)
        self.addCleanup(lambda: setattr(homes, "capabilities", self._caps))
        self.binary = os.path.join(self.st, "dsperate"); open(self.binary, "w").close()
        self.modes = json.loads(json.dumps(MODES)); self.modes["dsperate"]["binary"] = self.binary
        self.sent = []; outer = self

        class R(runtime.Real):
            def _exec(self, cmd): outer.sent.append(cmd); return type("P", (), {"returncode": 0, "stderr": "", "stdout": ""})()
            def _own(self, path): outer.owned.append(path)
        self.owned = []
        self.real = R(self.modes, self.st, log=lambda *a: None)

    def test_engine_is_dsperate_only_for_the_dsi_menu_with_the_setting_on(self):
        self.assertEqual(self.real.engine("dsi", None), "melonds")      # default
        self.settings["dsi.home_backend"] = "dsperate"
        self.assertEqual(self.real.engine("dsi", None), "dsperate")
        for mode, game in (("dsi", "/g/a.nds"), ("ds", None), ("twilight", None), ("3ds", None)): self.assertNotEqual(self.real.engine(mode, game), "dsperate", (mode, game))
        self.homes.capabilities = lambda *a, **k: {"psp-home"}
        self.assertEqual(self.real.engine("dsi", None), "melonds")      # the device does not list it
        self.homes.capabilities = lambda *a, **k: set(CAPS); os.remove(self.binary)
        self.assertEqual(self.real.engine("dsi", None), "melonds")      # no binary in the image: the DSi Menu still starts

    def test_a_dsi_game_stays_on_melonds_even_when_the_home_is_dsperate(self):
        self.settings["dsi.home_backend"] = "dsperate"
        self.assertEqual(self.real.engine("dsi", "/g/a.nds"), "melonds")

    def test_switch_prepares_its_own_copies_then_writes_the_ini_then_starts_and_beats(self):
        self.settings["dsi.home_backend"] = "dsperate"
        calls = []
        class C(self.rt.Real):
            pass
        real = self.real
        orig = {n: getattr(real, n) for n in ("prepare_dsperate", "write_config", "start", "set_mode", "agent", "stop")}
        for n in orig: setattr(real, n, (lambda n: lambda *a: (calls.append(n), orig[n](*a) if n in ("prepare_dsperate", "write_config", "start") else None)[1])(n))
        real.current_running = lambda: None
        ml.switch("dsi", self.modes, real)
        self.assertEqual(calls, ["prepare_dsperate", "write_config", "start", "set_mode", "agent"])
        p = dh.paths(self.modes, self.st)
        for f in (p["nand"], p["firmware"], p["ini"]): self.assertTrue(os.path.isfile(f), f)
        self.assertFalse(os.path.exists(f"{self.st}/eternalos/state/dsi/nand.bin"))
        cmd = self.sent[0]
        self.assertIn("dsperateshim.py", cmd); self.assertIn("--dsi-nand " + p["nand"], cmd); self.assertIn("SDL_AUDIODRIVER=alsa", cmd); self.assertIn("dsperate.log", cmd)
        self.assertNotIn(f"{self.sysd}/dsi/nand.bin", cmd)
        info = json.load(open(f"{self.run}/launch.json"))
        self.assertEqual((info["mode"], info["engine"], info["game"]), ("dsi", "dsperate", None))

    def test_the_run_dir_belongs_to_the_session_user_who_runs_the_shim(self):
        self.settings["dsi.home_backend"] = "dsperate"
        self.real.current_running = lambda: None
        ml.switch("dsi", self.modes, self.real)
        self.assertIn(f"{self.run}/dsperate", self.owned)      # the device run: root-made dir, kiosk-run shim, PermissionError on shim.pid

    def test_a_refused_nand_stops_the_switch_before_anything_starts(self):
        self.settings["dsi.home_backend"] = "dsperate"; os.remove(f"{self.sysd}/dsi/nand.bin")
        self.real.current_running = lambda: None
        with self.assertRaises(ml.SwitchError): ml.switch("dsi", self.modes, self.real, caps=CAPS)
        self.assertEqual(self.sent, [])

    def test_current_running_sees_dsperate_and_stop_signals_the_shim_never_the_window(self):
        pids = {"dsperate": [os.getpid()]}
        self.rt.pids = lambda n: pids.get(n, [])
        self.assertEqual(self.real.current_running(), "dsperate")
        closed = []; self.real._close_app = lambda app: closed.append(app)
        killed = []
        self.rt.alive = lambda p: p not in [x for x, _ in killed] and p in (111, os.getpid())
        os.makedirs(f"{self.run}/dsperate"); open(f"{self.run}/dsperate/shim.pid", "w").write("111")
        def kill(pid, sig):
            killed.append((pid, sig))
            if pid == 111: pids["dsperate"] = []
        orig = os.kill; os.kill = kill
        try: ok = self.real.stop("dsperate")
        finally: os.kill = orig
        self.assertTrue(ok); self.assertEqual(killed[0], (111, signal.SIGTERM)); self.assertEqual(closed, [])      # not a window close: that skips the overlay flush

    def test_the_keeper_watches_dsperate_and_the_shim_beats(self):
        import agent
        info = {"mode": "dsi", "game": None, "engine": "dsperate"}
        self.assertEqual(agent.emulator_process(info), "dsperate")
        self.assertEqual(agent.emulator_process({"mode": "dsi", "game": None}), MODES["melonds"]["process"])
        a = agent.Agent.__new__(agent.Agent)
        self.assertTrue(a.self_beating(info)); self.assertFalse(a.self_beating({"mode": "dsi", "game": None}))
        self.assertEqual(agent.home_command(info), "applet"); self.assertEqual(agent.home_command({"mode": "dsi", "game": None}), "return")

    def test_the_keeper_survives_an_image_without_a_other_section(self):
        import agent
        saved = agent.MODES
        agent.MODES = {k: v for k, v in saved.items() if k != "other"}
        self.addCleanup(setattr, agent, "MODES", saved)
        a = agent.Agent.__new__(agent.Agent)
        a.sync_origin({"mode": "dsi", "game": None, "engine": "dsperate"})      # the RG DS keeper died here (KeyError 'other') on every beat

    def test_an_image_without_the_section_has_no_dsperate_in_the_controller(self):
        m = {k: v for k, v in self.modes.items() if k != "dsperate"}
        real = type(self.real)(m, self.st, log=lambda *a: None)
        self.settings["dsi.home_backend"] = "dsperate"
        self.assertEqual(real.engine("dsi", None), "melonds")


if __name__ == "__main__":
    unittest.main()
