"""Hybrid sleep (docs/sleep.md): suspend to RAM for an instant wake; after a long sleep or on low battery, save a state through the
emulator, write a `resume-pending` marker and power off; the next power-on boots and loads that state.

Pieces (all injectable, so the unit tests need no hardware):
  Marker    the resume-pending file (and resume-failed, the record of a load that did not work). The state file itself belongs to the
            emulator and is never deleted here, on success or failure.
  EmuLink   sysbridge -> emulator requests. The emulator is a client: it calls `app.poll` every ~0.5 s and gets `{"want": {...}}`,
            does the work, answers with `app.ack`.  ops: save{slot}, load{slot,title_id}, room_host{port,nick,max,password},
            room_join{addr,port,nick,password}, room_leave (Azahar local play).
  Rtc       the RTC wake alarm (/sys/class/rtc/rtc0/wakealarm).
  Sleeper   the policy: sleep cycle, deep-sleep decision, critical battery, boot-time resume, OTA guard."""
import sys
import json
import os
import subprocess
import threading
import time
from hw import host_run  # noqa: E402  (refuses host-changing commands off an EternalOS image)

RESUME_SLOT = 99        # reserved emulator state slot: outside the UI's 1..10
CRITICAL_PCT = 3        # awake and unplugged at or below this: save + power off (after LOWBATT_GRACE_S of HOME's own low-battery warning)
LOWBATT_GRACE_S = 10
POLL_S = 900            # while asleep, wake this often to look at the battery (the RTC is the only thing that can wake us quietly)
SAVE_TIMEOUT_S = 30
SUSPEND_TIMEOUT_S = 30
MONITOR_S = 20
TIMER_SLACK_S = 2       # an RTC wake is "ours" when the alarm file is empty and the clock reached the alarm within this slack
MAX_LOAD_SESSIONS = 3   # emulator starts that never acked the load before we give up (a state that crashes the emulator must not boot-loop)
HOME_APP = "/home/kiosk/.local/share/azahar-emu/nand/00000000000000000000000000000000/title/00040030/00008f02/content/0000008a.app"


def log(msg):
    print("sleep: " + msg, file=sys.stderr, flush=True)


def _write_atomic(path, doc):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o644)  # the kiosk user's launcher reads it
    os.replace(tmp, path)


class Marker:
    def __init__(self, path):
        self.path, self.failed_path = path, os.path.join(os.path.dirname(path), "resume-failed")

    def read(self):
        """The marker, or None (absent or unreadable; an unreadable file is moved aside so it can never block updates forever)."""
        try:
            with open(self.path) as f:
                doc = json.load(f)
            if isinstance(doc, dict) and doc.get("slot") is not None:
                return doc
        except FileNotFoundError:
            return None
        except (ValueError, OSError):
            pass
        try:
            os.replace(self.path, self.path + ".bad")
        except OSError:
            pass
        return None

    def pending(self):
        return self.read() is not None

    def write(self, **doc):
        _write_atomic(self.path, dict(doc, v=1))

    def clear(self):
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass

    def fail(self, error, marker):
        """Record a resume that did not work, then drop the marker. The state file stays."""
        _write_atomic(self.failed_path, dict(marker or {}, error=error))
        self.clear()

    def last_failure(self):
        try:
            with open(self.failed_path) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None


# what the emulator is told: sleep (save/load) and local play (room_host/room_join/room_leave: docs/local-play.md)
WANT_KEYS = ("seq", "op", "slot", "title_id", "boot_file", "addr", "port", "nick", "max", "password")


class EmuLink:
    """One outstanding request at a time. `request` blocks for the ack (None on timeout); `queue` leaves it for whenever the emulator
    arrives (the boot-time load) and calls on_ack(ack) from the ack handler."""

    def __init__(self, now=time.monotonic):
        self.cv, self.now = threading.Condition(), now
        self.seq, self.pending, self.result, self.info, self.last_poll = 0, None, None, {}, None

    def alive(self, within=5):
        with self.cv:
            return self.last_poll is not None and self.now() - self.last_poll <= within

    def poll(self, info):
        with self.cv:
            self.info, self.last_poll = dict(info or {}), self.now()
            p = self.pending
            if not p:
                return {}
            session = self.info.get("session")
            if p["session"] != session:  # deliver once per emulator process; a restarted emulator gets it again
                p["session"] = session
                p["sessions"] += 1
                if p["sessions"] > MAX_LOAD_SESSIONS and p.get("on_ack"):
                    cb, self.pending = p["on_ack"], None
                    threading.Thread(target=cb, args=({"ok": False, "error": "no_ack"},), daemon=True).start()
                    return {}
            return {"want": {k: v for k, v in p.items() if k in WANT_KEYS}}

    def _post(self, op, on_ack=None, **kw):
        self.seq += 1
        self.pending = dict(kw, seq=self.seq, op=op, session=None, sessions=0, on_ack=on_ack)
        self.result = None
        return self.seq

    def request(self, op, timeout, if_idle=False, **kw):
        """if_idle: give up (None) instead of replacing a request that is already waiting (a pending sleep save must never be overwritten)."""
        with self.cv:
            if if_idle and self.pending:
                return None
            seq = self._post(op, **kw)
            end = self.now() + timeout
            while self.result is None or self.result.get("seq") != seq:
                left = end - self.now()
                if left <= 0:
                    if self.pending and self.pending["seq"] == seq:
                        self.pending = None
                    return None
                self.cv.wait(min(left, 0.2))
            return self.result

    def queue(self, op, on_ack, **kw):
        with self.cv:
            self._post(op, on_ack=on_ack, **kw)

    def ack(self, seq, ok, **fields):
        with self.cv:
            p = self.pending
            if not p or p["seq"] != seq:
                return False
            self.pending = None
            self.result = dict(fields, seq=seq, ok=bool(ok))
            cb = p.get("on_ack")
            self.cv.notify_all()
        if cb:
            cb(self.result)
        return True


