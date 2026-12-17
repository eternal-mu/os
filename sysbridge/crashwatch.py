#!/usr/bin/env python3
"""Crash and error events, written by whatever notices (docs/crash-reports.md). Standard library only, never raises, never blocks:
a fault here must not make the thing it watches worse.

An event is one small JSON file in the spool (`/var/lib/eternalos/crash-spool`, made by sysbridge, sticky and writable by the kiosk user).
sysbridge's crashes.py picks it up, adds the scrubbed logs and a backtrace, and turns it into a report. This file only says WHAT happened:
process, signal or exit code, mode, uptime, and for errors the step and code.

  crashwatch.py run --name azahar [--ok 0,1] -- CMD ARGS...   runs CMD, passes its exit code on; an abnormal end writes an event
  crashwatch.py unit NAME                                     systemd ExecStopPost=: reads $SERVICE_RESULT, $EXIT_CODE, $EXIT_STATUS
  crashwatch.py error PROCESS STEP CODE                       a failure the user did not cause (a write error, a failed verify)
  crashwatch.py record --name N [--signal N] [--code N]       an end the caller already saw (the transition overlay)

A stop that was asked for (the wrapper got SIGTERM/SIGINT/SIGHUP, or systemd's stop) is never an event."""
import json
import os
import re
import secrets
import signal
import subprocess
import sys
import time

SPOOL = os.environ.get("ETERNALOS_CRASH_SPOOL", "/var/lib/eternalos/crash-spool")
MODE_FILE = "/run/eternalos/mode"
SPOOL_MAX = 50                      # a crash loop must not fill the disk: past this the newest events are dropped
EVENT_NAME = r"^ev-\d{10}-[0-9a-f]{8}\.json$"
CRASH_SIGNALS = {signal.SIGSEGV, signal.SIGABRT, signal.SIGBUS, signal.SIGILL, signal.SIGFPE, signal.SIGSYS, signal.SIGTRAP, signal.SIGXCPU,
                 signal.SIGXFSZ, signal.SIGKILL}
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)
# $EXIT_STATUS of a signalled unit is the signal's name without SIG
_SYSTEMD_BAD = {"exit-code", "signal", "core-dump", "timeout", "watchdog", "oom-kill", "resources", "start-limit-hit"}
KINDS = ("crash", "error")
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"   # report ids: no 0 O 1 I L (read aloud, typed on a d-pad)
CODE_BODY = r"KR-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}"
CODE = re.compile("^" + CODE_BODY + "$")   # the one definition: sysbridge/report.py and usbbridge/service.py use it
PROCESS_OF_UNIT = {"eternalos-usbd": "usbd"}   # what the user reads is the process name, not the unit file's


def signame(n):
    try:
        return signal.Signals(n).name
    except ValueError:
        return "SIG%d" % n


_STOP = {int(x) for x in STOP_SIGNALS}
_CRASH = {int(x) for x in CRASH_SIGNALS}


def classify(rc, stopping=False, ok=(0,)):
    """-> (signal name | None, exit code | None) for an abnormal end, or None when the end was normal or asked for.
    `rc` follows subprocess: negative = killed by that signal. 128+n from a shell is read as signal n for the crash signals only."""
    if rc is None:
        return None
    if rc < 0:
        n = -rc
        if n in _STOP or (stopping and n in (int(signal.SIGKILL), int(signal.SIGPIPE))):
            return None
        return (signame(n), None)
    if rc in ok:
        return None
    if 128 < rc < 160:
        n = rc - 128
        if n in _STOP:
            return None
        if n in _CRASH and not (stopping and n == int(signal.SIGKILL)):
            return (signame(n), None)
    if stopping:
        return None
    return (None, rc)


def _uptime():
    try:
        return int(float(open("/proc/uptime").read().split()[0]))
    except (OSError, ValueError, IndexError):
        return 0


def _mode():
    try:
        m = open(MODE_FILE).read().strip()
        if m == "twilight": return "dsi"     # reports know three systems; TWiLight Menu++ runs as DSi mode
        return m if m in ("3ds", "ds", "dsi") else "3ds"
    except OSError:
        return "3ds"


def write_event(event, spool=None, now=None):
    """Writes one event file. Returns its path, or None when the spool is full or unwritable (never raises)."""
    spool = spool or SPOOL
    try:
        os.makedirs(spool, exist_ok=True)
        try:
            full = sum(1 for n in os.listdir(spool) if n.startswith("ev-") and n.endswith(".json")) >= SPOOL_MAX
        except OSError:
            full = False    # the spool is write-only for the kiosk user; the ingest side bounds it
        if full:
            return None
        t = int(now if now is not None else time.time())
        ev = dict(event, v=1, time=t, uptime_s=_uptime(), mode=event.get("mode") or _mode())
        name = "ev-%010d-%s.json" % (t, secrets.token_hex(4))
        p = os.path.join(spool, name)
        tmp = p + ".part"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        with os.fdopen(fd, "w") as f:
            json.dump(ev, f)
        os.replace(tmp, p)
        return p
    except OSError:
        return None


