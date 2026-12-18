#!/usr/bin/env python3
"""The supervisor DSperate expects (its OSPERATE contract), as a small shim between it and EternalOS (docs/dsperate-home.md). It starts DSperate as the DSi home and:
  - control socket (a SOCK_SEQPACKET pair, the child's end passed down as $OSPERATE_CONTROL): `suspend` -> the system's own hybrid sleep (sysbridge `power.sleep`, waited out),
    `wifi-status` / `wifi-scan` / `wifi-join` -> sysbridge's Wi-Fi (`wifi.status`, `wifi.scan`, `wifi.join`); anything else answers `unknown`.
  - liveness: `app.beat` every 3 s while DSperate's CPU time moves (a hung emulator really stops the beats; the 45 s watchdog then restarts the session). Fails open when /proc
    cannot be read.
  - exit codes: 72 = relaunch (the command line in $OSPERATE_RUN/next, else the home again), 70 = power off (sysbridge `power.off`), a signal or any other code = ended, the
    code passed on and a crash record written. A SIGTERM stops DSperate (it saves on SIGTERM) and ends the shim without a relaunch.
  - sleep answers `app.poll` for the system's hybrid sleep (`save` is refused at once: DSperate has no state slot we can drive from outside), so a deep sleep does not wait on it.
HOME is not here: the session keeper (agent.py) turns the HOME key into `eternalos-mode applet`, the settings applet with the home picker, and Close comes back to DSperate.
Never logs a passphrase or the Wi-Fi password."""
import os, re, select, signal, socket, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sbclient

EXIT_POWER_OFF, EXIT_RELAUNCH = 70, 72
HANG_S = 30                 # no CPU progress for this long: stop beating
RELAUNCH_MAX, RELAUNCH_WINDOW = 5, 30   # more relaunches than this inside the window: something is wrong, end
SUSPEND_GRACE = 10          # a suspend that ended this recently is the one DSperate is asking about
SEC_TO_DSP = {"open": "open", "wep": "wep", "wpa": "wpa", "wpa2": "wpa", "wpa3": "sae"}
SEC_FROM_DSP = {"open": "open", "wep": "wep", "wpa": "wpa2", "sae": "wpa3"}


def esc_ssid(s):
    """An SSID as DSperate's Wi-Fi page reads it (wpa_cli's escapes): backslash, quote and control characters escaped, everything else as is."""
    out = []
    for ch in s:
        if ch in "\\\"": out.append("\\" + ch)
        elif ord(ch) < 32 or ord(ch) == 127: out.append("\\x%02x" % ord(ch))
        else: out.append(ch)
    return "".join(out)


def unesc_ssid(s):
    out, i = bytearray(), 0
    simple = {"n": 10, "r": 13, "t": 9, "e": 27, "\\": 92, '"': 34}
    while i < len(s):
        c = s[i]
        if c == "\\" and i + 1 < len(s):
            e = s[i + 1]
            if e == "x" and re.fullmatch(r"[0-9a-fA-F]{2}", s[i + 2:i + 4]):
                out.append(int(s[i + 2:i + 4], 16)); i += 4; continue
            if e in simple: out.append(simple[e]); i += 2; continue
        out += c.encode(); i += 1
    return out.decode("utf-8", "replace")


def cpu_ticks(pid):
    """utime + stime of a process in clock ticks, or None when /proc cannot say."""
    try:
        with open(f"/proc/{pid}/stat") as f: p = f.read().rsplit(")", 1)[1].split()
        return int(p[11]) + int(p[12])
    except (OSError, ValueError, IndexError): return None


def boot_offset():
    """CLOCK_BOOTTIME - CLOCK_MONOTONIC: grows by the time the machine spent suspended."""
    return time.clock_gettime(time.CLOCK_BOOTTIME) - time.monotonic()


