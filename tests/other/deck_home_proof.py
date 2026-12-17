#!/usr/bin/env python3
"""Deck proof of the Other home through the real mode manager (modes/eternalos-mode): start it, query the patched Other's control socket, switch away and back,
check the heartbeat and the two refusals. Not a unit test: it needs a built Other and the user's own firmware, both private.
  OTHER_BIN=<patched Other> STORE=<dir whose eternalos/system/other/mlc01 is the user's firmware> DISPLAY=:0 python3 tests/other/deck_home_proof.py
The session is replaced by plain processes (the Deck has no sway): _exec starts the command under $DISPLAY, _close_app asks Other to `quit` on its control socket.
The second home is a stub named `azahar` (a renamed sleep). Prints one JSON object; exit 0 when every check passed. Nothing of the firmware is printed."""
import json, os, runpy, shutil, signal, socket, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
BIN, STORE = os.environ["OTHER_BIN"], os.environ["STORE"]
T = tempfile.mkdtemp(prefix="other-proof-"); RUN = os.path.join(T, "run"); os.makedirs(RUN)
os.environ.update(ETERNALOS_RUN=RUN, ETERNALOS_USER=os.environ.get("USER", "deck"), ETERNALOS_NO_TRANSITION="1",
                  ETERNALOS_DEVICE_PROFILE=os.path.join(ROOT, "devices", "deck", "device.json"), ETERNALOS_SYSBRIDGE=os.path.join(T, "sb.sock"))
sys.path.insert(0, os.path.join(ROOT, "modes", "common"))
import otherhome, modelib, runtime  # noqa: E402

stub = os.path.join(T, "azahar"); os.symlink(shutil.which("sleep"), stub)
_load = modelib.load_modes
def load(path=None):
    m = _load(path); m["other"] = dict(m["other"], binary=BIN); m["modes"]["3ds"] = dict(m["modes"]["3ds"], launch=[stub, "600"]); return m
modelib.load_modes = load
SOCK = os.path.join(RUN, "other.sock")
procs = []


class Session(runtime.Real):
    def _exec(self, cmd):
        env = dict(os.environ, DISPLAY=os.environ.get("DISPLAY", ":0"))
        procs.append(subprocess.Popen(["sh", "-c", cmd], env=env, start_new_session=True))
        return type("P", (), {"returncode": 0, "stderr": "", "stdout": ""})()

    def _close_app(self, app):
        if app == "info.other.Other": otherhome.ctl(SOCK, "quit")
        else:
            for p in runtime.pids("azahar"): os.kill(p, signal.SIGTERM)

    def arrange(self, *a, **k): pass


runtime.Real = Session
_hm = modelib.home_missing
modelib.home_missing = lambda m, modes, storage: [] if m == "3ds" else _hm(m, modes, storage)   # the 3DS stand-in has no files to need
beats = []
def fake_sysbridge():
    s = socket.socket(socket.AF_UNIX); s.bind(os.environ["ETERNALOS_SYSBRIDGE"]); s.listen(4)
    while True:
        c, _ = s.accept(); line = c.makefile().readline(); beats.append(line.strip()); c.sendall(b'{"ok":true}\n'); c.close()
threading.Thread(target=fake_sysbridge, daemon=True).start()

mode = runpy.run_path(os.path.join(ROOT, "modes", "eternalos-mode"), run_name="eternalos_mode")["main"]
out, ok = {}, True


def check(name, cond, **info):
    global ok
    ok &= bool(cond); out[name] = dict(ok=bool(cond), **info)
    print(("ok   " if cond else "FAIL ") + name, json.dumps(info) if info else "", flush=True)


def wait(f, t=90):
    end = time.time() + t
    while time.time() < end:
        v = f()
        if v: return v
        time.sleep(0.5)
    return None


def other_status(): return otherhome.ctl(SOCK, "status")
def moving():
    a = other_status(); time.sleep(2); b = other_status()
    return a and b and b["flips"] > a["flips"] and b["title_running"] and b


