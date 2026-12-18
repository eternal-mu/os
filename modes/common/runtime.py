"""The real side of the mode switch: find the kiosk session, start and stop emulators in it, write the generated config.
Everything runs as root (the tests, a service) or as the session user; emulators always run as the session user inside sway."""
import glob, json, os, pwd, select, shlex, signal, subprocess, time

import otherhome, dshardcore, dsperatehome, homes, modelib, pspbottom, psphome, psptiles, retro, sbclient, swapview, twilight, wfc, workcopy

USER = os.environ.get("ETERNALOS_USER", "kiosk")
RUN = os.environ.get("ETERNALOS_RUN", "/run/eternalos")


def uid(): return pwd.getpwnam(USER).pw_uid


def write_run_mode(mode):
    """sysbridge reads the current mode (3ds|ds|dsi) from $RUN/mode for its report.* commands; written on every switch and at boot (boot goes through switch)."""
    os.makedirs(RUN, exist_ok=True)
    tmp = f"{RUN}/mode.tmp"
    with open(tmp, "w") as f: f.write(mode + "\n")
    os.chmod(tmp, 0o644); os.replace(tmp, f"{RUN}/mode")


def _atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: f.write(text)
    os.chmod(tmp, 0o644); os.replace(tmp, path)


def read_origin(storage):
    """The home the running game was launched from, or None. The copy in <storage>/eternalos/origin is the record: it survives a crash restart and a
    sleep to power-off, /run does not. Junk reads as no origin."""
    try:
        with open(f"{storage}/eternalos/origin") as f: o = f.read(80).strip()
    except OSError: return None
    return o if modelib.valid_origin(o) else None


def write_origin(storage, origin, plan):
    """Record the origin: the persistent copy, plus /run/eternalos/origin (kept for tests/scripts) and /run/eternalos/home.json (the plan: the melonDS
    overlay's "Return to ..." row reads label and native from it). A bad origin writes nothing."""
    if not modelib.valid_origin(origin): return
    try:
        os.makedirs(f"{storage}/eternalos", exist_ok=True); _atomic(f"{storage}/eternalos/origin", origin + "\n")
        os.makedirs(RUN, exist_ok=True); _atomic(f"{RUN}/origin", origin + "\n")
    except OSError: pass
    write_plan(plan)


def write_plan(plan):
    """/run/eternalos/home.json alone: no origin on record but HOME still leaves the menu (DS mode's home is the Games cart)."""
    try:
        os.makedirs(RUN, exist_ok=True)
        _atomic(f"{RUN}/home.json", json.dumps({k: plan[k] for k in ("origin", "mode", "label", "native")}) + "\n")
    except OSError: pass


def clear_origin(storage):
    for p in (f"{storage}/eternalos/origin", f"{RUN}/origin", f"{RUN}/home.json"):
        try: os.remove(p)
        except OSError: pass


def read_plan():
    """/run/eternalos/home.json: {origin, mode, label, native}; the plan for no origin when absent."""
    try:
        with open(f"{RUN}/home.json") as f: j = json.load(f)
        if isinstance(j, dict) and isinstance(j.get("native"), bool): return j
    except (OSError, ValueError): pass
    return {"origin": None, "mode": None, "label": None, "native": True}


def sway_env():
    u = uid(); d = f"/run/user/{u}"
    socks = sorted(glob.glob(f"{d}/sway-ipc.*.sock"), key=os.path.getmtime)
    e = {"XDG_RUNTIME_DIR": d}
    if socks: e["SWAYSOCK"] = socks[-1]
    ws = sorted(glob.glob(f"{d}/wayland-[0-9]"))
    if ws: e["WAYLAND_DISPLAY"] = os.path.basename(ws[0])
    return e


def user_argv(argv, env=None):
    e = dict(sway_env(), **(env or {}))
    pre = ["runuser", "-u", USER, "--", "env"] if os.geteuid() == 0 else ["env"]
    pre += [f"{k}={v}" for k, v in e.items()]
    return pre + list(argv)


def as_user(argv, env=None, **kw):
    """Run argv as the session user (via runuser when we are root)."""
    return subprocess.run(user_argv(argv, env), capture_output=True, text=True, **kw)


def swaymsg(*args):
    return as_user(["swaymsg", *args])


def sway_outputs():
    """sway's active outputs as dicts ([] when sway does not answer)."""
    try: o = json.loads(swaymsg("-t", "get_outputs", "-r").stdout)
    except ValueError: return []
    return [x for x in o if isinstance(x, dict) and x.get("active")] if isinstance(o, list) else []


def load_screens(path="/etc/eternalos/screens.json"):
    """The device's screen map (outputs, touch controllers); {} on a device without one."""
    try:
        with open(path) as f: d = json.load(f)
    except (OSError, ValueError): return {}
    return d if isinstance(d, dict) else {}


def outputs():
    r = swaymsg("-t", "get_outputs", "-r")
    try: return len([o for o in json.loads(r.stdout) if o.get("active")])
    except ValueError: return 0


CRASHWATCH = os.environ.get("ETERNALOS_CRASHWATCH", "/opt/eternalos/sysbridge/crashwatch.py")   # docs/crash-reports.md


def watched(name, argv):
    """argv run under the crash watcher (it passes the exit code on and writes a crash record on a signal or an unexpected code); plain argv when the image has none."""
    return ["python3", CRASHWATCH, "run", "--name", name, "--"] + list(argv) if os.path.isfile(CRASHWATCH) else list(argv)


def note_end(name, rc):
    """A child this module started ended: write a crash record unless it ended normally or on a stop signal. Never raises."""
    if rc in (None, 0) or not os.path.isfile(CRASHWATCH): return
    try:
        args = ["--signal", str(-rc)] if rc < 0 else ["--code", str(rc)]
        subprocess.run(["python3", CRASHWATCH, "record", "--name", name] + args, timeout=5, capture_output=True)
    except (OSError, subprocess.SubprocessError): pass