def recent_event(spool=None, within=15, now=None):
    """True when some event was written in the last `within` seconds (a session end that follows its emulator's crash is not a second one)."""
    spool = spool or SPOOL
    now = now if now is not None else time.time()
    try:
        return any(n.startswith("ev-") and n.endswith(".json") and now - os.path.getmtime(os.path.join(spool, n)) <= within for n in os.listdir(spool))
    except PermissionError:
        # the kiosk user (kiosk.service's ExecStopPost) can search the spool but not list it: its directory mtime moves with every event written
        try:
            return now - os.path.getmtime(spool) <= within
        except OSError:
            return False
    except OSError:
        return False


def record_end(name, rc, stopping=False, ok=(0,), pid=None, unit=None, spool=None):
    """Writes a crash event when `rc` is an abnormal end. Returns the path or None."""
    c = classify(rc, stopping, ok)
    if c is None:
        return None
    sig, code = c
    ev = {"kind": "crash", "process": name, "signal": sig, "code": code}
    if pid:
        ev["pid"] = int(pid)
    if unit:
        ev["unit"] = unit
    return write_event(ev, spool)


def record_error(process, step, code, detail=None, spool=None):
    """A failure the user did not cause. `detail` is short fixed text (never a path or a name): it is scrubbed again, but do not rely on that."""
    ev = {"kind": "error", "process": str(process)[:40], "step": str(step)[:60], "error": str(code)[:60]}
    if detail:
        ev["detail"] = str(detail)[:200]
    return write_event(ev, spool)


STOP_GRACE = 0.5
SESSION_PROCS = ("azahar", "melonDS")


def _unit_state(unit):
    """systemd's ActiveState of `unit` ("" when it can not be read)."""
    try:
        return subprocess.run(["systemctl", "show", "-p", "ActiveState", "--value", unit], capture_output=True, text=True, timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def run(name, argv, ok=(0,), spool=None):
    """Runs argv, forwards stop signals, returns the exit code the way a shell would (128+n for a signal)."""
    state = {"stopping": False}
    try:
        p = subprocess.Popen(argv)
    except OSError as e:
        record_error(name, "start", "exec_failed", e.strerror, spool=spool)
        return 127

    def fwd(sig, _frame):
        state["stopping"] = True
        try:
            p.send_signal(sig)
        except OSError:
            pass
    for s in STOP_SIGNALS:
        signal.signal(s, fwd)
    rc = p.wait()
    if rc not in ok and not state["stopping"]:
        # The emulator lives in the login session scope, so kiosk.service's stop never signals us: its unit state says it is a stop. Ask at once (a restart is
        # back to "active" within a second), then give a stop signal that is still on its way a moment (systemd signals the cgroup at once).
        if name in SESSION_PROCS and _unit_state("kiosk") == "deactivating":
            state["stopping"] = True
        else:
            time.sleep(STOP_GRACE)
    record_end(name, rc, state["stopping"], ok, pid=p.pid, spool=spool)
    return 128 - rc if rc < 0 else rc


def unit_end(name, env=None, spool=None):
    """ExecStopPost: a unit that ended on a fault. `Restart=` makes it start again; this only notes why it ended."""
    env = env if env is not None else os.environ
    res = env.get("SERVICE_RESULT", "success")
    if res not in _SYSTEMD_BAD:
        return None
    if name == "kiosk" and recent_event(spool):
        return None  # the emulator under the session already wrote the more useful event
    how, st = env.get("EXIT_CODE", ""), env.get("EXIT_STATUS", "")
    ev = {"kind": "crash", "process": PROCESS_OF_UNIT.get(name, name), "unit": name, "result": res, "signal": None, "code": None}
    if how in ("killed", "dumped") and st:
        s = st if st.startswith("SIG") else "SIG" + st.upper()
        if s in ("SIGTERM", "SIGINT", "SIGHUP"):
            return None
        ev["signal"] = s
    elif st.isdigit():
        ev["code"] = int(st)
    elif res in ("timeout", "watchdog", "oom-kill"):
        ev["code"] = None
    pid = env.get("MAINPID", "")
    if pid.isdigit() and int(pid) > 1:
        ev["pid"] = int(pid)
    return write_event(ev, spool)


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    try:
        if not a:
            return 0
        verb, rest = a[0], a[1:]
        if verb == "run":
            name, ok = "app", (0,)
            while rest and rest[0] != "--":
                if rest[0] == "--name" and len(rest) > 1:
                    name, rest = rest[1], rest[2:]
                elif rest[0] == "--ok" and len(rest) > 1:
                    ok = tuple(int(x) for x in rest[1].split(",") if x.strip().isdigit())
                    rest = rest[2:]
                else:
                    break
            if rest and rest[0] == "--":
                rest = rest[1:]
            if not rest:
                return 2
            return run(name, rest, ok)
        if verb == "unit" and rest:
            unit_end(rest[0])
        elif verb == "error" and len(rest) >= 3:
            record_error(rest[0], rest[1], rest[2], rest[3] if len(rest) > 3 else None)
        elif verb == "record":
            name, sig, code = "app", None, None
            while rest:
                if rest[0] == "--name" and len(rest) > 1:
                    name = rest[1]
                elif rest[0] == "--signal" and len(rest) > 1:
                    sig = int(rest[1])
                elif rest[0] == "--code" and len(rest) > 1:
                    code = int(rest[1])
                rest = rest[2:]
            record_end(name, -sig if sig else code)
    except Exception:  # noqa: BLE001  (a watcher never breaks what it watches)
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
