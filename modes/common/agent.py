#!/usr/bin/env python3
"""Per-session keeper for the melonDS modes. One small process, three jobs, all through public interfaces (no melonDS patch):
  1. liveness: `app.beat` to sysbridge every 3 s (the supervisor restarts the session when beats stop). The patched melonDS
     (melonds/patches, docs/melonds-patch.md) beats from its own emulation loop and says so in `melonds-status.json`; then this
     process stays quiet, so a hung emulator really stops the beats. Only a stock melonDS gets the process-alive stand-in.
  2. HOME: the system-key daemon taps KEY_B for HOME in every mode. `eternalos-mode return` goes to the home the game was launched from
     (modelib.return_plan; no origin: this system's own menu). DSi with no origin (or the DSi Menu as origin): melonDS maps B to its
     DSi power button (generated config), a tap resets the guest to the DSi Menu, nothing to do here. DS, or any origin elsewhere: this.
  3. hybrid sleep (sysbridge/sleep.py, branch eternalos-sys-sleep): poll `app.poll`, answer `save`/`load` of the reserved slot
     with melonDS's own state shortcuts (Shift+F8 / F8) and ack. The patched melonDS answers `app.poll` itself, then this is off. Without sleep.py `app.poll` is `unknown_cmd` and we back off.
Exits when melonDS is gone for 10 s (the session supervisor takes over)."""
import json, os, select, struct, subprocess, sys, time, uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import otherhome, dshardcore, modelib, pspbottom, psphome, psptiles, runtime, sbclient

MODES = modelib.load_modes()
MEL = MODES["melonds"]
SLOT = MEL["state_slot"]
KEY_B = 48


def launch_info():
    try: info = json.load(open(f"{runtime.RUN}/launch.json"))
    except (OSError, ValueError): info = None
    if not isinstance(info, dict) or not isinstance(info.get("mode"), str): return {"mode": "ds", "game": None, "title_id": "ds"}
    if not isinstance(info.get("game"), str): info = dict(info, game=None)
    return info


def state_file(info, storage):
    base = os.path.splitext(os.path.basename(info["game"]))[0] if info.get("game") else "firmware"
    return f"{modelib.state_dir(storage, info['mode'])}/{base}.ml{SLOT}"


def patched():
    """The status file of the patched melonDS (melonds/eternalos/eternalos_hooks.cpp), when it is fresh and belongs to a running melonDS."""
    try: st = json.load(open(f"{runtime.RUN}/melonds-status.json"))
    except (OSError, ValueError): return None
    if not isinstance(st, dict) or not isinstance(st.get("ts", 0), (int, float)): return None
    if time.time() * 1000 - st.get("ts", 0) > 5000 or st.get("pid") not in runtime.pids(MEL["process"]): return None
    return st


def psp_patched():
    """The status file of the patched PPSSPP (ppsspp/eternalos/): fresh and naming a running PPSSPP (modes/common/psphome.py)."""
    return psphome.read_status(f"{runtime.RUN}/ppsspp-status.json", pids=lambda: runtime.pids(MODES["ppsspp"]["process"]))


def focus_window():
    runtime.swaymsg(f'[app_id="{MEL["app_id"]}" title="{MEL["title_top"]}"] focus')
    runtime.swaymsg(f'[app_id="{MEL["app_id"]}" title="^melonDS"] focus')


def other_patched():
    """The status file of the patched Other (other/patches/0006), when it is fresh and belongs to a running Other."""
    c = MODES.get("other") or {}
    return otherhome.read_status(f"{runtime.RUN}/other-status.json", pids=lambda: runtime.pids(c.get("process", "other")))


def emulator_process(info):
    """The process this session's keeper watches: DSperate while it is the DSi home, PPSSPP in the PSP home, Other in the Other home, RetroArch while an older-console game or a hardcore DS or DSi game runs, else melonDS."""
    if info.get("engine") == "dsperate" and MODES.get("dsperate"): return MODES["dsperate"]["process"]
    if (MODES["modes"].get(info.get("mode")) or {}).get("emulator") == "ppsspp": return MODES["ppsspp"]["process"]
    if (MODES["modes"].get(info.get("mode")) or {}).get("emulator") == "other": return MODES["other"]["process"]
    return MODES["retroarch"]["process"] if (MODES["modes"].get(info.get("mode")) or {}).get("game_only") or info.get("engine") == "retroarch" else MEL["process"]


def home_command(info):
    """What HOME runs: `return` (the home the game was launched from), except in DSperate's DSi Menu, which opens the settings applet."""
    return "applet" if info.get("engine") == "dsperate" else "return"