def pids(name):
    r = subprocess.run(["pgrep", "-u", str(uid()), "-x", name], capture_output=True, text=True)
    return [int(x) for x in r.stdout.split()]


def alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as f: return f.read().rsplit(")", 1)[1].split()[0] != "Z"
    except OSError: return False


class Real(modelib.Controller):
    def __init__(self, modes, storage=None, log=print):
        self.modes, self.storage, self.log = modes, storage or modes.get("storage", "/storage"), log
        self.mel = modes["melonds"]
        self.other = modes.get("other")
        self.dsp = modes.get("dsperate")      # only an image for a device that lists dsperate-dsi has the section (modes/common/homegate: tools/home_gate.py)

    # --- what runs now
    def current_running(self):
        if any(pids(n) for n in self._retro_procs()): return "retroarch"
        if pids(self.mel["process"]): return "melonds"
        if self.dsp and pids(self.dsp["process"]): return "dsperate"
        if "ppsspp" in self.modes and pids(self.modes["ppsspp"]["process"]): return "ppsspp"   # only a device that offers the PSP home has the section (modes/common/homegate.py)
        if self.other and pids(self.other["process"]): return "other"
        if pids(self.modes["modes"]["3ds"]["process"]): return "azahar"
        return None

    def _retro_procs(self):
        """RetroArch's process and the standalone emulators the same mode runs (N64: mupen64plus, modes.json retroarch.also_processes)."""
        ra = self.modes["retroarch"]
        return [ra["process"], *ra.get("also_processes", [])]

    def _stop_dsperate(self):
        """DSperate under its shim: SIGTERM the shim, which terminates DSperate (it saves its NAND overlay and settings on SIGTERM) and ends without a relaunch. Never the compositor's
        window close: DSperate ends on it with code 0 and without flushing its NAND overlay the way SIGTERM does (its own POWER OFF menu row and the DSi's power-off are exit 70)."""
        procs = lambda: [p for p in pids(self.dsp["process"]) if alive(p)]
        try: shim_pid = int(open(f"{RUN}/dsperate/shim.pid").read())
        except (OSError, ValueError): shim_pid = 0
        for sig, wait in ((signal.SIGTERM, 12), (signal.SIGKILL, 3)):
            if shim_pid and alive(shim_pid):
                try: os.kill(shim_pid, sig)
                except OSError: pass
            elif sig == signal.SIGTERM:
                for p in procs():
                    try: os.kill(p, sig)
                    except OSError: pass
            t = time.time() + wait
            while time.time() < t and (procs() or (shim_pid and alive(shim_pid))): time.sleep(0.2)
            if not procs() and not (shim_pid and alive(shim_pid)): return True
            for p in procs():
                try: os.kill(p, signal.SIGKILL)
                except OSError: pass
        return not procs()

    def stop(self, kind):
        if kind == "dsperate": return self._stop_dsperate()
        procs, app = (([self.mel["process"]], self.mel["app_id"]) if kind == "melonds"
                      else ([self.modes["ppsspp"]["process"]], self.modes["ppsspp"]["app_id"]) if kind == "ppsspp"
                      else ([self.other["process"]], self.other["app_id"]) if kind == "other"
                      else (self._retro_procs(), self.modes["retroarch"]["app_id"]) if kind == "retroarch"
                      else ([self.modes["modes"]["3ds"]["process"]], self.modes["modes"]["3ds"]["app_id"]))
        pids_of = lambda: [p for n in procs for p in pids(n)]
        if kind == "ppsspp": psphome.ctl(f"{RUN}/ppsspp.sock", "quit")     # PPSSPP closes its own window (config and saves written), the compositor's kill is the fallback
        if not (kind == "ppsspp" and not any(alive(p) for p in pids_of())): self._close_app(app)           # the compositor's own close request: Qt runs its normal shutdown (config, saves)
        gone = False
        for sig, wait in ((None, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 3)):
            t = time.time() + wait
            while not gone and time.time() < t:
                if not any(alive(p) for p in pids_of()): gone = True
                else: time.sleep(0.2)
            if gone: break
            if sig:
                for p in pids_of():
                    try: os.kill(p, sig)
                    except OSError: pass
        gone = gone or not any(alive(p) for p in pids_of())
        if gone and kind in ("retroarch", "ppsspp"): self._panel_off()
        if gone and kind == "retroarch": self._finish_ds_hardcore()
        if gone and kind == "ppsspp": dshardcore.end_session(RUN)       # the PSP home's hardcore mark ends with PPSSPP, so no later door reads a stale yes
        if gone and kind == "melonds" and "twilight" in self.modes["modes"] and os.path.isdir(twilight.work_dir(self.modes)):
            twilight.finish(self.storage, self.modes, log=self.log)     # melonDS wrote its SD back into the folder: the saves go home
        return gone

    def _close_app(self, app): swaymsg(f'[app_id="{app}"] kill')

    def _exec(self, cmd): return swaymsg("exec", cmd)      # start `cmd` in the session (a test host without sway overrides these two)

    # --- config
    def _own(self, path):
        if os.geteuid() == 0:
            u = pwd.getpwnam(USER)
            os.chown(path, u.pw_uid, u.pw_gid)

    def _mkdir(self, path):
        top = f"{self.storage}/eternalos"
        os.makedirs(path, exist_ok=True)
        p = path
        while p.startswith(top) and len(p) >= len(top): self._own(p); p = os.path.dirname(p)

    native_home = True     # eternalos-mode sets False when HOME leaves for another home (modelib.return_plan)

    firmware = None        # DS: the online-service firmware copy for this launch (modes/common/wfc.py), else the user's file

    def _prepare_online(self, mode, base=None):
        """DS: online.ds picks the service whose DNS goes into a second copy, built on top of the onboarding firmware copy `base` (state/ds/firmware.bin, else the
        user's file read-only). Never fatal: any problem runs the plain copy, offline. Skipped while this home runs its own first-run (it edits `base`)."""
        self.firmware = None
        m = self.modes["modes"].get(mode, {})
        if mode != "ds" or "firmware" not in m.get("files", {}) or getattr(self, "onboarding", False): return
        try: svc = sbclient.settings().get("online.ds", "off")
        except Exception: svc = "off"
        r = wfc.prepare(svc, base or modelib.file_path(self.storage, m, "firmware"), f"{self.storage}/eternalos/state/{mode}/firmware-online.bin", log=self.log)
        if r["service"] != "off":
            self.firmware = r["path"]
            d = os.path.dirname(r["path"]); self._mkdir(d)           # melonDS (the session user) writes the guest's own changes back into the copy
            for n in os.listdir(d): self._own(os.path.join(d, n))

    def _prepare_psp(self, mode):
        """The PSP home: the private NAND from the user's own updater (modes/common/psphome.py), owned by the session user (PPSSPP writes its flash1 settings)."""
        try: psphome.ensure(self.modes, self.storage, log=self.log)
        except psphome.ProvisionError as e: raise modelib.SwitchError(str(e))
        self._own_tree(psphome.nand_dir(self.modes))

    def prepare_dsperate(self, mode):
        """DSperate's own NAND and firmware copies, made from the user's files (it opens the NAND read-only and keeps changes in an overlay file beside it); the session user owns the folder."""
        try:
            d = dsperatehome.mode_def(self.modes)
            workcopy.prepare(mode, self.modes, self.storage, log=self.log, m=d)
            workcopy.prepare_firmware(mode, self.modes, self.storage, m=d)
        except workcopy.WorkcopyError as e: raise modelib.SwitchError(str(e))
        p = dsperatehome.paths(self.modes, self.storage)
        for d in (p["work"], p["saves"], p["states"], f"{self.storage}/eternalos/log"): self._mkdir(d)
        self._own_tree(p["work"])

    def _write_dsperate(self, mode):
        p = dsperatehome.paths(self.modes, self.storage)
        try: base = open(p["ini"]).read()
        except OSError: base = ""
        tmp = p["ini"] + ".tmp"
        with open(tmp, "w") as f: f.write(dsperatehome.ini_text(base))
        self._own(tmp); os.replace(tmp, p["ini"])
        self.dsp_argv = dsperatehome.argv(self.modes, self.storage)

    def prepare(self, mode):
        """DSi: the NAND working copy and our tiles in it (modes/common/workcopy.py); a refusal stops the switch before anything starts. PSP: its NAND."""
        if self.modes["modes"].get(mode, {}).get("emulator") == "ppsspp": return self._prepare_psp(mode)
        try:
            r = workcopy.prepare(mode, self.modes, self.storage, log=self.log)
            fw = workcopy.prepare_firmware(mode, self.modes, self.storage)
        except workcopy.WorkcopyError as e: raise modelib.SwitchError(str(e))
        if fw:                              # melonDS writes the guest's settings back into it
            self._mkdir(os.path.dirname(fw)); self._own(fw)
        if r["path"]:                       # melonDS runs as the session user and writes the NAND (saves, settings): it owns the whole state/dsi tree
            d = os.path.dirname(r["path"]); self._mkdir(d)
            for root, dirs, files in os.walk(d):
                for n in dirs + files: self._own(os.path.join(root, n))
        self._prepare_online(mode, fw)
        if self.modes["modes"].get(mode, {}).get("twilight"):
            try: twilight.prepare(self.storage, self.modes, log=self.log)
            except twilight.TwilightError as e: raise modelib.SwitchError(str(e))
            for root, dirs, files in os.walk(twilight.work_dir(self.modes)):     # melonDS (the session user) imports and writes the folder
                for n in dirs + files:
                    p = os.path.join(root, n)
                    if not os.path.islink(p): self._own(p)
            self._own(twilight.work_dir(self.modes))

    def onboard_sync(self):
        """The system just stopped: sysbridge reads back what the start home's own first-run wrote (docs/native-onboarding.md). Best effort."""
        r = sbclient.call("firstboot.onboard")
        home = ((r or {}).get("result") or {}).get("home")
        if home: sbclient.call("firstboot.onboard_sync", home=home, timeout=60)

    SETTINGS_HOME = {"3ds": "3ds", "hb": "3ds", "ds": "ds", "dsi": "dsi", "twilight": "dsi", "psp": "psp", "other": "other"}   # the settings files a mode runs on; retro has none

    def settings_sync(self, phase, mode=None):
        """sysbridge reads back what the user changed in a home's own settings and joins a Wi-Fi connection saved in a DS/DSi menu (docs/home-settings.md).
        "stop": the home that just stopped (sysbridge knows it from the mode file); "start": `mode`, before its config is written. Best effort."""
        args = {"phase": phase}
        if mode:
            home = self.SETTINGS_HOME.get(mode)
            if not home: return
            args["home"] = home
        sbclient.call("homes.sync", timeout=30, **args)

    def theme_sync(self):
        """The system just stopped, so HOME's theme files may be written: sysbridge does it when the user asked to apply a theme now. Best effort: HOME starts either way."""
        sbclient.call("themes.apply_pending", timeout=60)

    def onboard_arm(self, mode):
        """Before a melonDS home starts: on the first boot its work copy is marked "setup not done" so its own first-run shows. True while it runs."""
        r = sbclient.call("firstboot.onboard_arm", home=mode, timeout=60)
        return bool(((r or {}).get("result") or {}).get("onboarding"))

    def boot_game(self, mode):
        """TWiLight Menu++ starts from its own BOOT.NDS, in the SD folder prepare() filled."""
        return twilight.boot_path(self.modes) if self.modes["modes"].get(mode, {}).get("twilight") else None

    def music_sync(self):
        """Copy the music library into the DSi SD folder now that melonDS is stopped (music/, docs/music.md). Never fatal: no music, no problem."""
        try:
            subprocess.run(["python3", "-m", "music", "sync", "--force-dsi"], cwd="/opt/eternalos", timeout=120, capture_output=True,
                           env={**os.environ, "PYTHONPATH": "/opt/eternalos"})
        except (OSError, subprocess.SubprocessError): pass

    def engine(self, mode, game):
        """The emulator for this launch (dshardcore.engine_for): a hardcore DS or DSi game runs on RetroArch's approved melonDS DS core. Remembered for start()."""
        try: settings = sbclient.settings()
        except Exception: settings = {}
        dsp = dsperatehome.engine_for(mode, game, dsperatehome.pick(self.modes, settings, homes.capabilities()))     # the DSi Menu itself, never a game (docs/dsperate-home.md)
        if dsp and os.path.isfile(self.dsp["binary"]):
            self.chosen = dsp
            return dsp
        self.chosen = dshardcore.engine_for(mode, game, self.modes, settings, f"{self.storage}/eternalos/ra")
        return self.chosen

    def _ds_hardcore(self, mode):
        return getattr(self, "chosen", None) == "retroarch" and self.modes["modes"][mode]["emulator"] == "melonds"

    def _own_tree(self, root):
        for r, dirs, files in os.walk(root):
            for n in dirs + files:
                p = os.path.join(r, n)
                if not os.path.islink(p): self._own(p)
        self._own(root)

    def _write_ds_hardcore(self, mode, game):
        """A hardcore DS or DSi game on RetroArch: the staged BIOS/firmware/NAND-work-copy folder, the core options, the one-save-per-game bridge, retroarch.cfg
        (0600, holds the RA token), and the command. Logs no game, path, user or token."""
        run = f"{RUN}/retro"
        self._mkdir_run(run)
        settings = sbclient.settings()
        sysdir = dshardcore.stage_system(mode, self.modes, self.storage, run)
        os.makedirs(f"{run}/retro-cache", exist_ok=True); os.makedirs(f"{run}/ra-states", exist_ok=True)
        canon, stage, _ = dshardcore.save_paths(self.storage, mode, game)
        self._mkdir(os.path.dirname(canon)); self._mkdir(stage)
        dshardcore.save_in(self.storage, mode, game, own=self._own)
        xdg = f"{run}/xdg"
        cfg = dshardcore.build_cfg(settings, mode, self.storage, game, self.modes, profile=modelib.load_profile(), ra_dir=f"{self.storage}/eternalos/ra",
                                   system_dir=sysdir, stage_dir=stage, run=run, xdg_config_home=xdg)
        rect = self._ds_window()
        dshardcore.write_opts(xdg, dshardcore.core_options(mode, self.modes, settings, wide=bool(rect) and rect[2] > rect[3]))
        path = f"{run}/retroarch.cfg"
        retro.write_cfg(path, cfg, log=self.log)
        self._own_tree(run)
        ra = self.modes["retroarch"]
        self.retro = {"system": "nds", "ds": True, "argv": [ra["binary"], "-L", f"{ra['cores_dir']}/{ra['ds_core']}", "--config", path, game]}

    def _finish_ds_hardcore(self):
        """RetroArch stopped (or a crash left its run behind): bring its save home and clear the hardcore mark. Best effort, never raises."""
        try:
            if not dshardcore.hardcore_session(RUN): return
            with open(f"{RUN}/launch.json") as f: info = json.load(f)
            if info.get("game") and info.get("mode") in dshardcore.DS_MODES:
                r = dshardcore.save_out(self.storage, info["mode"], info["game"], own=self._own)
                if r == "conflict": self.log("retro: the game's save changed while RetroArch ran; yours is kept, RetroArch's copy is beside it as .sav.ra")
        except (OSError, ValueError, modelib.SwitchError) as e: self.log(f"retro: save not brought home: {e}")
        dshardcore.end_session(RUN)

    def _write_retro(self, mode, game):
        """retroarch.cfg for this game (modes/common/retro.py), 0600 in the run dir; the BIOS folder staged; save and state folders made. Logs no game, path or token."""
        gid, system = modelib.game_entry_of(f"{self.storage}/eternalos", game)
        if not system:
            sys_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
            if os.path.isdir(os.path.join(sys_path, "games")) and sys_path not in os.sys.path: os.sys.path.append(sys_path)
            from games import consoles
            system = consoles.detect(game) or ""
        ra = self.modes["retroarch"]
        if system not in ra["cores"] and system not in ra.get("standalone", {}): raise modelib.SwitchError("this file is not a game EternalOS can run")
        run = f"{RUN}/retro"
        self._mkdir_run(run)
        sysdir = retro.stage_bios(f"{self.storage}/eternalos", system, run, assets=ra.get("assets")) or f"{run}/retro-system"
        os.makedirs(sysdir, exist_ok=True); os.makedirs(f"{run}/retro-cache", exist_ok=True)
        cfg = retro.build_cfg(sbclient.settings(), system, self.storage, gid, self.modes, profile=modelib.load_profile(), system_dir=sysdir, run=run)
        for k in ("savefile_directory", "savestate_directory"): self._mkdir(cfg[k])
        path = f"{run}/retroarch.cfg"
        retro.write_cfg(path, cfg, log=self.log)
        for root, dirs, files in os.walk(run):
            for n in dirs + files:
                p = os.path.join(root, n)
                if not os.path.islink(p): self._own(p)
        self._own(run)
        self.retro = {"system": system, "argv": retro.launch_argv(self.modes, system, game, path, saves=cfg["savefile_directory"], states=cfg["savestate_directory"])}

    def _mkdir_run(self, d):
        os.makedirs(d, exist_ok=True); self._own(d)

    def _panel_on(self, system):
        """The lower screen: an EternalOS panel (console name, "HOME: back") as the second output's background (sway's own `output bg`). One output: nothing to do."""
        r = swaymsg("-t", "get_outputs", "-r")
        try: outs = [o for o in json.loads(r.stdout) if o.get("active")]
        except ValueError: outs = []
        if len(outs) < 2: return
        o = sorted(outs, key=lambda o: o.get("rect", {}).get("x", 0))[1]
        rect = o.get("rect") or {}
        png = f"{RUN}/retro/panel.png"
        with open(png, "wb") as f: f.write(retro.panel_png(self.retro["system"], int(rect.get("width", 320)), int(rect.get("height", 240))))
        self._own(png)
        self.panel_output = o["name"]
        swaymsg("output", o["name"], "bg", png, "fit", "#1e1b2e")

    def _panel_off(self):
        name = getattr(self, "panel_output", None)
        if name: swaymsg("output", name, "bg", "#000000", "solid_color"); self.panel_output = None

    def _ds_window(self):
        r = swaymsg("-t", "get_outputs", "-r")
        try: return dshardcore.window_rect([o for o in json.loads(r.stdout) if o.get("active")])
        except ValueError: return None

    def _hold_window(self, app, rect):
        """Float the window over rect and send the commands again while RetroArch's own resize (it sets its window size once the core's video starts, seen in the arm64 VM) puts it back."""
        for _ in range(8):
            for c in dshardcore.window_cmds(app, rect): swaymsg(c)
            time.sleep(1.5)
            try: tree = json.loads(swaymsg("-t", "get_tree", "-r").stdout)
            except ValueError: return
            got = []
            def walk(n):
                if n.get("app_id") == app and n.get("rect"): got.append((n["rect"]["width"], n["rect"]["height"]))
                for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
            walk(tree)
            if not got or all(g == rect[2:] for g in got): return

    def arrange_retro(self, wait=20):
        """Put RetroArch's window on the upper panel and fullscreen it (sway's own fullscreen: nothing of RetroArch's UI is drawn)."""
        app = self.modes["retroarch"]["app_id"]
        t = time.time() + wait
        while time.time() < t:
            r = swaymsg("-t", "get_tree", "-r")
            try: tree = json.loads(r.stdout)
            except ValueError: tree = {}
            found = []
            def walk(n):
                if n.get("app_id") == app: found.append(n)
                for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
            walk(tree)
            if found:
                swaymsg(f'[app_id="{app}"]', "move", "container", "to", "workspace", "1")
                rect = self._ds_window() if getattr(self, "retro", {}).get("ds") else None
                if rect:    # a DS game: one floating window across both panels (top screen on the upper one), not fullscreen on one
                    self._hold_window(app, rect)
                else: swaymsg(f'[app_id="{app}"]', "fullscreen", "enable")
                swaymsg(f'[app_id="{app}"]', "focus")
                return len(found)
            time.sleep(0.5)
        return 0

    def _write_psp(self, mode):
        """ppsspp.ini (ours merged into the user's, 0600), the memory stick folder and the command; the control socket and status file go in the run dir."""
        cfg, ms = psphome.run_paths(self.modes)
        for d in (cfg, ms, f"{self.storage}/eternalos/log"): os.makedirs(d, exist_ok=True)
        settings = sbclient.settings()
        psphome.write_config(f"{cfg}/ppsspp.ini", settings, modelib.load_profile(), linked=psphome.link_up(sbclient.call))
        try:     # the Games index's PSP titles as XMB tiles, read when the XMB starts (modes/common/psptiles.py); never stops the home
            r = psptiles.sync_index(ms, self.storage, log=self.log)
            if r["added"] or r["updated"] or r["removed"]: self.log(f"psp: tiles +{len(r['added'])} ~{len(r['updated'])} -{len(r['removed'])}")
        except Exception as e: self.log(f"psp: tiles not updated ({type(e).__name__})")   # noqa: BLE001
        self._mkdir_run(RUN)
        self._own_tree(cfg); self._own_tree(ms)
        self.psp = {"argv": psphome.argv(self.modes, psphome.nand_dir(self.modes), cfg, ms), "env": psphome.env(self.modes, RUN, self.storage, settings)}

    def arrange_psp(self, wait=20):
        """PPSSPP's one window on the main (upper) screen, fullscreen by sway; the lower screen stays black. A single-screen device: the one screen. Returns the windows found."""
        app = self.modes["ppsspp"]["app_id"]
        t = time.time() + wait
        while True:
            r = swaymsg("-t", "get_tree", "-r")
            try: tree = json.loads(r.stdout)
            except ValueError: tree = {}
            found = []
            def walk(n):
                if n.get("app_id") == app: found.append(n)
                for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c)
            walk(tree)
            if found:
                swaymsg(f'[app_id="{app}"]', "move", "container", "to", "workspace", "1")
                swaymsg(f'[app_id="{app}"]', "fullscreen", "enable")
                swaymsg(f'[app_id="{app}"]', "focus")
                self._psp_panel_on()
                return len(found)
            if time.time() > t: return 0
            time.sleep(0.5)

    def _psp_panel_on(self):
        """The lower screen of a two-screen handheld: the touch-zone panel (modes/common/pspbottom.py) as that output's background, like the classic consoles' panel.
        One screen: nothing to do. The keeper reads the touch controller (modes/common/agent.py)."""
        try:
            p = pspbottom.plan(load_screens(), sway_outputs())
            if not p: return
            png = f"{RUN}/psp/panel.png"
            self._mkdir_run(os.path.dirname(png))
            with open(png, "wb") as f: f.write(pspbottom.panel_png(int(p["w"] or 640), int(p["h"] or 480)))
            self._own(png)
            self.panel_output = p["output"]
            swaymsg("output", p["output"], "bg", png, "fit", "#1e1b2e")
        except OSError as e: self.log(f"psp: lower screen panel not drawn ({type(e).__name__})")

    def _write_other(self, mode):
        """The Other home: its settings.xml (offline, the user's mlc) and the command line for the menu the user's own firmware has. Raises
        SwitchError with the actionable message when the firmware is absent, before anything starts."""
        m = self.modes["modes"][mode]
        mlc = otherhome.mlc_path(self.storage, m)
        found, miss = homes.other_menu(mlc, os.environ.get("ETERNALOS_OTHER_REGION"))
        if not found: raise modelib.SwitchError(modelib.refusal(mode, self.modes, miss))
        env = otherhome.env(self.storage, RUN)
        for d in (env["XDG_CONFIG_HOME"], env["XDG_DATA_HOME"], env["XDG_CACHE_HOME"], f"{self.storage}/eternalos/log"): self._mkdir(d)
        self._mkdir(mlc)
        otherhome.write_settings(env["XDG_CONFIG_HOME"], mlc)
        self._own_tree(otherhome.state_root(self.storage))
        self.other_env, self.other_argv, self.other_found = env, otherhome.argv(self.modes, mlc, found), found

    def write_config(self, mode, game):
        if getattr(self, "chosen", None) == "dsperate": return self._write_dsperate(mode)
        if self.modes["modes"][mode]["emulator"] == "ppsspp": return self._write_psp(mode)
        if self.modes["modes"][mode]["emulator"] == "other": return self._write_other(mode)
        if self.modes["modes"][mode]["emulator"] == "retroarch": return self._write_retro(mode, game)
        if self._ds_hardcore(mode): return self._write_ds_hardcore(mode, game)
        self._finish_ds_hardcore()      # a crashed hardcore run left RetroArch's save behind: home before melonDS opens the game
        settings = sbclient.settings()
        n_out, prof = outputs(), modelib.load_profile()
        dual = n_out >= 2
        view = swapview.start_view() if swapview.active(load_screens(), n_out, prof) else None   # one-screen device: top screen first, a key flips (swapview.py)
        if view: sbclient.call("settings.set", key="screen.swap", value=swapview.reset_swap_value())
        text, env = modelib.build_config(mode, self.modes, settings, storage=self.storage, game=game, dual=dual, view=view,
                                        profile=prof, panels=modelib.load_panels(), home_native=self.native_home, onboarding=self.onboarding, firmware=self.firmware)
        d = f"{env['XDG_CONFIG_HOME']}/melonDS"
        for p in (d, modelib.state_dir(self.storage, mode), f"{self.storage}/eternalos/saves/{mode}", f"{self.storage}/eternalos/log", *([f"{self.storage}/eternalos/dsi-sd"] if mode == "dsi" else [])): self._mkdir(p)
        with open(f"{d}/melonDS.toml", "w") as f: f.write(text)
        self._own(f"{d}/melonDS.toml")
        self.env = env

    def _rules(self):
        """sway rules that put melonDS's two windows on the two panels (same scheme as Azahar's rules in tools/screens_conf.py).
        Added at run time through swaymsg so the image's generated sway.conf stays untouched; once per sway instance."""
        mark = f"{RUN}/rules-{os.path.basename(sway_env().get('SWAYSOCK', 'none'))}"
        if os.path.exists(mark): return
        a = self.mel["app_id"]
        for crit, ws in ((f'app_id="{a}"', 1), (f'app_id="{a}" title="{self.mel["title_top"]}"', 1), (f'app_id="{a}" title="{self.mel["title_bottom"]}"', 2)):
            swaymsg(f"for_window [{crit}] move container to workspace {ws}")
        os.makedirs(RUN, exist_ok=True); open(mark, "w").close()

    def start(self, mode, game):
        m = self.modes["modes"][mode]
        ds_hc = self._ds_hardcore(mode)
        self.started_engine = "retroarch" if ds_hc else m["emulator"]
        if m["emulator"] == "retroarch" or ds_hc:
            if not ds_hc: self._panel_on(self.retro["system"])     # a DS game spans both panels: no console panel
            run = " ".join(shlex.quote(x) for x in watched("retroarch", self.retro["argv"]))
            cmd = f"{run} >/dev/null 2>&1"          # RetroArch logs the content's path: nothing of it is kept
            os.makedirs(RUN, exist_ok=True)
            gid = modelib.game_id_of(f"{self.storage}/eternalos", game)
            info = dshardcore.launch_info(mode, game, gid) if ds_hc else {"mode": mode, "game": game, "title_id": "retro", "game_id": gid}
            with open(f"{RUN}/launch.json", "w") as f: json.dump(info, f)
        elif getattr(self, "chosen", None) == "dsperate":
            dshardcore.end_session(RUN)
            self._mkdir_run(f"{RUN}/dsperate")      # the shim runs as the session user and writes its pidfile here
            self.started_engine = "dsperate"
            log = shlex.quote(f"{self.storage}/eternalos/log/dsperate.log")
            shim = " ".join(shlex.quote(x) for x in ["python3", self.dsp["shim"], "--run-dir", f"{RUN}/dsperate", "--"] + self.dsp_argv)
            cmd = f"env SDL_AUDIODRIVER=alsa {shim} >> {log} 2>&1"
            with open(f"{RUN}/launch.json", "w") as f: json.dump(dsperatehome.launch_info(mode), f)
        elif m["emulator"] == "ppsspp":
            dshardcore.end_session(RUN)
            os.makedirs(RUN, exist_ok=True)
            e = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.psp["env"].items())
            log = shlex.quote(f"{self.storage}/eternalos/log/ppsspp.log")
            cmd = f"env {e} {' '.join(shlex.quote(x) for x in watched('PPSSPPSDL', self.psp['argv']))} >> {log} 2>&1"
            with open(f"{RUN}/launch.json", "w") as f: json.dump(psphome.launch_info(self.psp["env"].get("ETERNALOS_RA_HARDCORE") == "1"), f)
        elif m["emulator"] == "other":
            dshardcore.end_session(RUN)
            os.makedirs(RUN, exist_ok=True)
            run = " ".join(shlex.quote(x) for x in watched("other", list(self.other_argv)))
            e = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.other_env.items())
            log = f"{self.storage}/eternalos/log/other.log"
            cmd = f"env {e} {run} >> {shlex.quote(log)} 2>&1"
            with open(f"{RUN}/launch.json", "w") as f: json.dump({"mode": mode, "game": None, "title_id": self.other_found["title_id"], "game_id": mode}, f)
        elif m["emulator"] == "azahar":
            dshardcore.end_session(RUN)
            cmd = " ".join(shlex.quote(x) for x in m["launch"] + ([game] if game else []))   # a .3dsx homebrew file: eternalos-azahar boots it instead of HOME
        else:
            self._rules()
            e = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.env.items())
            lib = os.environ.get("ETERNALOS_LIBS")
            if lib: e += f" LD_LIBRARY_PATH={shlex.quote(lib)}"
            log = f"{self.storage}/eternalos/log/melonds.log"
            args = shlex.quote(game) if game else "-b always"   # no game: boot the firmware (DS menu / DSi Menu) straight away
            run = " ".join(shlex.quote(x) for x in watched("melonDS", ["env"] + [f"{k}={v}" for k, v in self.env.items()] + ([f"LD_LIBRARY_PATH={lib}"] if lib else []) + [self.mel["binary"]]))
            cmd = f"{run} {args} >> {shlex.quote(log)} 2>&1" if run.startswith("python3") else f"env {e} {shlex.quote(self.mel['binary'])} {args} >> {shlex.quote(log)} 2>&1"
            with open(f"{RUN}/launch.json", "w") as f: json.dump({"mode": mode, "game": game, "title_id": os.path.basename(game or mode), "game_id": modelib.game_id_of(f"{self.storage}/eternalos", game)}, f)
        r = self._exec(cmd)
        if r.returncode: raise modelib.SwitchError(f"could not start {mode}: {r.stderr.strip() or r.stdout.strip()}")

    def _tap(self, *keys):
        if not getattr(self, "kbd", None):
            import uikbd
            self.kbd = uikbd.Keyboard()
        self.kbd.tap(*keys)

    def arrange(self, wait=20):
        """Put each melonDS window on its panel and fullscreen it. Fullscreen has to come from melonDS itself (its own toggle also hides the
        menu bar; sway's fullscreen would leave the bar), and its hotkey toggles every window at once, so: place the windows, and when
        they are not fullscreen yet send that hotkey once. Safe to call repeatedly; returns the number of windows found."""
        t = time.time() + wait
        while True:
            r = swaymsg("-t", "get_tree", "-r")
            try: tree = json.loads(r.stdout)
            except ValueError: tree = {}
            wins = []
            def walk(n, ws=None):
                if n.get("type") == "workspace": ws = n.get("name")
                if n.get("app_id") == self.mel["app_id"]: wins.append((n, ws))
                for c in n.get("nodes", []) + n.get("floating_nodes", []): walk(c, ws)
            walk(tree)
            want = 2 if outputs() >= 2 else 1
            for n, ws in wins:
                top = not n.get("name", "").startswith("[w2]")
                if want == 2 and ws != ("1" if top else "2"): swaymsg(f'[con_id={n["id"]}]', "move", "container", "to", "workspace", "1" if top else "2")
            if len(wins) >= want and all(n.get("fullscreen_mode") != 1 for n, _ in wins) and time.time() - getattr(self, "last_fs", 0) > 15:
                self.last_fs = time.time(); time.sleep(1.5)   # let the windows settle before toggling
                swaymsg(f'[con_id={wins[0][0]["id"]}]', "focus"); self._tap("f11")
            if len(wins) >= want and all(n.get("fullscreen_mode") == 1 for n, _ in wins): return len(wins)
            if time.time() > t: return len(wins)
            time.sleep(0.5)

    def set_mode(self, mode):
        os.makedirs(f"{self.storage}/eternalos", exist_ok=True)
        f = f"{self.storage}/eternalos/mode"; tmp = f + ".tmp"           # replace, never rewrite in place: root (sysbridge) and the session user both switch
        with open(tmp, "w") as fh: fh.write(mode + "\n")
        self._own(tmp); os.replace(tmp, f)
        write_run_mode(mode)
        if not self.modes["modes"].get(mode, {}).get("game_only"):      # a game-only mode (older consoles) is never the system that starts at power-on
            sbclient.call("settings.set", key="session.mode", value=mode)   # best effort: the stored last-used system


    def disarm(self):
        """Tell sysbridge's hang watchdog the emulator was stopped on purpose (best effort: no answer is no problem)."""
        sbclient.call("app.disarm")

    def agent(self, on):
        pidf = f"{RUN}/agent.pid"
        try: pid = int(open(pidf).read())
        except (OSError, ValueError): pid = 0
        running = bool(pid) and alive(pid)
        if on and not running:
            self._mkdir(f"{self.storage}/eternalos/log")  # classic games can be the first launch on a fresh card
            here = os.path.dirname(os.path.abspath(__file__))
            with open(f"{self.storage}/eternalos/log/agent.log", "a") as log:
                p = subprocess.Popen([os.sys.executable, os.path.join(here, "agent.py")], start_new_session=True,
                                     stdout=log, stderr=subprocess.STDOUT)
            with open(pidf, "w") as f:
                f.write(str(p.pid))
        elif not on and running:
            os.kill(pid, signal.SIGTERM)