class Shim:
    def __init__(self, argv, run_dir, sb=sbclient.call, clock=time.monotonic, offset=boot_offset, cpu=cpu_ticks, log=print, record_crash=None,
                 power_off=None, session="dsperate", beat_every=3.0, tick=0.5, exe_len=1, popen=subprocess.Popen):
        self.argv, self.run_dir, self.sb, self.clock, self.offset, self.cpu, self.log = list(argv), run_dir, sb, clock, offset, cpu, log
        self.record_crash = record_crash or (lambda rc: None)
        self.power_off = power_off or self._power_off
        self.session, self.beat_every, self.tick, self.exe_len, self.popen = session, beat_every, tick, exe_len, popen
        self.stopping = False
        self.proc = None
        self.busy = 0                           # control requests in flight: a long Wi-Fi join or a sleep is progress, not a hang
        self.last_off, self.woke_at = self.offset(), None
        self.last_cpu, self.last_move = None, self.clock()
        self.beats = 0

    # ---- control requests
    def handle(self, req):
        """One request (bytes) -> one reply (bytes)."""
        self.busy += 1
        try:
            head = req.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
            if head == "suspend": return self.suspend()
            if head == "wifi-status": return self.wifi_status()
            if head == "wifi-scan": return self.wifi_scan()
            if head == "wifi-join": return self.wifi_join(req.decode("utf-8", "replace"))
            return b"unknown"
        except Exception as e:      # noqa: BLE001 (a request never ends the shim; the type only, never the text: it may hold a passphrase)
            self.log(f"dsperate shim: request failed ({type(e).__name__})")
            return b"unknown"
        finally: self.busy -= 1

    def _sample(self):
        off = self.offset()
        if off - self.last_off > 1.0: self.woke_at = self.clock()      # the machine was suspended since the last look
        self.last_off = off

    def suspend(self):
        """The system's own sleep policy (docs/sleep.md). The power key and the lid reach our button daemon too, which suspends at once; DSperate's request comes after that
        sleep ended, so a suspend that ended just now is answered `resumed` without sleeping a second time."""
        self._sample()
        if self.woke_at is not None and self.clock() - self.woke_at < SUSPEND_GRACE: return b"resumed"
        deep = os.environ.get("ETERNALOS_DSPERATE_SLEEP_DEEP_S")      # bench only: a short deep-sleep timer, so the RTC wakes a device nobody is holding
        r = self.sb("power.sleep", **({"deep_after_s": int(deep)} if deep and deep.isdigit() else {}))
        if not r or not r.get("ok"): return b"failed"
        t0 = self.clock()
        while self.clock() - t0 < 12 * 3600:      # power.sleep returns at once; the cycle runs in sysbridge (suspend, timer wakes, deep sleep)
            time.sleep(0.5)
            st = self.sb("sleep.status")
            if st and st.get("ok") and (st.get("result") or {}).get("state") == "awake": break
        self._sample()
        return b"resumed"

    def wifi_status(self):
        r = self.sb("wifi.status")
        if not r or not r.get("ok"): return b"unknown"
        s = r.get("result") or {}
        if s.get("linked") and s.get("ssid"): return f"connected\t{esc_ssid(str(s['ssid']))}\t{s.get('ip') or ''}".encode()
        return b"off"

    def wifi_scan(self):
        st = self.sb("wifi.status")
        if st and st.get("ok") and (st.get("result") or {}).get("enabled") is False: return b"failed\tradio"
        r = self.sb("wifi.scan", fresh=True, timeout=30)
        if not r or not r.get("ok"): return b"failed"
        lines = ["ok"]
        for n in (r.get("result") or {}).get("networks") or []:
            ssid = str(n.get("ssid") or "")
            if ssid: lines.append(f"{int(n.get('signal') or 0)}\t{SEC_TO_DSP.get(n.get('security'), 'wpa')}\t{esc_ssid(ssid)}")
        return "\n".join(lines).encode()

    def wifi_join(self, text):
        parts = text.split("\n", 3)
        if len(parts) < 4: return b"failed\tnoanswer"
        _, ssid, passphrase, sec = parts
        r = self.sb("wifi.join", ssid=unesc_ssid(ssid), security=SEC_FROM_DSP.get(sec.strip(), "wpa2"), passphrase=passphrase, timeout=90)
        if r is None: return b"unknown"
        if not r.get("ok"):
            e = str(r.get("error") or "")
            return ("failed\t" + ("passphrase" if e in ("bad_value", "bad_request") else "radio" if e == "rfkill" else "noanswer")).encode()
        res = r.get("result") or {}
        if res.get("linked"):
            st = self.sb("wifi.status")
            return f"joined\t{((st or {}).get('result') or {}).get('ip') or ''}".encode()
        return ("failed\tauth" if res.get("error") == "bad_password" else "failed\tradio" if res.get("error") == "rfkill" else "failed\tnoanswer").encode()

    # ---- liveness and the sleep poll
    def progress(self):
        if self.busy or self.proc is None: return True
        t = self.cpu(self.proc.pid)
        if t is None: return True
        if t != self.last_cpu: self.last_cpu, self.last_move = t, self.clock()
        return self.clock() - self.last_move < HANG_S

    def keeper(self, stop):
        poll_ok, next_poll, nxt = True, 0.0, 0.0
        while not stop.wait(self.tick):
            self._sample()
            now = self.clock()
            if now >= nxt and self.progress():
                nxt = now + self.beat_every; self.beats += 1; self.sb("app.beat")
            if (poll_ok or now >= next_poll) and not self.busy:
                r = self.sb("app.poll", session=self.session, title_id="dsi-menu", boot_file="")
                if not r or not r.get("ok"): poll_ok, next_poll = False, now + 10; continue
                poll_ok = True
                want = (r.get("result") or {}).get("want")
                if want and want.get("op") in ("save", "load"):
                    self.sb("app.ack", seq=want["seq"], ok=False, title_id="dsi-menu", error="unsupported")

    # ---- one run of DSperate
    def run_once(self, argv):
        ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        os.makedirs(self.run_dir, exist_ok=True)
        env = dict(os.environ, OSPERATE="1", OSPERATE_RUN=self.run_dir, OSPERATE_CONTROL=str(theirs.fileno()))
        try: os.remove(os.path.join(self.run_dir, "next"))
        except OSError: pass
        self.proc = self.popen(argv, env=env, pass_fds=[theirs.fileno()])
        theirs.close()
        self.last_cpu, self.last_move = None, self.clock()
        stop = threading.Event(); k = threading.Thread(target=self.keeper, args=(stop,), daemon=True); k.start()
        try:
            while self.proc.poll() is None:
                r, _, _ = select.select([ours], [], [], 0.5)
                if not r: continue
                try: req = ours.recv(16384)
                except OSError: break
                if not req: break
                try: ours.send(self.handle(req))
                except OSError: break
            rc = self.proc.wait()
        finally:
            stop.set(); k.join(2); ours.close()
        return rc

    def next_argv(self):
        """The command line DSperate left in $OSPERATE_RUN/next (one argument a line, no argv[0]), else None: the home again. Only DSperate's own arguments are taken."""
        try:
            with open(os.path.join(self.run_dir, "next")) as f: args = [l.rstrip("\n") for l in f if l.strip()]
        except OSError: return None
        return self.argv[:self.exe_len] + args if args else None

    def _power_off(self):
        if os.environ.get("ETERNALOS_DSPERATE_POWEROFF") == "log": self.log("dsperate shim: power off asked (logged only)"); return True
        r = self.sb("power.off")
        return bool(r and r.get("ok"))

    def stop(self):
        self.stopping = True
        p = self.proc
        if p is not None and p.poll() is None:
            try: p.terminate()
            except OSError: pass

    def run(self):
        argv, tries = self.argv, []
        while True:
            rc = self.run_once(argv)
            if self.stopping or rc in (-signal.SIGTERM, -signal.SIGHUP): return 0
            if rc == EXIT_RELAUNCH:
                tries = [t for t in tries if self.clock() - t < RELAUNCH_WINDOW] + [self.clock()]
                if len(tries) > RELAUNCH_MAX: self.log("dsperate shim: relaunching too often; ending"); return 1
                argv = self.next_argv() or self.argv
                continue
            if rc == EXIT_POWER_OFF:
                self.log("dsperate shim: DSperate powered off; asking the system to")
                if self.power_off():
                    t = self.clock() + 60
                    while self.clock() < t and not self.stopping: time.sleep(0.5)      # the system is going down: stay until it does
                return 0
            if rc != 0: self.record_crash(rc)
            return rc if rc >= 0 else 128 - rc


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if "--" not in a or len(a) < 3 or a[0] != "--run-dir": print("usage: dsperateshim.py --run-dir DIR -- DSPERATE [args...]", file=sys.stderr); return 2
    run_dir, cmd = a[1], a[a.index("--") + 1:]
    try:
        import runtime
        rec = lambda rc: runtime.note_end("dsperate", rc)
    except Exception: rec = None     # noqa: BLE001 (no crash recorder on this host)
    sh = Shim(cmd, run_dir, record_crash=rec, log=lambda m: print(m, file=sys.stderr, flush=True))
    os.makedirs(run_dir, exist_ok=True)
    pidf = os.path.join(run_dir, "shim.pid")      # runtime.Real stops DSperate by signalling this process (not by closing its window: that ends DSperate with code 0 and skips the overlay flush SIGTERM does)
    try:
        with open(pidf + ".tmp", "w") as f: f.write(str(os.getpid()))
        os.replace(pidf + ".tmp", pidf)
    except OSError as e: print(f"dsperateshim: no pidfile ({e}); the stop falls back to the process name", file=sys.stderr, flush=True)
    signal.signal(signal.SIGTERM, lambda *_: sh.stop())
    signal.signal(signal.SIGINT, lambda *_: sh.stop())
    try: return sh.run()
    finally:
        try: os.remove(pidf)
        except OSError: pass


if __name__ == "__main__":
    sys.exit(main())
