#!/usr/bin/env python3
"""sysbridge: owns the Linux system for the 3DS HLE services. One JSON object per line over a Unix socket.
  -> {"id":1,"cmd":"wifi.scan"}      <- {"id":1,"ok":true,"result":{...}}   (or {"ok":false,"error":"code"})
Commands: ping, wifi.join{ssid,security,passphrase}, homes.sync{home?,phase?}, homes.apply{home,values,mtime?}, homes.cfg, homes.cfg_put{nickname?,birthday?,lang_id?}, wifi.scan, wifi.status, wifi.slot_set{slot,ssid,security,passphrase}, wifi.slot_get{slot},
wifi.slot_delete{slot}, wifi.connect{slot}, wifi.disconnect, wifi.enable{enabled}; hello, settings.all/get/set,
power.status, power.off/reboot/sleep (hybrid: sleep.*, app.poll/ack, docs/sleep.md), app.beat, time.get/set, screenshot.take, overlay.toggle/state, ota.* (ota/). Full reference: docs/sysbridge-api.md."""
import argparse
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from backends import FakeWifi, NMWifi, RFKILL_SYS, WifiError  # noqa: E402
from supervisor import Supervisor  # noqa: E402
import screenfit  # noqa: E402
from audio import AUDIO_SETTINGS, Audio  # noqa: E402
from dev import Dev  # noqa: E402
from adb import Adb  # noqa: E402
from connectwifi import Connect  # noqa: E402
from hw import PowerCtl, Clock, FakeBattery, Mixer, Screenshot, SCREENSHOT_DIR, SysfsBacklight, SysfsBattery, load_profile  # noqa: E402
from lid import LidSwitch  # noqa: E402
from sleep import EmuLink, Marker, Sleeper  # noqa: E402
from store import KEYS, SCHEMA, Store  # noqa: E402
import ota_hook  # noqa: E402
import safeio_path  # noqa: E402,F401  (modes/common on sys.path)
import safeio  # noqa: E402
from ra import Ra as RaAccount  # noqa: E402
import extras  # noqa: E402
import localplay as localplay_mod  # noqa: E402
import lpemu  # noqa: E402
import crashes  # noqa: E402
import guestpolicy  # noqa: E402
import confirm as confirm_mod  # noqa: E402
import crashwatch  # noqa: E402
import report  # noqa: E402
import homesync as homesync_mod  # noqa: E402
import overlay  # noqa: E402
import motion as motion_mod  # noqa: E402
import firstboot as firstboot_mod  # noqa: E402
from schema import MODES, MODE_REQUIRES, GAME_MODES, ACTIONS, CHOICE_LABELS, KEYS as _K, META, PAGES  # noqa: E402
import hbmenu as hbmenu_mod  # noqa: E402
import update_bridge  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from saves.api import from_profile as saves_from_profile, release_version  # noqa: E402
from saves.errors import SavesError  # noqa: E402
from themes.api import from_profile as themes_from_profile  # noqa: E402
from themes.errors import ThemesError  # noqa: E402

API = 1  # socket protocol version; bump only on breaking changes. Additive commands/fields do not bump it.


