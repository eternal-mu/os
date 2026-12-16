"""Crash recovery and the hung-Azahar watchdog."""
import time
from ..core import test, expect


def azpid(t):
    out = t.shell("pgrep -n -x azahar")[1].split()
    return out[-1] if out else ""


def back_home(t, old, limit):
    t0 = time.time()
    t.wait_for(lambda: azpid(t) not in ("", old) and t.at_home(), limit, 0.5, "a new Azahar at HOME within %ss" % limit)
    return time.time() - t0


@test("recovery", "recovery.crash_to_home", "Killed Azahar (SIGSEGV): HOME is back within 20 s", needs=("our_image",), timeout=120)
def crash(t):
    old = azpid(t); expect(old, "no azahar process to kill")
    t.shell("kill -SEGV %s" % old)
    s = back_home(t, old, 20); t.metric("recover_s", round(s, 1))


@test("recovery", "recovery.hang_watchdog", "Hung Azahar (SIGSTOP): watchdog restarts to HOME within 45 s", needs=("our_image",), timeout=180)
def hang(t):
    t.ensure_home()
    old = azpid(t); expect(old, "no azahar process to hang")
    t.shell("kill -STOP %s" % old)
    s = back_home(t, old, 45); t.metric("recover_s", round(s, 1))