class Rtc:
    def __init__(self, path="/sys/class/rtc/rtc0/wakealarm"):
        self.path = path

    def arm(self, epoch):
        self.clear()
        open(self.path, "w").write(str(int(epoch)))

    def clear(self):
        try:
            open(self.path, "w").write("0")
        except OSError:
            pass

    def fired(self, alarm, now):
        """True when the alarm we set is what woke us: it is no longer pending and the clock reached it."""
        try:
            pending = open(self.path).read().strip()
        except OSError:
            pending = ""
        return pending == "" and now >= alarm - TIMER_SLACK_S


def suspend_count(path="/sys/power/suspend_stats/success"):
    try:
        return int(open(path).read())
    except (OSError, ValueError):
        return 0


class Sleeper:
    def __init__(self, store, battery, power, emu, marker, rtc=None, backlight=None, clock=time.time, wait=time.sleep,
                 count=suspend_count, sync=None, runner=None, spawn=None, kiosk="kiosk.service", hardcore=None):
        self.store, self.battery, self.power, self.emu, self.marker = store, battery, power, emu, marker
        self.rtc, self.backlight, self.clock, self.wait, self.count = rtc or Rtc(), backlight, clock, wait, count
        self.sync = sync or os.sync
        self.run, self.kiosk = runner or host_run, kiosk
        self.hardcore = hardcore or (lambda: False)   # True while a hardcore RetroAchievements session runs: no state is saved or resumed then
        self.spawn = spawn or (lambda f: threading.Thread(target=f, daemon=True).start())
        self.state, self.lock, self.lowbatt_since, self.last_deep = "awake", threading.Lock(), None, None

    # ---- policy -----------------------------------------------------------------------------------------------------------------
    def deep_reason(self, slept_s, st, after_s=None):
        """Why to go from suspend to a saved power-off now: "timer", "battery" or None. st = power.status. Pure."""
        after = self.store.get("sleep.deep_after_h") * 3600 if after_s is None else after_s
        bp = self.store.get("sleep.deep_on_battery_pct")
        if after and slept_s >= after - TIMER_SLACK_S:
            return "timer"
        if bp and st.get("present", True) and not st.get("charging") and st["percent"] <= bp:
            return "battery"
        return None

    def ota_guard(self):
        """Error code for the OTA engine's switch/rollback, or None."""
        return "resume_pending" if self.marker.pending() else None

    # ---- sleep ------------------------------------------------------------------------------------------------------------------
    def sleep(self, deep_after_s=None):
        """Start a sleep (returns at once; the cycle runs on its own thread). deep_after_s overrides the stored hours (tests, device
        measurements)."""
        with self.lock:
            if self.state != "awake":
                return False
            self.state = "sleeping"
        self.spawn(lambda: self._cycle(deep_after_s))
        return True

    def _panels(self, on):
        if self.backlight is not None and hasattr(self.backlight, "panel"):
            self.backlight.panel(on)

    def _cycle(self, deep_after_s):
        try:
            self._cycle_inner(deep_after_s)
        finally:
            with self.lock:
                if self.state in ("sleeping", "saving"):
                    self.state = "awake"

    def _cycle_inner(self, deep_after_s):
        start = self.clock()
        pct_on = self.store.get("sleep.deep_on_battery_pct")
        while True:
            after = self.store.get("sleep.deep_after_h") * 3600 if deep_after_s is None else deep_after_s
            now = self.clock()
            nxt = None
            if pct_on:
                nxt = now + POLL_S
            if after:
                nxt = min(nxt, start + after) if nxt else start + after
            nxt = max(nxt, now + 1) if nxt else None
            if nxt:
                self.rtc.arm(nxt)
            else:
                self.rtc.clear()
            before = self.count()
            self.power.act("suspend")
            end = self.clock() + SUSPEND_TIMEOUT_S
            while self.count() <= before:  # the counter moves when the machine has been suspended and resumed
                if self.clock() > end:
                    self.rtc.clear()
                    self._panels(True)
                    return  # suspend never happened: stay awake
                self.wait(0.5)
            now = self.clock()
            if not (nxt and self.rtc.fired(nxt, now)):
                self.rtc.clear()
                self._panels(True)  # a person woke it
                return
            self._panels(False)  # quiet wake: panels stay dark while we look at the battery
            reason = self.deep_reason(now - start, self.battery.status(), deep_after_s)
            log("quiet wake after %ds: reason=%s emulator=%s" % (now - start, reason, self.emu.alive()))
            if reason and self.deep_off(reason):
                return
            # nothing to do (or a timer save failed): back to sleep; the wake alarm is re-armed on the next loop

    def deep_now(self, reason="manual"):
        """Diagnostic: save + power off without suspending first."""
        return self.deep_off(reason)

    # ---- deep sleep / critical --------------------------------------------------------------------------------------------------
    def deep_off(self, reason):
        """Save a state to the resume slot, write the marker, flush, power off. Returns True when the machine is powering off.
        A failed save powers off anyway for the battery reasons (the battery is going to die regardless) and returns False for
        'timer'/'manual' so the machine stays up with its game intact."""
        with self.lock:
            self.state = "saving"
        marker = None
        hc = self.hardcore()   # a hardcore RetroArch run keeps no sleep state (loading one drops hardcore), and nothing flushes its save but exiting
        alive = self.emu.alive() and not hc
        log("deep_off(%s): emulator alive=%s hardcore=%s" % (reason, alive, hc))
        if hc and reason in ("timer", "manual"):   # only the battery may end a hardcore run without a save: stay up with the game intact
            with self.lock:
                self.state = "sleeping"
            return False
        if alive:
            ack = self.emu.request("save", SAVE_TIMEOUT_S, slot=RESUME_SLOT)
            log("save ack: %s" % (ack,))
            if ack and ack.get("ok"):
                marker = {"title_id": ack.get("title_id") or self.emu.info.get("title_id"), "slot": RESUME_SLOT,
                          "boot_file": ack.get("boot_file") or self.emu.info.get("boot_file"), "state": ack.get("state"),
                          "ts": int(self.clock()), "reason": reason}
            elif reason in ("timer", "manual"):
                with self.lock:
                    self.state = "sleeping"
                return False
        self.sync()
        if marker:
            self.marker.write(**marker)
            self.sync()
        self.last_deep = {"reason": reason, "saved": bool(marker)}
        self.power.act("poweroff")
        with self.lock:
            self.state = "off"
        return True

    def check_critical(self):
        """Awake monitor tick (every MONITOR_S). Returns True when it started the critical shutdown."""
        if self.state != "awake":
            self.lowbatt_since = None
            return False
        st = self.battery.status()
        if not st.get("present", True) or st.get("charging") or st["percent"] > CRITICAL_PCT:
            self.lowbatt_since = None
            return False
        now = self.clock()
        if self.lowbatt_since is None:  # HOME shows its own low-battery warning (battery level 1) during this grace period
            self.lowbatt_since = now
            return False
        if now - self.lowbatt_since < LOWBATT_GRACE_S:
            return False
        return self.deep_off("critical")

    def monitor_loop(self):
        while True:
            self.wait(MONITOR_S)
            try:
                self.check_critical()
            except Exception:
                pass

    # ---- power-on ---------------------------------------------------------------------------------------------------------------
    def on_boot(self):
        """Called once at sysbridge start. With a marker: ask the emulator (when it polls) to load the slot; the marker is cleared only
        after the load acks ok."""
        m = self.marker.read()
        if not m:
            return False
        if m.get("state") and not os.path.exists(m["state"]):
            self.marker.fail("state_missing", m)
            return False
        self.emu.queue("load", lambda ack: self._loaded(m, ack), slot=m["slot"], title_id=m.get("title_id"), boot_file=m.get("boot_file"))
        return True

    def _loaded(self, m, ack):
        if ack.get("ok"):
            self.marker.clear()
            return
        self.marker.fail(ack.get("error") or "load_failed", m)  # the state file is kept
        # booted straight into a title: go back to HOME. A load that had already started (ack dirty) leaves the running machine in an
        # unknown state, HOME or not: restart the emulator too.
        if ack.get("dirty") or (m.get("boot_file") and m["boot_file"] != HOME_APP):
            self.run(["systemctl", "restart", "--no-block", self.kiosk], capture_output=True)

    def status(self):
        m = self.marker.read()
        return {"state": self.state, "deep_after_h": self.store.get("sleep.deep_after_h"),
                "deep_on_battery_pct": self.store.get("sleep.deep_on_battery_pct"), "resume_pending": m is not None,
                "marker": m, "last_failure": self.marker.last_failure(), "emulator": self.emu.alive(), "last_deep": self.last_deep}