rc = mode(["other", "--storage", STORE]); check("mode_start_exit_0", rc == 0, rc=rc)
st = wait(lambda: other_status()); check("control_socket_answers_status", st and st["ok"] and st["v"] == 1, caps=(st or {}).get("caps"))
check("status_reports_only_supported_caps", st and st["caps"] == ["status", "ping", "quit", "refresh"])
mv = wait(moving, 120)
check("menu_title_running_and_flipping", mv and mv["title_id"] == "0005001010040100", title_id=(mv or {}).get("title_id"), flips=(mv or {}).get("flips"))
check("ping", otherhome.ctl(SOCK, "ping") == {"ok": True}); check("bad_verb_refused", otherhome.ctl(SOCK, "lid closed") == {"ok": False, "error": "bad_command"})
# slice 2: the menu says it is the menu, and `refresh` rescans the installed titles and reboots the idle menu (a tile installed while it runs shows up)
check("status_in_menu", mv["in_menu"] is True and mv["refreshes"] == 0 and mv["last_error"] == "", status={k: mv.get(k) for k in ("in_menu", "refreshes", "last_error")})
check("refresh_ok", otherhome.ctl(SOCK, "refresh") == {"ok": True})
for _ in range(80):
    rs = otherhome.ctl(SOCK, "status")
    if rs and rs.get("refreshes") == 1: break
    time.sleep(0.25)
time.sleep(8)   # the menu boots again
rs2 = otherhome.ctl(SOCK, "status")
check("refresh_done_and_menu_back", bool(rs and rs.get("refreshes") == 1 and rs2 and rs2.get("in_menu") and rs2.get("title_running") and rs2.get("flips", 0) > 0 and rs2.get("last_error") == ""), refreshes=(rs or {}).get("refreshes"), flips=(rs2 or {}).get("flips"))
fresh = otherhome.read_status(os.path.join(RUN, "other-status.json"), pids=lambda: runtime.pids("other"))
check("status_file_fresh_and_names_the_running_other", fresh is not None)
time.sleep(7); b1 = wait(lambda: len(beats) >= 2 and beats[:], 20)
check("heartbeat_reaches_sysbridge", b1 and all('"app.beat"' in x for x in beats), beats=len(beats), status_beats=(other_status() or {}).get("beats"))
agent_pid = int(open(os.path.join(RUN, "agent.pid")).read()); check("keeper_running", runtime.alive(agent_pid), pid=agent_pid)
pid1 = runtime.pids("other")

rc = mode(["3ds", "--storage", STORE]); check("switch_away_exit_0", rc == 0, rc=rc)
check("other_stopped_gracefully", wait(lambda: not runtime.pids("other"), 30) is not None and not runtime.pids("other"))
check("other_home_running", bool(runtime.pids("azahar")))
check("status_file_gone_with_other", otherhome.read_status(os.path.join(RUN, "other-status.json"), pids=lambda: runtime.pids("other")) is None)
check("mode_file_says_3ds", open(os.path.join(STORE, "eternalos", "mode")).read().strip() == "3ds")

rc = mode(["other", "--storage", STORE]); check("switch_back_exit_0", rc == 0, rc=rc)
mv2 = wait(moving, 120)
check("menu_running_again", mv2 and mv2["title_id"] == "0005001010040100" and runtime.pids("other") != pid1, flips=(mv2 or {}).get("flips"))
[pr.poll() for pr in procs]     # reap the stub: this script started it, so a stopped one is a zombie until then
check("azahar_stub_stopped", not runtime.pids("azahar"))

# the two refusals, before anything is stopped
rc = mode(["3ds", "--storage", STORE]); wait(lambda: not runtime.pids("other"), 30)
empty = tempfile.mkdtemp(prefix="other-nofw-", dir=T)
rc = mode(["other", "--storage", empty]); check("absent_firmware_refused", rc == 2 and not runtime.pids("other"), rc=rc)
os.environ["ETERNALOS_DEVICE_PROFILE"] = os.path.join(ROOT, "devices", "rgds", "device.json")
rc = mode(["other", "--storage", STORE]); check("rgds_profile_refused", rc == 2 and not runtime.pids("other"), rc=rc)

for p in runtime.pids("azahar") + runtime.pids("other"): os.kill(p, signal.SIGTERM)
try: os.kill(agent_pid, signal.SIGTERM)
except OSError: pass
print(json.dumps({"all_ok": ok}))
sys.exit(0 if ok else 1)