def run_mode_switch(mode, game=None, origin=None):
    """Start `eternalos-mode <mode> [--game FILE] [--origin HOME]` detached (a switch takes seconds and stops the app that asked for it).
    origin = the home the game was launched from (3ds, dsimenu, dscart, dsicart); `eternalos-mode return` goes back to it (docs, D5). mode "return" = that."""
    import subprocess
    argv = ["eternalos-mode", mode] + (["--game", game] if game else []) + (["--origin", origin] if origin else [])
    if os.geteuid() == 0:   # the session user owns the mode state (/run/eternalos, /storage/eternalos), the same as at session start
        argv = ["runuser", "-u", "kiosk", "--"] + argv
    return subprocess.Popen(argv, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class _NoSource:
    """A build without OTA has no signed manifest to follow: no hbmenu updates (the image's launcher is used)."""
    def refresh(self): raise hbmenu_mod.OtaError("ota_unavailable")
    def component(self, name): return None
    def fetch(self, entry, limit): raise hbmenu_mod.OtaError("ota_unavailable")


def hardcore_running(info, signed_in, classic=False):
    """True while a hardcore RetroAchievements session runs and the user is signed in: a classic console game with its Hardcore row on (`classic`, as the
    overlay asked), or a DS / DSi game that eternalos-mode started on RetroArch's melonDS DS core as hardcore (launch.json `engine` and `hardcore`;
    modes/common/dshardcore.py). RetroArch enforces the rules; this only keeps our rows and badge honest."""
    if not signed_in: return False
    return bool(classic) or (info.get("engine") in ("retroarch", "ppsspp") and info.get("hardcore") is True)


def _running_mode():
    return report.read_mode()   # module-level: Bridge.__init__ has a parameter named report


class Bridge:
    """Dispatches commands. wifi.scan answers from a cache refreshed in the background (a live nmcli rescan takes seconds
    and the 3DS HLE calls it from the emulation thread); {"fresh":true} forces a rescan."""

    SCAN_IDLE_S = 120.0     # the background rescan while nobody reads wifi.scan: each one keeps the SDIO radio busy for seconds (docs/performance.md)
    SCAN_ACTIVE_FOR = 60.0  # after a wifi.scan read the cache is refreshed every `scan_every` seconds for this long

    def __init__(self, wifi, scan_every=None, battery=None, backlight=None, mixer=None, clock=None, store=None, profile=None, ota=None, power=None,
                 report=None, release=None, supervisor=None, audio=None, dev=None, adb=None, connect=None, reports=None, crash=None, screenshot=None, firstboot=None, sleeper=None,
                 mode_runner=None, mode_file="/run/eternalos/mode", applet_dir="/usr/share/eternalos/applets", files_probe=None, saves=None, themes=None, games=None,
                 licences_dir="/usr/share/eternalos/licences", ra=None, hbmenu=None, localplay=None, screens=None, confirm=None, lid=None):
        self.lid = lid  # lid.LidSwitch or None: `power.status` carries `lid` when the device has a lid switch
        self.confirm = confirm  # confirm.Confirm or None: the physical confirmation for the commands that open a way in (SR-06; main() always wires it)
        self.panels = screenfit.panels_from_screens(screens)  # /etc/eternalos/screens.json: both panels' pixel and physical sizes, {} when unknown
        self.games_view = games  # gameslist.GamesView or None: built from the profile on first use (games.list / mode.switch {game})
        self.mode_runner, self.mode_file = mode_runner or run_mode_switch, mode_file
        self._switch_lock, self._switch_proc = threading.RLock(), None   # one eternalos-mode at a time (_run_mode)
        self.applet_dir, self.files_probe = applet_dir, files_probe or self._probe_files
        self.licences_dir = licences_dir
        self.modes_file = "/opt/eternalos/modes/modes.json"
        self.localplay = localplay  # localplay.LocalPlay (built from the store and Wi-Fi below when not given; docs/local-play.md)
        self.ra = ra or RaAccount()  # ra.py: the 3DS applet's RetroAchievements rows (the DS applets' go to melonDS)
        self.wifi, self.cache, self.lock = wifi, None, threading.Lock()
        self.now, self._scan_read_at, self._scan_wake = time.monotonic, None, threading.Event()
        self._sleep = time.sleep
        self.battery, self.backlight, self.mixer = battery or FakeBattery(), backlight or SysfsBacklight(None), mixer or Mixer()
        self.power = power or PowerCtl()
        self.release = release or {}
        self.reports = reports
        self.crash = crash  # crashes.Crashes or None (docs/crash-reports.md)
        self.report = report or {"dir": "/var/lib/eternalos/reports", "files": [], "units": []}
        self.supervisor = supervisor or Supervisor()
        self.screenshot, self.overlay_toggles = screenshot or Screenshot(), 0  # overlay.toggle is counted until the overlay UI consumes it
        self.clock, self.store, self.profile = clock or Clock(), store or Store(), profile or {"profile": 1, "name": "none"}
        self.ota = ota  # ota.OtaApi or None (docs/ota.md)
        self.hbmenu = hbmenu  # hbmenu.Hbmenu or None: the Homebrew Launcher's verified updater (docs/homebrew.md)
        self.fb = firstboot  # firstboot.FirstBoot or None (docs/firstboot.md)
        if self.fb is not None and self.fb.on_zone is None:
            self.fb.on_zone = lambda z: self._apply("time.zone", z)  # the wizard's zone reaches the system clock like a settings.set would
        if self.fb is not None:  # native onboarding (docs/native-onboarding.md): the time and the access point the user entered in the home's own setup
            if getattr(self.fb, "on_clock", None) is None:
                self.fb.on_clock = lambda epoch: self.clock.set(int(epoch))
            if getattr(self.fb, "on_wifi", None) is None:
                self.fb.on_wifi = self._onboard_wifi
            if getattr(self.fb, "wifi_put", None) is None:   # the Wi-Fi Connect wrote into the card's setup.json (docs/firstboot.md): slot 1
                self.fb.wifi_put, self.fb.wifi_drop = self._card_wifi_put, lambda: self.wifi.slot_delete(1)
        self.homesync = None   # what the user changes inside a home reaches the host (docs/home-settings.md)
        if self.fb is not None:
            self.homesync = homesync_mod.HomeSync(self.fb, self.store, os.path.join(os.path.dirname(os.path.abspath(self.fb.path)), "homesync.json"),
                                                  join=self._join_saved, log=self.fb.log, wifi=self.wifi, clock=self.clock, on_apply=self._apply,
                                                  running=_running_mode)
        self.audio = audio or Audio(self.store, self.mixer, self.profile)
        self.dev = dev or Dev(self.store, self.profile)  # no dev_dir: in-memory, touches nothing (docs/sysbridge-api.md, Developer)
        self.connect = connect or Connect(self.store, self.profile)  # no state_dir: in-memory, no systemd (docs/connect-wifi.md)
        self.adb = adb or Adb(self.store, self.profile)  # no state_dir: in-memory, no configfs or systemd (docs/dev.md, adb)
        if self.localplay is None:
            self.localplay = localplay_mod.LocalPlay.for_bridge(self.store, self.wifi)   # main() passes the wired one (lpemu); without it host/join answer not_wired
        self.sleeper = sleeper  # sleep.Sleeper or None: without it power.sleep is a plain suspend (docs/sleep.md)
        self.saves = saves  # saves.SavesApi or None (docs/saves.md)
        self.themes = themes  # themes.api.ThemesApi or None (docs/themes.md)
        if themes is not None:   # "apply now": what runs, and the HOME restart (the same stop and start as Switch System)
            themes.context_fn = lambda: {"mode": self._running_mode(), "game_running": self._ota_game_running()}
            themes.restart_fn = lambda: self._run_mode("3ds")
        if ota is not None and sleeper is not None:
            ota.e.guard = sleeper.ota_guard
        self.update = update_bridge.build(ota, self.battery, self.power, saves=saves, game_running=self._ota_game_running)
        self._apply_all()
        if scan_every:
            threading.Thread(target=self._scan_loop, args=(scan_every,), daemon=True).start()

    def _run_mode(self, mode, **kw):
        """Start one `eternalos-mode`. A switch stops the running emulator and starts the next, so two overlapping ones could start two Azahars
        (e2e 12-17): while the last one still runs, the next request is `busy`. A runner that returns no process (a fake) is never busy."""
        with self._switch_lock:
            self._check_switch_idle()
            self._switch_proc = self.mode_runner(mode, **kw)

    def _check_switch_idle(self):
        p = self._switch_proc
        if p is not None and p.poll() is None:
            raise WifiError("busy", "A system switch is already running. Try again in a moment.")
        if self.update is not None and self.update.installing():
            raise WifiError("busy", "Wait for the system update to finish before switching systems.")

    ONBOARD_WIFI_WAIT_S, ONBOARD_WIFI_STEP_S = 60, 2

    def _join_saved(self, ssid, security, passphrase):
        """A connection the user saved in the DS or DSi menu (homesync): a slot, then connect. Runs on its own thread; the radio can be rfkilled (reported, slot kept)."""
        homesync_mod.join_network(self.wifi, ssid, security, passphrase)

    def _onboard_wifi(self, ssid, security, passphrase):
        """The access point the home's own Internet settings saved -> Wi-Fi slot 1, then connect in the background (never blocks the sync)."""
        if security in ("open", "wep", "wpa", "wpa2"):
            threading.Thread(target=self._onboard_wifi_now, args=(ssid, security, passphrase), daemon=True).start()

    def _card_wifi_put(self, ssid, security, passphrase, hidden):
        """Slot 1 from the card's setup.json. Raises when it could not be made (the first boot tries again); the connect that follows is best effort."""
        self.wifi.slot_set(1, ssid, security, passphrase, hidden=hidden)
        def up():
            try:
                self.wifi.connect(1)
            except WifiError:
                pass
        threading.Thread(target=up, daemon=True).start()

    def _onboard_wifi_now(self, ssid, security, passphrase):
        """sysbridge no longer starts after NetworkManager (HOME does not wait for the network, docs/performance.md 5.6), so a slot_set that fails
        ("failed": no Wi-Fi device answered yet) is retried for up to ONBOARD_WIFI_WAIT_S seconds; any other error is final."""
        if security not in ("open", "wep", "wpa", "wpa2"):
            return
        waited = 0
        while True:
            try:
                self.wifi.slot_set(1, ssid, security, passphrase)
                break
            except WifiError as e:
                if e.code != "failed" or waited >= self.ONBOARD_WIFI_WAIT_S:
                    return
            self._sleep(self.ONBOARD_WIFI_STEP_S)
            waited += self.ONBOARD_WIFI_STEP_S
        try:
            self.wifi.connect(1)
        except WifiError:
            pass

    def _apply_all(self):
        """Push stored settings to the hardware at start-up (the store is the source of truth)."""
        self.backlight.set(self.store.get("display.brightness"))
        self.dev.reconcile()
        self.adb.reconcile()
        self.connect.reconcile()

    def _apply(self, key, v):
        if key == "display.brightness":
            self.backlight.set(v)
        elif key == "time.zone":
            self.clock.set_zone(v)
        elif key in ("dev.ssh.usb", "dev.ssh.wifi"):
            self.dev.reconcile()
        elif key == "dev.adb.usb":
            self.adb.reconcile()
        elif key == "connect.wifi":
            self.connect.reconcile()

    def _firstboot(self, cmd, req):
        """First-boot setup (docs/firstboot.md). The wizard, the missing-files screen and Azahar are plain clients of these."""
        fb = self.fb
        if fb is None:
            raise WifiError("firstboot_unavailable")
        if cmd == "firstboot.status":
            return fb.status()
        if cmd == "firstboot.files":
            return fb.files()
        if cmd == "firstboot.options":
            return fb.options()
        if cmd == "firstboot.detect_zone":
            return {"zone": fb.detect()}
        if cmd == "firstboot.complete":
            fb.complete(language=req.get("language"), zone=req.get("zone"))
            return {}
        if cmd == "firstboot.language_take":  # Azahar, once at start-up: the wizard's language as a system-language id
            return {"language": fb.take_language()}
        if cmd == "firstboot.install":
            if not fb.files()["modes"]["3ds"]["ok"]:
                raise WifiError("files_missing")
            return {"started": fb.start_install()}
        if cmd == "firstboot.seed_start":
            return fb.seed_start_home()
        if cmd == "firstboot.onboard":
            return fb.onboard_status()
        if cmd == "firstboot.onboard_arm":  # eternalos-mode / eternalos-azahar, before the start home starts
            return fb.onboard_arm(req.get("home"))
        if cmd == "firstboot.onboard_sync":  # after the start home stopped (and polled for 3DS and DS): read back what its first-run wrote
            return fb.onboard_sync(req.get("home"))
        if cmd == "firstboot.reset":
            fb.reset()
            return {}
        raise ValueError("unknown_cmd")

    def _games(self):
        if self.games_view is None:
            import gameslist
            g = self.profile.get("games") or {}
            self.games_view = gameslist.GamesView(g.get("storage") or "/storage/eternalos", g.get("azahar") or "/home/kiosk/.local/share/azahar-emu")
        return self.games_view

    def launch_info(self):
        """<run dir>/launch.json, written by eternalos-mode for the game that runs now ({} when absent or unreadable)."""
        try:
            d = json.loads(safeio.read_bounded(os.path.join(os.path.dirname(self.mode_file), "launch.json"), 64 * 1024))
        except (OSError, ValueError): return {}
        return d if isinstance(d, dict) else {}

    def _ota_game_running(self):
        with self._switch_lock:
            if self._switch_proc is not None and self._switch_proc.poll() is None:
                return True
            launch = self.launch_info()
            try:
                mode = safeio.read_bounded(self.mode_file, 64).decode("utf-8", "replace").strip()
            except OSError:
                mode = launch.get("mode")
            if mode in ("ds", "dsi", "twilight"):
                # Firmware menus can launch software in place. Only the shipped carts are known idle.
                cart_mode = "ds" if mode == "ds" else "dsi"
                carts = [os.path.join(self.applet_dir, f"eternalos-{name}-{cart_mode}.nds") for name in ("games", "settings")]
                return launch.get("mode") != mode or launch.get("game") not in carts
            if mode in GAME_MODES or mode == "hb":
                return True
            emu = self.sleeper.emu if self.sleeper else None
            title = str(emu.info.get("title_id", "")).lower() if emu else ""
            if mode == "3ds" or re.fullmatch(r"[0-9a-f]{16}", title):
                # Azahar reports the running title, which can change without a eternalos-mode launch.
                return not (emu and emu.alive() and title.startswith(("00040010", "00040030")))
            return False

    def _modes(self):
        """The homes this device can have: MODES without those whose capability (schema.MODE_REQUIRES) the device profile does not list (Other: other-home)."""
        caps = self.profile.get("capabilities")
        caps = {c for c in caps if isinstance(c, str)} if isinstance(caps, list) else set()
        return [m for m in MODES if all(c in caps for c in MODE_REQUIRES.get(m, []))]

    def _running_mode(self):
        try:
            cur = safeio.read_bounded(self.mode_file, 64).decode("utf-8", "replace").strip()
        except OSError:
            cur = ""
        return cur if cur in MODES else self.store.get("session.mode")

    def _probe_files(self):
        """Roles only, never paths: "yours" when every system file the running DS/DSi mode needs is on the card, else "built-in"."""
        mode = self._running_mode()
        try:
            with open(self.modes_file) as f:
                m = json.load(f)
            need = (m["modes"].get(mode) or {}).get("files") or {}
            base = m.get("storage", "/storage") + "/eternalos/system/"
            return "yours" if need and all(os.path.exists(base + p) for p in need.values()) else "built-in"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return "built-in"

    def licences(self):
        """The shipped third-party components (names, versions, licences) from the image's licences folder; empty when it is not there."""
        try:
            with open(os.path.join(self.licences_dir, "index.json"), encoding="utf-8") as f:
                items = json.load(f)
            with open(os.path.join(self.licences_dir, "index.txt"), encoding="utf-8") as f:
                text = f.read().rstrip("\n")
        except (OSError, ValueError):
            return {"licences": [], "text": "The license list is not installed on this system."}
        items = [e for e in items if isinstance(e, dict)] if isinstance(items, list) else []
        return {"licences": [{k: e.get(k) for k in ("id", "name", "version", "licence")} for e in items], "text": text}

    def _check_hotkeys(self, key, v):
        """The overlay hotkey and the fast-forward key are two different reserved keys ("default" resolves per device, so it never clashes)."""
        other = {"overlay.hotkey": "ff.key", "ff.key": "overlay.hotkey"}.get(key)
        if key in ("overlay.hotkey", "ff.key") and v != "default" and v not in self.reserved_keys():
            raise ValueError("bad_value")
        if other and v != "default" and v == self.store.get(other):
            raise ValueError("bad_value")

    @staticmethod
    def _check_user(key, v):
        if key == "user.nickname" and (not isinstance(v, str) or len(v) > 10):
            raise ValueError("bad_value")
        if key == "user.birthday":
            import re
            m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", v) if isinstance(v, str) else None
            if not m or not (1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31):
                raise ValueError("bad_value")

    def reserved_keys(self):
        return list(self.profile.get("reserved_keys") or [])

    def schema(self):
        """The settings table for clients (the settings app's page model is generated from the same source, schema.py)."""
        keys = []
        for k in sorted(_K):
            t, lo, hi, d = _K[k]
            m = META.get(k, {})
            e = {"key": k, "type": {int: "int", bool: "bool", str: "str"}[t], "default": d, "label": m.get("label", k),
                 "page": m.get("page"), "quick": bool(m.get("quick")), "restart": bool(m.get("restart"))}
            if t is int:
                e["min"], e["max"] = lo, hi
            ch = (self._modes() if k == "session.mode" else None) or m.get("choices") or (["default"] + self.reserved_keys() if m.get("choices_from") else None)
            if ch:
                e["choices"] = ch
            if m.get("help"):
                e["help"] = m["help"]
            keys.append(e)
        return {"version": 1, "keys": keys, "pages": PAGES, "actions": ACTIONS, "choice_labels": CHOICE_LABELS}

    def collect_report(self):
        r, ex = self.report, {}
        for u in r["units"]:
            ex["journal-%s.txt" % u] = extras.journal(u)
        ex["settings.json"] = json.dumps({k: v for k, v in self.store.values.items()}, indent=1)
        ex["device-profile.json"] = json.dumps(self.profile, indent=1)
        ex["version.json"] = json.dumps(self.release)
        return extras.collect_report(r["dir"], r["files"], extra=ex)

    def crashes_cmd(self, cmd, req):
        """Crash and error reports (crashes.py): crashes.status, crashes.show{code?}, crashes.send{code?}, crashes.send_all, crashes.delete{code?},
        crashes.delete_all; crashes.send_one{code, include_logs} (USB verb 0x1E); the USB bridge's read-only ones: crashes.list -> {records}, logs.bundle -> {files, release} (scrubbed; user-triggered)."""
        c = self.crash
        if c is None:
            raise WifiError("report_unavailable")
        code = req.get("code")
        if code is not None and not (isinstance(code, str) and report.CODE.match(code)):
            raise ValueError("bad_value")
        if cmd == "crashes.status":
            return c.status()
        if cmd == "crashes.show":
            return c.show(code)
        if cmd == "crashes.send":
            return c.send(code)
        if cmd == "crashes.send_one":   # USB verb 0x1E CRASH_SEND: {code, include_logs: bool}
            if code is None or not isinstance(req.get("include_logs"), bool):
                raise ValueError("bad_value")
            return c.send_one(code, req["include_logs"])
        if cmd == "crashes.send_all":
            return c.send_all()
        if cmd == "crashes.delete":
            return c.delete(code)
        if cmd == "crashes.delete_all":
            return c.delete_all()
        if cmd == "crashes.list":
            return {"records": c.summaries()}
        if cmd == "logs.bundle":
            return c.log_bundle(req.get("max_bytes", 200_000))
        raise ValueError("unknown_cmd")

    def report_cmd(self, cmd, req):
        """Bug reports (report.py): report.begin (screenshots, when the page opens), report.status, report.category{category},
        report.screenshots{enabled}, report.send{note?, mode?} -> {state: sent|queued|refused, code, message}, report.flush."""
        rp = self.reports
        if rp is None:
            raise ValueError("report_unavailable")
        if cmd == "report.begin":
            return rp.begin()
        if cmd == "report.status":
            return rp.status()
        if cmd == "report.category":
            if req["category"] not in report.CATEGORIES:
                raise ValueError("bad_value")
            rp.category = req["category"]
            return rp.status()
        if cmd == "report.screenshots":
            rp.screenshots = bool(req["enabled"])
            return rp.status()
        if cmd == "report.send":
            return rp.send(rp.category, str(req.get("note", "")), rp.screenshots, req.get("mode"))
        if cmd == "report.flush":
            return {"sent": rp.flush()}
        raise ValueError("unknown_cmd")

    def scan_delay(self, every):
        """Seconds to the next background rescan: `every` while a reader asked lately, else the long idle period."""
        at = self._scan_read_at
        return every if at is not None and self.now() - at < self.SCAN_ACTIVE_FOR else self.SCAN_IDLE_S

    def scan_once(self, every):
        """One pass of the background scan: skipped while nobody reads wifi.scan AND the link is up and associated (an off-channel scan costs online-play
        latency and keeps the radio busy; docs/performance.md 5.7). A wifi.scan read makes the loop active, so it scans again at once. True when it scanned."""
        if self.scan_delay(every) >= self.SCAN_IDLE_S and getattr(self.wifi, "link_up", lambda: False)():
            return False
        try:
            self.rescan()
        except Exception:
            pass
        return True

    def _scan_loop(self, every):
        while True:
            self.scan_once(every)
            self._scan_wake.wait(self.scan_delay(every))
            self._scan_wake.clear()

    def rescan(self):
        nets = self.wifi.scan(rescan=True)
        with self.lock:
            self.cache = nets
        return nets

    def _hbmenu(self, cmd, req):
        """hbmenu.status {refresh?} -> {installed, source, available, update, previous, running}; hbmenu.update / hbmenu.rollback -> {installed}.
        Errors are hbmenu.py's codes (home_running, no_update, bad_hash, ...)."""
        if self.hbmenu is None:
            raise WifiError("hbmenu_unavailable")
        try:
            if cmd == "hbmenu.status":
                return self.hbmenu.status(refresh=bool(req.get("refresh")))
            if cmd == "hbmenu.update":
                try:
                    r = self.hbmenu.update()
                    return dict(r, message="Homebrew Launcher is now %s." % r["installed"])
                except hbmenu_mod.HbmenuError as e:
                    if e.code != "no_update":
                        raise
                    return {"installed": self.hbmenu.status()["installed"], "message": "The Homebrew Launcher is up to date."}
            if cmd == "hbmenu.rollback":
                return self.hbmenu.rollback()
        except hbmenu_mod.HbmenuError as e:
            raise WifiError(e.code)
        raise ValueError("unknown_cmd")

    def _saves(self, cmd, req):
        if self.saves is None:
            raise WifiError("saves_unavailable")
        try:
            return self.saves.handle(cmd, req)
        except SavesError as e:  # the socket server turns WifiError.code into the reply's error string
            crashes.note_failure("saves", cmd.split(".", 1)[-1], e.code)  # only damaged / write failures; a missing backup or a busy engine is an answer
            raise WifiError(e.code)

    def _localplay(self, cmd, req):
        """Local wireless between EternalOS devices (docs/local-play.md). Refusals are results ({"ok": false, "error": code}), not protocol errors."""
        lp = self.localplay
        lp.tick()
        if cmd == "localplay.status":
            return lp.status()
        if cmd == "localplay.nearby":
            return {"nearby": lp.nearby()}
        if cmd == "localplay.host":
            return lp.host()
        if cmd == "localplay.join":
            hid = req.get("id")
            if not isinstance(hid, str) or not hid:
                raise ValueError("bad_request")
            return lp.join(hid)
        if cmd == "localplay.leave":
            return lp.leave()
        raise ValueError("unknown_cmd")

    def _themes(self, cmd, req):
        if self.themes is None:
            raise WifiError("themes_unavailable")
        try:
            return self.themes.handle(cmd, req)
        except ThemesError as e:
            raise WifiError(e.code, e.detail if e.code == "game_running" else None)

    def handle(self, req, _confirmed=False):
        cmd, w = req.get("cmd"), self.wifi
        if cmd == "confirm.status":   # {token?}: the pending confirmation's prompt, or the asker's answer (confirm.py)
            return self.confirm.status(req.get("token")) if self.confirm is not None else {"state": "idle"}
        if self.confirm is not None and not _confirmed:   # SR-06: held until the chord on the device; `_confirmed` is only ever set by our own closure below
            what = confirm_mod.needs_confirm(req, self.store)
            if what:
                try:
                    held = self.confirm.request(req, lambda: self.handle(req, _confirmed=True), what)
                except confirm_mod.Busy:
                    raise WifiError("confirm_busy", "Another confirmation is waiting. Finish or cancel it first.")
                if held:
                    raise confirm_mod.ConfirmPending(held["token"], held["expires_s"], held["prompt"])
        try:
            if cmd == "ping":
                return {"pong": True}
            if cmd == "hello":  # capability probe: clients check "api" before using anything else
                return {"api": API, "name": "sysbridge", "schema": 1, "device": self.profile.get("name"),
                        "settings": sorted(KEYS), "ota": self.ota is not None, "firstboot": self.fb is not None}
            if cmd.startswith("ra."):
                return self.ra.dispatch(cmd, req)
            if cmd.startswith("localplay."):
                return self._localplay(cmd, req)
            if cmd == "ota.apply" and req.get("switch") is not False:
                result = update_bridge.dispatch(self.update, "update.start", req)
                return {"started": result["started"]}
            if cmd.startswith("ota."):
                return ota_hook.dispatch(self.ota, cmd, req)
            if cmd.startswith("firstboot."):
                return self._firstboot(cmd, req)
            if cmd == "wifi.join":   # a connection saved in a home's own network settings (3DS, DS, DSi, later the PSP home) -> slot + connect
                return homesync_mod.join_network(w, req["ssid"], req.get("security", "open"), req.get("passphrase", ""),
                                                 hidden=req.get("hidden") is True, connect=req.get("connect") is not False)
            if cmd == "homes.sync":  # {home?, phase?}: read back what the home changed (docs/home-settings.md); home defaults to the running one
                if self.homesync is None:
                    return {"changed": [], "wifi": None, "baseline": False}
                if req.get("phase", "stop") not in ("stop", "start", "poll"):
                    raise ValueError("bad_value")
                return self.homesync.sync(req.get("home") or report.read_mode(), phase=req.get("phase", "stop"))
            if cmd == "homes.apply":  # {home, values: {nickname, birthday, language, colour, zone, time_format, date_format, epoch}, mtime?}: a home that keeps its settings elsewhere (the PSP home)
                if self.homesync is None:
                    raise WifiError("firstboot_unavailable")
                return self.homesync.apply(req.get("home"), req.get("values"), mtime=req.get("mtime"))
            if cmd == "homes.cfg":   # Azahar's CFG service, live: the user-set name, birthday ("M-D") and language id in 3DS terms; {} = answer from its own config file
                return self.homesync.live_cfg() if self.homesync is not None else {}
            if cmd == "homes.cfg_put":   # {nickname?, birthday?, lang_id?}: a change made in 3DS System Settings, straight to the store (not for guests)
                if self.homesync is None:
                    raise WifiError("firstboot_unavailable")
                return self.homesync.cfg_put(req, mtime=req.get("mtime"))
            if cmd == "homes.status":
                if self.fb is None:
                    raise WifiError("firstboot_unavailable")
                return self.fb.homes()
            if cmd.startswith("hbmenu."):  # the Homebrew Launcher's verified updater (sysbridge/hbmenu.py)
                return self._hbmenu(cmd, req)
            if cmd.startswith("update."):
                return update_bridge.dispatch(self.update, cmd, req)
            if cmd.startswith("saves."):
                return self._saves(cmd, req)
            if cmd.startswith("themes."):
                return self._themes(cmd, req)
            if cmd == "settings.all":
                with self.store.lock:
                    return {"values": dict(self.store.values), "rev": self.store.rev, "user_set": self.store.user_set()}
            if cmd == "settings.rev":  # an in-memory counter, bumped by every accepted settings.set: Azahar fetches settings.all only when it moved
                return {"rev": self.store.rev}
            if cmd == "settings.get":
                return {"value": self.store.get(req["key"])}
            if cmd == "display.panels":  # for Matched: {top: {w_px, h_px, w_mm, h_mm}, bottom: {...}}; empty when the device's sizes are unknown
                return {"panels": self.panels}
            if cmd == "profile.reserved_keys":
                return {"keys": ["default"] + self.reserved_keys()}
            if cmd == "settings.schema":
                return self.schema()
            if cmd == "overlay.rows":  # the quick overlay's rows, built from the schema (sysbridge/overlay.py)
                hc = hardcore_running(self.launch_info(), self.store.get("ra.enabled") is not False and self.ra.status().get("state") == "signed_in",
                                      classic=req.get("system") == "retro" and self.store.get("ra.classic.hardcore") is True)   # hardcore needs the shared RA sign-in
                return {"rows": overlay.rows(self.schema(), hardcore=hc), "reserved_keys": self.reserved_keys(), **({"badge": overlay.badge(hc)} if hc else {})}   # "badge" only while hardcore: the reply is unchanged otherwise
            if cmd.startswith("crashes.") or cmd == "logs.bundle":
                return self.crashes_cmd(cmd, req)
            if cmd.startswith("report.") and cmd not in ("report.collect", "report.last"):
                return self.report_cmd(cmd, req)
            if cmd == "report.collect":
                return self.collect_report()
            if cmd == "about.get":
                return {"version": self.release.get("version", "dev"), "build": self.release.get("build", 0),
                        "device": self.profile.get("display_name") or self.profile.get("name"), "api": API, "files": self.files_probe(),
                        "system": {"3ds": "3DS", "ds": "DS", "dsi": "DSi", "hb": "3DS apps", "twilight": "TWiLight Menu++", "other": "Other"}[self._running_mode()]}
            if cmd == "about.licences":  # the generated folder (tools/gen-licences): index.json for the list, index.txt as the text page
                return self.licences()
            if cmd == "mode.current":  # the running system (what eternalos-mode wrote to /run/eternalos/mode), else the stored last-used one
                return {"mode": self._running_mode(), "modes": self._modes()}
            if cmd == "applet.open":  # the running DS/DSi mode's settings applet, direct-booted as the cart (docs/ds-dsi-applets.md 1)
                mode = self._running_mode()
                game = os.path.join(self.applet_dir, "eternalos-settings-%s.nds" % ("dsi" if mode == "twilight" else mode))   # TWiLight Menu++ is DSi mode: the DSi applet
                if mode not in ("ds", "dsi", "twilight") or not os.path.isfile(game):
                    raise ValueError("bad_value")
                self._run_mode(mode, game=game)
                return {}
            if cmd == "report.last":  # the newest collected bundle ("" when none): the applets' "Where is my report?"
                d = self.report["dir"]
                names = sorted(n for n in (os.listdir(d) if os.path.isdir(d) else []) if n.startswith("eternalos-report-") and n.endswith(".tar.gz"))
                return {"path": os.path.join(d, names[-1]) if names else ""}
            if cmd == "games.list":  # {systems: ["ds","dsi"] | "ds,dsi", offset?, limit?, icons?}: the card's games a home can run, sorted for a list (docs/games.md)
                return self._games().list(req.get("systems"), req.get("offset", 0), req.get("limit", 8), bool(req.get("icons")))
            if cmd == "games.icon":  # {game: id}: one game's icon scaled to the DS banner size ("" when it has none)
                return {"icon": self._games().icon(req.get("game"))}
            if cmd == "classic.status":  # older consoles: {found, bios, consoles[]} for the Classic consoles page
                return self._games().classic_summary()
            if cmd == "classic.bios":  # {consoles: [{system, games, files, present, ...}], missing[]}: which consoles with games on the card still need their BIOS file (Connect asks for them)
                return self._games().classic_bios()
            if cmd == "mode.switch":  # {mode, origin?, game?}: the session stops the running emulator, writes the next config and starts the new one
                if req.get("mode") not in self._modes() and req.get("mode") not in GAME_MODES:
                    raise ValueError("bad_value")
                if req.get("mode") in GAME_MODES and req.get("game") in (None, ""):
                    raise ValueError("bad_value")        # older consoles only run a game: there is no retro home
                extra = {}
                if req.get("origin") not in (None, ""):  # the home the game was launched from (3ds, dsimenu, dscart, dsicart): `mode.return` goes back to it
                    if not isinstance(req["origin"], str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", req["origin"]):
                        raise ValueError("bad_value")
                    extra["origin"] = req["origin"]
                if self.fb is not None and req["mode"] in MODES and not any(h["enabled"] for h in self.fb.homes()["homes"] if h["id"] == req["mode"]):
                    label = next((h.get("label") or h["id"] for h in self.fb.homes()["homes"] if h["id"] == req["mode"]), req["mode"])
                    raise WifiError("home_off", "%s is off: its files are not on this device yet. Add its files in Connect." % label)  # never started, never the stored last system
                self._check_switch_idle()   # busy before a game is marked played
                played = None
                if req.get("game") not in (None, ""):  # a game id from the index: boot that file (checked against what this mode can run), no raw paths
                    extra["game"] = self._games().launch_path(req["game"], req["mode"])
                    played = req["game"]
                    if req["mode"] in GAME_MODES and not self._games().bios_ok(req["game"]):   # the tile stays; the launch says what is missing
                        raise WifiError("bios_missing", "This console needs its BIOS file. Add it with EternalOS Connect.")
                if played is not None: self._games().mark_played(played)
                with self._switch_lock:   # a switch still running refuses this one before it is stored (_run_mode checks under the same lock)
                    self._check_switch_idle()
                    if req["mode"] in MODES:          # a game-only mode is never the system that starts at power-on
                        self.store.set("session.mode", req["mode"])
                    self._run_mode(req["mode"], **extra)
                return {}
            if cmd == "mode.return":  # HOME / the applet's Close: back to the home the running game was launched from (eternalos-mode return)
                self._run_mode("return")
                return {}
            if cmd == "settings.set":
                self._check_user(req["key"], req["value"])
                if req["key"] == "session.mode" and req["value"] not in self._modes(): raise ValueError("bad_value")
                self._check_hotkeys(req["key"], req["value"])
                key, value = req["key"], req["value"]
                if key in AUDIO_SETTINGS:
                    self.audio.set_setting(key, value)
                else:
                    self.store.set(key, value)
                    self._apply(key, value)
                return {}
            if cmd == "motion.status":  # whether this device has an IMU, the motion setting, and the local DSU port Azahar reads it from (docs/input.md)
                m = motion_mod.from_profile(self.profile)
                return {"available": m is not None, "enabled": m is not None and bool(self.store.get("input.motion")),
                        "port": motion_mod.DSU_PORT, "rotate": (m or {}).get("rotate", 0)}
            if cmd == "audio.status":  # jack, active output, per-output volume, mic (docs/sysbridge-api.md)
                return self.audio.status()
            if cmd == "audio.events":
                return self.audio.events_since(int(req.get("since", 0)))
            if cmd == "dev.status":  # developer access: addresses, host key fingerprint, listening state (never the password)
                return self.dev.status()
            if cmd == "dev.adb":  # USB debugging: enabled, running, state line, auth ("none": ewdbd has no adb AUTH), warning line
                return self.adb.status()
            if cmd == "dev.password":  # reveal the SSH password; the only command that returns it
                return {"password": self.dev.password()}
            if cmd == "dev.password.new":
                return {"password": self.dev.rotate()}
            if cmd == "connect.status":  # Connect over Wi-Fi: enabled, running, addresses (never the password)
                return self.connect.status()
            if cmd == "connect.password":  # the password, once; afterwards a note that says how to get a new one
                return self.connect.password()
            if cmd == "connect.password.new":
                return self.connect.rotate()
            if cmd == "power.status":
                return {**self.battery.status(), **(self.lid.status() if self.lid else {})}
            if cmd == "app.beat":  # frontend liveness; see supervisor.py
                self.supervisor.beat()
                return {}
            if cmd == "app.disarm":  # a mode switch stopped the emulator; the next one arms the watchdog with its first beat
                self.supervisor.disarm()
                return {}
            if cmd in ("power.off", "power.reboot", "power.sleep"):
                if cmd == "power.reboot" and self.update is not None:
                    return update_bridge.dispatch(self.update, cmd, req)
                if cmd == "power.sleep" and self.sleeper:
                    das = req.get("deep_after_s")  # diagnostic override of sleep.deep_after_h (tests, device measurements)
                    if das is not None and (not isinstance(das, int) or isinstance(das, bool) or das < 0):
                        raise ValueError("bad_value")
                    self.sleeper.sleep(das)
                    return {}
                self.power.act({"power.off": "poweroff", "power.reboot": "reboot", "power.sleep": "suspend"}[cmd])
                return {}
            if cmd == "screenshot.take":  # button daemon (sysbridge/buttons.py) or any app: {"path","width","height","cue"}
                try:
                    return self.screenshot.take()
                except (RuntimeError, OSError, subprocess.SubprocessError) as e:
                    raise WifiError("screenshot_failed") from e
            if cmd == "overlay.toggle":  # overlay key; the overlay UI polls overlay.state ("toggles" changes = toggle it)
                self.overlay_toggles += 1
                return {"toggles": self.overlay_toggles}
            if cmd == "overlay.state":
                return {"toggles": self.overlay_toggles}
            if cmd in ("app.poll", "app.ack", "sleep.status", "sleep.deep_now"):
                if not self.sleeper:
                    raise ValueError("unknown_cmd")
                if cmd == "app.poll":  # emulator -> sysbridge every ~0.5 s: what it runs; reply carries any request for it
                    return self.sleeper.emu.poll(req)
                if cmd == "app.ack":
                    return {"matched": self.sleeper.emu.ack(int(req["seq"]), bool(req["ok"]), **{k: req[k] for k in ("title_id", "boot_file", "state", "error", "dirty") if k in req})}
                if cmd == "sleep.deep_now":
                    return {"powering_off": self.sleeper.deep_now()}
                return self.sleeper.status()
            if cmd == "time.get":
                return {"epoch": self.clock.get(), "zone": self.store.get("time.zone")}
            if cmd == "time.set":
                self.clock.set(int(req["epoch"]))
                if self.homesync is not None:
                    self.homesync.note_clock()   # a home's older clock change no longer counts (docs/home-settings.md)
                return {}
            if cmd == "wifi.scan":
                idle = self.scan_delay(1.0) >= self.SCAN_IDLE_S
                self._scan_read_at = self.now()
                if idle:
                    self._scan_wake.set()   # an idle loop rescans now (the answer below is the cache as it is); a busy one is not hurried
                if req.get("fresh"):
                    return {"networks": self.rescan()}
                with self.lock:
                    cached = self.cache
                return {"networks": cached if cached is not None else w.scan()}
            if cmd == "wifi.status":
                return w.status()
            if cmd == "wifi.slot_set":
                w.slot_set(int(req["slot"]), req["ssid"], req.get("security", "open"), req.get("passphrase", ""))
                return {}
            if cmd == "wifi.slot_get":
                return w.slot_get(int(req["slot"]))
            if cmd == "wifi.slot_delete":
                w.slot_delete(int(req["slot"]))
                return {}
            if cmd == "wifi.connect":
                w.connect(int(req["slot"]))
                return w.status()
            if cmd == "wifi.disconnect":
                w.disconnect()
                return {}
            if cmd == "wifi.enable":
                w.set_enabled(bool(req["enabled"]))
                if req["enabled"] and hasattr(w, "restore"):
                    threading.Thread(target=w.restore, daemon=True).start()  # rejoin without blocking the reply
                return w.status()
        except (KeyError, TypeError):  # missing/invalid field or unknown settings key
            raise ValueError("bad_request")
        raise ValueError("unknown_cmd")


def make_server(path, bridge):
    class H(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                self._serve()
            except (BrokenPipeError, ConnectionResetError):
                pass  # client reset mid-read (e.g. Azahar after a suspend): not an error, no traceback

        def _serve(self):
            for line in self.rfile:
                rid = None
                try:
                    req = json.loads(line)
                    via = None
                    if isinstance(req, dict) and "via" in req:  # a guest's line, wrapped by the emulator (guestpolicy.py)
                        via = req["via"]
                        if via not in guestpolicy.GUESTS or not isinstance(req.get("line"), str):
                            raise ValueError("bad_request")
                        req = json.loads(req["line"])
                        if not isinstance(req, dict):
                            raise ValueError("bad_request")
                    rid = req.get("id")
                    if via and guestpolicy.refused(req, gated=bridge.confirm is not None):
                        raise WifiError("not_from_guest", "Not allowed from an app: use the device itself.")
                    out = {"v": API, "id": rid, "ok": True, "result": bridge.handle(req)}
                except WifiError as e:
                    out = {"v": API, "id": rid, "ok": False, "error": e.code}
                    if e.message:
                        out["message"] = e.message
                    out.update(getattr(e, "extra", {}))
                except ValueError as e:
                    out = {"v": API, "id": rid, "ok": False, "error": str(e) if str(e) in ("bad_request", "unknown_cmd", "bad_value") else "bad_request"}
                except Exception as e:  # never die on a backend fault
                    out = {"v": API, "id": rid, "ok": False, "error": "internal", "detail": str(e)}
                    crashwatch.record_error("sysbridge", str(req.get("cmd", "?"))[:40] if isinstance(req, dict) else "?", "internal", type(e).__name__)
                try:
                    self.wfile.write((json.dumps(out) + "\n").encode())
                except (BrokenPipeError, ConnectionResetError):
                    return  # client hung up before the reply: not an error

    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True
    if os.path.exists(path):
        os.unlink(path)
    srv = S(path, H)
    os.chmod(path, 0o666)
    return srv


LAUNCH_JSON = "/run/eternalos/launch.json"


def hardcore_now(path=LAUNCH_JSON):
    """The running game's launch.json (eternalos-mode): a hardcore RetroArch session saves no sleep state. Missing, unreadable or odd files are not hardcore."""
    try:
        d = json.loads(safeio.read_bounded(path, 64 * 1024))
    except (OSError, ValueError): return False
    return isinstance(d, dict) and d.get("engine") == "retroarch" and d.get("hardcore") is True


def parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--socket", default="/run/sysbridge.sock")
    ap.add_argument("--profile", help="device profile JSON (default /etc/eternalos/device.json)")
    ap.add_argument("--state", default="/var/lib/eternalos/settings.json", help="settings store file")
    ap.add_argument("--resume-marker", default="/var/lib/eternalos/resume-pending", help="hybrid-sleep marker file (docs/sleep.md)")
    ap.add_argument("--ota", default="/etc/eternalos/ota.json", help="OTA config (absent file = no OTA)")
    ap.add_argument("--dev-dir", help="developer-access state (password, host key, authorized_keys); default <state dir>/dev")
    ap.add_argument("--watchdog", type=int, default=45, help="seconds without app.beat before the frontend is restarted")
    ap.add_argument("--health-timeout", type=int, default=240, help="seconds after start in which HOME's first frame must appear for the slot to be marked good")
    ap.add_argument("--fake", help="JSON file of fake networks {ssid:{security,signal,psk}} (no NetworkManager)")
    a = ap.parse_args(argv)
    if a.fake:
        try:
            a.fake_networks = json.load(open(a.fake))
        except (OSError, ValueError) as e:
            ap.error("--fake %s: %s" % (a.fake, e))
    return a


def main(argv=None):
    a = parse_args(argv)
    wifi = FakeWifi(a.fake_networks) if a.fake else NMWifi(rfkill_dir=RFKILL_SYS)
    prof = load_profile(a.profile)
    try:
        screens = json.load(open("/etc/eternalos/screens.json"))
    except (OSError, ValueError):
        screens = None
    bat, bl = prof.get("battery") or {}, prof.get("backlight") or {}
    release = extras.read_version(a.ota)
    home = "/home/kiosk/.local/share/azahar-emu"
    report_src = {"dir": os.path.join(os.path.dirname(a.state), "reports"), "units": ["sysbridge", "kiosk"],
              "files": extras.report_files(home)}
    sup = Supervisor(timeout=a.watchdog)
    sup.on_restart = lambda: crashwatch.record_error("kiosk", "hang", "hang", "no heartbeat from the frontend")
    au = prof.get("audio") or {}
    mixer, store = Mixer(au.get("backend", "none"), card=(au.get("mixer") or {}).get("card", "0"), control=(au.get("mixer") or {}).get("control", "Master")), Store(a.state)
    audio = Audio(store, mixer, prof)
    games = (prof.get("report") or {}).get("games_dirs") or ["/storage/games", "/storage/roms"]
    cfg = report.read_config((prof.get("report") or {}).get("config", "/etc/eternalos/report.json"))
    reports = report.Reports(
        store, prof, release, os.path.join(os.path.dirname(a.state), "reports"), units=["sysbridge", "kiosk"],
        files=extras.report_files(home),
        journal=lambda u, n: extras.journal(u, lines=n), grab=report.grim_grab,
        outputs=report.load_screens((prof.get("dev") or {}).get("devices_dir", "/opt/eternalos/devices"), prof),
        names=lambda: report.games_names(games), ssids=report.wifi_names, mode=report.read_mode,
        channel=lambda: (extras.read_version(a.ota).get("channel") or ""), url=cfg["url"], key=cfg["key"], allow_http=cfg["allow_http"])
    threading.Thread(target=reports.loop, daemon=True).start()
    try:  # the kiosk user and root write events here (the tmpfiles entry makes it at boot; this covers a dev VM)
        os.makedirs(crashwatch.SPOOL, exist_ok=True)
        os.chmod(crashwatch.SPOOL, 0o1733)
    except OSError:
        pass
    crash = crashes.Crashes(reports, store, journal=lambda u, n: extras.journal(u, lines=n))
    threading.Thread(target=crash.loop, daemon=True).start()
    dev = Dev(store, prof, dev_dir=a.dev_dir or (prof.get("dev") or {}).get("dir") or os.path.join(os.path.dirname(a.state), "dev"))
    threading.Thread(target=dev.loop, daemon=True).start()
    connect = Connect(store, prof, state_dir=(prof.get("connect") or {}).get("dir") or os.path.join(os.path.dirname(a.state), "connect"))
    threading.Thread(target=connect.loop, daemon=True).start()
    adb = Adb(store, prof, state_dir=((prof.get("dev") or {}).get("adb") or {}).get("dir") or os.path.join(os.path.dirname(a.state), "adb"),
              devices_dir=((prof.get("dev") or {}).get("adb") or {}).get("devices_dir", "/opt/eternalos/devices"))
    threading.Thread(target=adb.loop, daemon=True).start()
    threading.Thread(target=audio.loop, daemon=True).start()
    mo = motion_mod.from_profile(prof)
    if mo is not None:  # the IMU is read only while Azahar is asking (docs/input.md); a port that is taken just means no motion
        try:
            motion_mod.MotionService(motion_mod.IioImu(name=mo["name"], matrix=mo["matrix"]), enabled=lambda: store.get("input.motion"),
                                     rotate=mo["rotate"]).start()
        except OSError as e:
            print("motion: no DSU server:", e, file=sys.stderr)
    threading.Thread(target=sup.loop, daemon=True).start()
    battery, backlight, ota = SysfsBattery(bat.get("path")), SysfsBacklight(bl.get("path")), ota_hook.load(a.ota, prof.get("name"), a.state, SCHEMA)
    sleeper = Sleeper(store, battery, PowerCtl(), EmuLink(), Marker(a.resume_marker), backlight=backlight, hardcore=hardcore_now)
    if ota is not None:
        ota.on_failure = lambda step, code: crashes.note_failure("ota", step, code)
    sleeper.on_boot()
    threading.Thread(target=sleeper.monitor_loop, daemon=True).start()
    fbk, _ = firstboot_mod.default(store=store)
    fbk.prepare()  # the card's user folders (system/3ds ..., games/..., updates/) when the ETERNALOS volume is mounted
    hbm = hbmenu_mod.Hbmenu(os.path.join(firstboot_mod.STORAGE, "system", "hbmenu"), "/usr/share/eternalos/system/hbmenu",
                            hbmenu_mod.EngineSource(ota.e) if ota is not None else _NoSource(), running=lambda: bridge._running_mode() == "hb")
    cf = confirm_mod.from_profile(prof)   # SR-06: the chord on the device; the keys come from buttons.py over a root-only socket
    confirm_mod.serve_input(confirm_mod.INPUT_SOCKET, cf)
    threading.Thread(target=confirm_mod.tick_loop, args=(cf,), daemon=True).start()
    bridge = Bridge(wifi, lid=LidSwitch(), scan_every=6, confirm=cf, firstboot=fbk, hbmenu=hbm, sleeper=sleeper, battery=battery, backlight=backlight,
                    mixer=mixer, store=store, audio=audio, dev=dev, adb=adb, connect=connect, reports=reports, crash=crash,
                    profile=prof, screens=screens, report=report_src,
                    screenshot=Screenshot((prof.get("screenshots") or {}).get("dir", SCREENSHOT_DIR)),
                    release=release, supervisor=sup, ota=ota,
                    saves=saves_from_profile(prof, lambda: release_version(a.ota)), themes=themes_from_profile(prof),
                    localplay=lpemu.localplay_for(store, wifi, sleeper.emu))  # games storage: Bridge._games reads profile games.storage; local play: melonDS control line / Azahar room ops (docs/local-play.md)
    if bridge.fb is not None:  # native onboarding: the 3DS/DS home's first-run answers sync while it runs (docs/native-onboarding.md)
        threading.Thread(target=firstboot_mod.run_onboard_poll, args=(bridge.fb,), daemon=True).start()
    if bridge.homesync is not None:  # a connection saved in a home's menu is joined while the home runs (docs/home-settings.md)
        threading.Thread(target=homesync_mod.run_poll, args=(bridge.homesync, report.read_mode), daemon=True).start()
    if bridge.ota is not None:  # boot health: confirm this slot once HOME (or the setup screen) drew its first frame; a boot that never gets there rolls back
        health = firstboot_mod.BootHealth(["/run/eternalos/home-frame", "/run/eternalos/firstboot-frame"], lambda: ota_hook.dispatch(bridge.ota, "ota.mark_good", {}), timeout=a.health_timeout)
        threading.Thread(target=firstboot_mod.run_health, args=(health,), daemon=True).start()
    localplay_mod.Service(bridge.localplay).start()  # beacons and listens only while the "Local wireless" setting is on (docs/local-play.md)
    make_server(a.socket, bridge).serve_forever()


if __name__ == "__main__":
    main()