def lit_strip(ppm, dark_ok=False):
    """The boot splash's first-frame test (overlay.c probe_client) on one 64x1 strip: 'lit' = at least 16 of 64 pixels with a channel >= 64.
    dark_ok (our own carts, whose dark theme background is the logo's void colour 0x0C0C12): 'lit' = a channel >= 8, i.e. not black."""
    parts = ppm.split(None, 4)
    if len(parts) < 5 or parts[0] != b"P6": return None
    w = int(parts[1]); px = ppm[len(ppm) - w * 3:]
    if dark_ok: return sum(1 for i in range(0, len(px) - 2, 3) if max(px[i], px[i + 1], px[i + 2]) >= 8) >= 16
    return sum(1 for i in range(0, len(px) - 2, 3) if (px[i] | px[i + 1] | px[i + 2]) & 0xc0) >= 16


def own_cart(game, applets_dir):
    """Is `game` one of our own carts (the Settings applets, the Games cart: they live in the applets dir)? Their dark theme draws near-black."""
    if not game or not applets_dir: return False
    return os.path.dirname(os.path.abspath(str(game))) == os.path.abspath(applets_dir)


def window_mapped(tree, app_id):
    """True when sway's `get_tree -r` holds a window with this app_id: a Wayland client is mapped once it has presented its first buffer."""
    if not isinstance(tree, dict): return False
    if tree.get("app_id") == app_id: return True
    return any(window_mapped(n, app_id) for k in ("nodes", "floating_nodes") for n in tree.get(k) or [])


