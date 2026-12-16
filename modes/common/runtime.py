"""The real side of the mode switch: find the kiosk session, start and stop emulators in it, write the generated config.
Everything runs as root (the tests, a service) or as the session user; emulators always run as the session user inside sway."""
import glob, json, os, pwd, shlex, signal, subprocess, time

import modelib, sbclient

USER = os.environ.get("ETERNALOS_USER", "kiosk")
RUN = os.environ.get("ETERNALOS_RUN", "/run/eternalos")


def uid(): return pwd.getpwnam(USER).pw_uid


def sway_env():
    u = uid(); d = f"/run/user/{u}"
    socks = sorted(glob.glob(f"{d}/sway-ipc.*.sock"), key=os.path.getmtime)
    e = {"XDG_RUNTIME_DIR": d}
    if socks: e["SWAYSOCK"] = socks[-1]
    ws = sorted(glob.glob(f"{d}/wayland-[0-9]"))
    if ws: e["WAYLAND_DISPLAY"] = os.path.basename(ws[0])
    return e


def as_user(argv, env=None, **kw):
    """Run argv as the session user (via runuser when we are root)."""
    e = dict(sway_env(), **(env or {}))
    pre = ["runuser", "-u", USER, "--", "env"] if os.geteuid() == 0 else ["env"]
    pre += [f"{k}={v}" for k, v in e.items()]
    return subprocess.run(pre + list(argv), capture_output=True, text=True, **kw)


def swaymsg(*args):
    return as_user(["swaymsg", *args])


def outputs():
    r = swaymsg("-t", "get_outputs", "-r")
    try: return len([o for o in json.loads(r.stdout) if o.get("active")])
    except ValueError: return 0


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

    # --- what runs now
    def current_running(self):
        if pids(self.mel["process"]): return "melonds"
        if pids(self.modes["modes"]["3ds"]["process"]): return "azahar"
        return None

    def stop(self, kind):
        proc, app = ((self.mel["process"], self.mel["app_id"]) if kind == "melonds"
                     else (self.modes["modes"]["3ds"]["process"], self.modes["modes"]["3ds"]["app_id"]))
        swaymsg(f'[app_id="{app}"] kill')           # the compositor's own close request: Qt runs its normal shutdown (config, saves)
        for sig, wait in ((None, 10), (signal.SIGTERM, 5), (signal.SIGKILL, 3)):
            t = time.time() + wait
            while time.time() < t:
                if not any(alive(p) for p in pids(proc)): return True
                time.sleep(0.2)
            if sig:
                for p in pids(proc):
                    try: os.kill(p, sig)
                    except OSError: pass
        return not any(alive(p) for p in pids(proc))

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

    def write_config(self, mode, game):
        settings = sbclient.settings()
        dual = outputs() >= 2
        text, env = modelib.build_config(mode, self.modes, settings, storage=self.storage, game=game, dual=dual)
        d = f"{env['XDG_CONFIG_HOME']}/melonDS"
        for p in (d, modelib.state_dir(self.storage, mode), f"{self.storage}/eternalos/saves/{mode}", f"{self.storage}/eternalos/log"): self._mkdir(p)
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
            swaymsg(f"for_window [{crit}] move container to workspace {ws}, fullscreen enable")
        os.makedirs(RUN, exist_ok=True); open(mark, "w").close()

    def start(self, mode, game):
        m = self.modes["modes"][mode]
        if m["emulator"] == "azahar":
            cmd = " ".join(shlex.quote(x) for x in m["launch"])
        else:
            self._rules()
            e = " ".join(f"{k}={shlex.quote(v)}" for k, v in self.env.items())
            lib = os.environ.get("ETERNALOS_LIBS")
            if lib: e += f" LD_LIBRARY_PATH={shlex.quote(lib)}"
            log = f"{self.storage}/eternalos/log/melonds.log"
            args = shlex.quote(game) if game else "-b always"   # no game: boot the firmware (DS menu / DSi Menu) straight away
            cmd = f"env {e} {shlex.quote(self.mel['binary'])} {args} >> {shlex.quote(log)} 2>&1"
            with open(f"{RUN}/launch.json", "w") as f: json.dump({"mode": mode, "game": game, "title_id": os.path.basename(game or mode)}, f)
        r = swaymsg("exec", cmd)
        if r.returncode: raise modelib.SwitchError(f"could not start {mode}: {r.stderr.strip() or r.stdout.strip()}")

    def arrange(self, wait=20):
        """Put each melonDS window on its panel and fullscreen it. The for_window rules alone leave the second window windowed
        (it is re-titled after it maps), so this checks the tree and fixes what is off; safe to call repeatedly."""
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
                crit = f'[con_id={n["id"]}]'
                if want == 2 and ws != ("1" if top else "2"): swaymsg(crit, "move", "container", "to", "workspace", "1" if top else "2")
                if n.get("fullscreen_mode") != 1: swaymsg(crit, "fullscreen", "enable")
            if len(wins) >= want or time.time() > t: return len(wins)
            time.sleep(0.5)

    def set_mode(self, mode):
        os.makedirs(f"{self.storage}/eternalos", exist_ok=True)
        with open(f"{self.storage}/eternalos/mode", "w") as f: f.write(mode + "\n")

    def agent(self, on):
        pidf = f"{RUN}/agent.pid"
        try: pid = int(open(pidf).read())
        except (OSError, ValueError): pid = 0
        running = bool(pid) and alive(pid)
        if on and not running:
            here = os.path.dirname(os.path.abspath(__file__))
            p = subprocess.Popen([os.sys.executable, os.path.join(here, "agent.py")], start_new_session=True,
                                 stdout=open(f"{self.storage}/eternalos/log/agent.log", "a"), stderr=subprocess.STDOUT)
            open(pidf, "w").write(str(p.pid))
        elif not on and running:
            os.kill(pid, signal.SIGTERM)