class Agent:
    def __init__(self, storage=None):
        self.storage = storage or MODES.get("storage", "/storage")
        self.session = uuid.uuid4().hex[:8]
        self.kbd = None
        self.poll_ok = True
        self.next_poll = 0
        self.gone_since = None
        self.last_home = 0
        self.last_beat = 0
        self.last_arrange = 0
        self.last_psp, self.psp_state, self.tiles, self.bottom, self.bottom_next = 0, {}, None, None, 0
        self.real = runtime.Real(MODES, self.storage)

    def kb(self):
        if not self.kbd:
            import uikbd
            self.kbd = uikbd.Keyboard()
        return self.kbd

    def hardcore(self):
        """A hardcore RetroArch session runs: nothing of ours may save or load a state, replay input or answer the sleep poll (docs/retroachievements.md)."""
        return dshardcore.hardcore_session(runtime.RUN)

    # ---- state save / load through melonDS's own shortcuts
    def save_state(self, timeout=30):
        if self.hardcore(): return None
        f = state_file(launch_info(), self.storage)
        before = os.path.getmtime(f) if os.path.exists(f) else 0
        focus_window(); self.kb().tap("shift", f"f{SLOT}")
        t = time.time() + timeout
        while time.time() < t:
            if os.path.exists(f) and os.path.getmtime(f) > before:
                time.sleep(0.5)
                return f
            time.sleep(0.2)
        return None

    def load_state(self):
        if self.hardcore(): return "hardcore_blocked"
        f = state_file(launch_info(), self.storage)
        if not os.path.exists(f): return "state_missing"
        focus_window(); self.kb().tap(f"f{SLOT}")
        return None

    # ---- jobs
    def self_beating(self, info):
        """The patched emulator beats from its own loop (a hung one must stop the beats): melonDS, PPSSPP in the PSP home and Other in the Other home. Else this process stands in for it."""
        ep = emulator_process(info)
        if info.get("engine") == "dsperate": return True      # the shim beats from DSperate's CPU progress (modes/common/dsperateshim.py)
        if ep == MODES.get("ppsspp", {}).get("process"): return bool(psp_patched())
        if ep == MODES.get("other", {}).get("process"): return bool(other_patched())
        return ep == MEL["process"] and bool(patched())

    def sync_origin(self, info):
        """Other's session only: while a title runs inside the Other Menu the origin on record is `other`, so HOME / Return (eternalos-mode return) and a crash
        restart land in a fresh menu; back at the menu it is spent. A stock, stale or absent status changes nothing; no other origin is touched."""
        cp = (MODES.get("other") or {}).get("process")      # an image without the Other home (the RG DS) has no other section: this is a no-op there, not a KeyError that ends the keeper
        if not cp or emulator_process(info) != cp: return
        st = other_patched()
        if not st or "in_menu" not in st: return
        cur = runtime.read_origin(self.storage)
        if st.get("title_running") and not st["in_menu"]:
            if cur != "other": runtime.write_origin(self.storage, "other", modelib.return_plan("other", "other", MODES))
        elif cur == "other": runtime.clear_origin(self.storage)

    def beat(self):
        info = launch_info()
        self.sync_origin(info)
        ps = runtime.pids(emulator_process(info))
        if any(runtime.alive(p) for p in ps):
            self.gone_since = None
            if emulator_process(info) == MODES.get("ppsspp", {}).get("process") and psp_patched(): self.psp_tick()
            else: self.stop_bottom()
            if time.time() - self.last_beat >= 3 and not self.self_beating(info): self.last_beat = time.time(); sbclient.call("app.beat")
            return True
        self.stop_bottom()
        self.gone_since = self.gone_since or time.time()
        return time.time() - self.gone_since < 10

    PSP_EVERY = 2.0

    def stop_bottom(self):
        if self.bottom: self.bottom.stop(); self.bottom = None
        self.tiles = None

    def start_bottom(self, sock):
        """The PSP home on a two-screen handheld: the lower screen's touch controller, read here, taps the pad buttons and HOME of the patched PPSSPP (modes/common/pspbottom.py).
        Looked for again every 10 s until it is found; a device with one screen or no touch controller has none."""
        if self.bottom or time.time() < self.bottom_next: return
        self.bottom_next = time.time() + 10
        try:
            p = pspbottom.plan(runtime.load_screens(), runtime.sway_outputs())
            got = pspbottom.open_touch(p["name"], p["region"], p["path"]) if p else None
        except Exception as e: self.real.log(f"psp: lower screen touch not started ({type(e).__name__})"); return   # noqa: BLE001 (never ends the keeper)
        if got: self.bottom = pspbottom.Bottom(got[0], got[1], lambda line: psphome.ctl(sock, line, timeout=1)).start()

    def psp_tick(self):
        """The running PSP home (patched PPSSPP): a connection saved in the XMB's Network Settings goes to wifi.join, and PPSSPP's Wi-Fi follows the device's link.
        Every PSP_EVERY seconds; the key is passed straight through (modes/common/psphome.py network_tick) and never stored or logged."""
        if time.time() - self.last_psp < self.PSP_EVERY: return
        self.last_psp = time.time()
        sock = f"{runtime.RUN}/ppsspp.sock"
        try:
            psphome.network_tick(sock, lambda **kw: sbclient.call("wifi.join", **kw), log=self.real.log)
            psphome.wlan_tick(sock, psphome.link_up(sbclient.call), self.psp_state)
            self.start_bottom(sock)
            if self.tiles is None: self.tiles = psptiles.Watch(psphome.run_paths(MODES)[1], self.storage, log=self.real.log)
            self.tiles.tick(lambda: psphome.rescan(sock))     # a game added or removed since the home started: new tiles, and the XMB lists them again
        except Exception as e: self.real.log(f"psp: network tick failed ({type(e).__name__})")   # noqa: BLE001 (never ends the keeper)

    def sleep_poll(self):
        if patched() or emulator_process(launch_info()) != MEL["process"] or self.hardcore(): return   # RetroArch (older consoles, hardcore): no sleep-slot protocol; hardcore never saves or resumes a state
        if not self.poll_ok and time.time() < self.next_poll: return
        info = launch_info()
        r = sbclient.call("app.poll", session=self.session, title_id=info["title_id"], boot_file=info.get("game") or "")
        if r is None or not r.get("ok"):
            self.poll_ok, self.next_poll = False, time.time() + 10; return
        self.poll_ok = True
        want = (r.get("result") or {}).get("want")
        if not want: return
        if want["op"] == "save":
            f = self.save_state()
            sbclient.call("app.ack", seq=want["seq"], ok=bool(f), title_id=info["title_id"], boot_file=info.get("game") or "",
                          state=f or "", error="" if f else "save_timeout")
        elif want["op"] == "load":
            err = self.load_state()
            if not err:
                time.sleep(2); err = None if any(runtime.alive(p) for p in runtime.pids(MEL["process"])) else "emulator_exited"
            sbclient.call("app.ack", seq=want["seq"], ok=not err, title_id=info["title_id"], error=err or "")

    # ---- HOME (DS mode): raw evdev, KEY_B press on any keyboard
    def home_fds(self):
        fds = {}
        for n in sorted(os.listdir("/dev/input")):
            if n.startswith("event"):
                try: fds[os.open(f"/dev/input/{n}", os.O_RDONLY | os.O_NONBLOCK)] = n
                except OSError: pass
        return fds

    def home_pressed(self, fds, timeout):
        if not fds: time.sleep(timeout); return False
        r, _, _ = select.select(list(fds), [], [], timeout)
        hit = False
        for fd in r:
            try: data = os.read(fd, 24 * 64)
            except OSError: continue
            for i in range(0, len(data) - 23, 24):
                _, _, t, c, v = struct.unpack("llHHi", data[i:i + 24])
                if t == 1 and c == KEY_B and v == 1: hit = True
        return hit

    def run(self):
        fds, rescan = {}, 0
        while True:
            if time.time() > rescan:
                for fd in fds: os.close(fd)
                fds, rescan = self.home_fds(), time.time() + 5
            if not self.beat(): return
            info = launch_info()
            if emulator_process(info) == MEL["process"] and time.time() - self.last_arrange > 3: self.last_arrange = time.time(); self.real.arrange(0)
            if info.get("engine") in ("retroarch", "dsperate") or modelib.agent_handles_home(info["mode"], MODES, runtime.read_plan()):   # RetroArch and DSperate have no DSi power-button binding: HOME is ours
                if self.home_pressed(fds, 0.5) and time.time() - self.last_home > 3:
                    self.last_home = time.time()
                    # DSperate's DSi Menu has nowhere to go from itself: HOME opens the settings applet (on melonDS), whose Switch System page is the home picker, and Close comes back here
                    subprocess.Popen([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "eternalos-mode"), home_command(info)],
                                     start_new_session=True)
            else:
                time.sleep(0.5)
            self.sleep_poll()


if __name__ == "__main__":
    Agent().run()