class Overlay:
    """The transition compositor (modes/common/transition.py): the eternalos-transition layer-shell client in the kiosk's sway, driven over
    its stdin/stdout (protocol in stage/splash/transition.c). first_frame() is the boot splash's first-real-frame check: the client
    punches two 64x1 strips in the logo over void-coloured pixels, and a lit strip means the emulator behind drew something."""
    def __init__(self, cfg, log=print, windows=None):
        self.cfg, self.log, self.proc, self.probes = cfg or {}, log, None, []
        self.windows = windows or {}    # mode -> app_id of a client whose mapped window is the "first frame" (classic consoles: a game may open on black)
        self.bin = self.cfg.get("bin", "/usr/local/bin/eternalos-transition")

    def _send(self, line):
        try: self.proc.stdin.write(line + "\n"); self.proc.stdin.flush()
        except (OSError, ValueError): pass

    def _expect(self, prefix, timeout):
        """Read client lines until one starts with prefix (returned); None on timeout, EOF or a dead client. probe lines are kept."""
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                if not getattr(self, "closing", False): note_end("transition", self.proc.returncode)   # the overlay died on its own
                return None
            if not select.select([self.proc.stdout], [], [], 0.05)[0]: continue
            line = self.proc.stdout.readline().strip()
            if not line: return None
            if line.startswith("probe "):
                f = line.split()
                self.probes.append((f[1], *map(int, f[2:6])))
            if line.startswith(prefix): return line
        return None

    def open(self):
        if not os.path.exists(self.bin) or not sway_env().get("SWAYSOCK"): return False
        self.closing = False
        try:
            self.proc = subprocess.Popen(user_argv([self.bin]), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError: return False
        if self._expect("ready", 5): return True
        self.close(); self.log("transition: overlay did not start (no layer shell?), switching without it"); return False

    def fade(self, to, ms):
        self._send(f"fade {to} {ms}")
        self._expect(f"faded {to}", ms / 1000 + 3)

    def peep(self, on):
        self.probes = [] if on else self.probes
        self._send(f"peep {int(on)}")
        if on: self._expect("probe", 1.0)

    def close(self):
        if not self.proc: return
        self.closing = True
        self._send("quit")
        try: self.proc.wait(3)
        except subprocess.TimeoutExpired: self.proc.kill()
        self.proc = None

    def _rects(self):
        r = swaymsg("-t", "get_outputs", "-r")
        try: return {o["name"]: o["rect"] for o in json.loads(r.stdout) if o.get("active")}
        except ValueError: return {}

    def _tree(self):
        try: return json.loads(swaymsg("-t", "get_tree", "-r").stdout)
        except ValueError: return None

    def first_frame(self, mode, since, dark_ok=False):
        """True when every probed output shows a lit strip through the logo. 3DS also waits for Azahar's own HOME-ready log line, as the
        boot does (a fresh Azahar window is lit by its loading text long before HOME), or a 25 s grace when the log has none."""
        if self.windows.get(mode): return window_mapped(self._tree(), self.windows[mode])
        if not self.probes: return False
        if mode == "3ds":
            log = self.cfg.get("azahar_log", "/home/kiosk/.local/share/azahar-emu/log/azahar_log.txt")
            try:
                fresh = os.path.getmtime(log) >= since
                marker = fresh and any("Service.NDM" in l and "ResumeDaemons" in l for l in open(log, errors="replace"))
            except OSError: fresh = marker = False
            if not marker and time.time() - since < 25: return False
        rects, seen = self._rects(), 0
        by = {}
        for name, x, y, w, h in self.probes: by.setdefault(name, []).append((x, y, w, h))
        for name, strips in by.items():
            r = rects.get(name)
            if not r: continue
            for x, y, w, h in strips:
                g = subprocess.run(user_argv(["grim", "-g", f"{r['x'] + x},{r['y'] + y} {w}x{h}", "-t", "ppm", "-"]), capture_output=True).stdout
                lit = lit_strip(g, dark_ok)
                if lit is None: continue
                seen += 1
                if not lit: return False
        return seen > 0
