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
# the fake sysbridge answers what the patched Other asks: the heartbeat, the HOME counter (`sb["toggles"]`), the home list, and the Switch/Close rows (`sb["answer"]`)
sb = {"toggles": 0, "answer": '{"ok":true}', "asked": []}
HOMES = {"id": 1, "ok": True, "result": {"current": "other", "homes": [{"id": "3ds", "label": "3DS", "enabled": True}, {"id": "other", "label": "Other", "enabled": True},
                                                                 {"id": "psp", "label": "PSP", "enabled": False}]}}
def fake_sysbridge():
    s = socket.socket(socket.AF_UNIX); s.bind(os.environ["ETERNALOS_SYSBRIDGE"]); s.listen(4)
    while True:
        c, _ = s.accept(); line = c.makefile().readline().strip(); reply = '{"ok":true}'
        if '"app.beat"' in line: beats.append(line)
        elif '"overlay.state"' in line: reply = json.dumps({"id": 1, "ok": True, "toggles": sb["toggles"]}, separators=(",", ":"))
        elif '"homes.status"' in line: reply = json.dumps(HOMES, separators=(",", ":"))
        elif '"mode.switch"' in line or '"mode.return"' in line: sb["asked"].append(line); reply = sb["answer"]
        c.sendall(reply.encode() + b"\n"); c.close()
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
check("status_reports_only_supported_caps", st and st["caps"] == ["status", "ping", "quit", "refresh", "overlay", "key", "press", "tap"])
mv = wait(moving, 120)
check("menu_title_running_and_flipping", mv and mv["title_id"] == "0005001010040100", title_id=(mv or {}).get("title_id"), flips=(mv or {}).get("flips"))
check("ping", otherhome.ctl(SOCK, "ping") == {"ok": True}); check("bad_verb_refused", otherhome.ctl(SOCK, "lid closed") == {"ok": False, "error": "bad_command"})
# slice 2: the menu says it is the menu, and `refresh` rescans the installed titles and reboots the idle menu (a tile installed while it runs shows up)
check("status_in_menu", mv["in_menu"] is True and mv["refreshes"] == 0 and mv["last_error"] == "", status={k: mv.get(k) for k in ("in_menu", "refreshes", "last_error")})
check("refresh_ok", otherhome.ctl(SOCK, "refresh") == {"ok": True})
# the patch reboots only after the menu has presented 900 frames, and a fresh store boots slowly at first: wait for it, then for the new menu to present
rs = wait(lambda: (lambda r: r and r.get("refreshes") == 1 and r)(otherhome.ctl(SOCK, "status")), 120)
rs2 = wait(lambda: (lambda r: r and r.get("in_menu") and r.get("title_running") and r.get("flips", 0) > 0 and r)(otherhome.ctl(SOCK, "status")), 60)
check("refresh_done_and_menu_back", bool(rs and rs.get("refreshes") == 1 and rs2 and rs2.get("in_menu") and rs2.get("title_running") and rs2.get("flips", 0) > 0 and rs2.get("last_error") == ""), refreshes=(rs or {}).get("refreshes"), flips=(rs2 or {}).get("flips"))
fresh = otherhome.read_status(os.path.join(RUN, "other-status.json"), pids=lambda: runtime.pids("other"))
check("status_file_fresh_and_names_the_running_other", fresh is not None)
time.sleep(7); b1 = wait(lambda: len(beats) >= 2 and beats[:], 20)
check("heartbeat_reaches_sysbridge", b1 and all('"app.beat"' in x for x in beats), beats=len(beats), status_beats=(other_status() or {}).get("beats"))
agent_pid = int(open(os.path.join(RUN, "agent.pid")).read()); check("keeper_running", runtime.alive(agent_pid), pid=agent_pid)
pid1 = runtime.pids("other")

# slice 3: the HOME overlay and suspend over the running guest (here the Other Menu itself: no title can be launched without driving its touch UI)
def ovl(): return otherhome.ctl(SOCK, "status") or {}
def until(f, t=6):
    end = time.time() + t
    while time.time() < end:
        v = f()
        if v: return v
        time.sleep(0.1)
    return None
def flips_still(): a = ovl().get("flips"); time.sleep(1.5); return a == ovl().get("flips")
st0 = ovl()
check("overlay_closed_at_first", st0["overlay_open"] is False and st0["suspended"] is False and st0["overlay_rows"] == [] and st0["overlay_focus"] == -1)
check("key_refused_while_closed", otherhome.ctl(SOCK, "key cross") == {"ok": False, "error": "overlay_closed"})
check("bad_overlay_verbs_refused", otherhome.ctl(SOCK, "overlay sideways") == {"ok": False, "error": "bad_command"} and otherhome.ctl(SOCK, "key l") == {"ok": False, "error": "bad_command"})
check("overlay_open_ok", otherhome.ctl(SOCK, "overlay open") == {"ok": True})
o = until(lambda: ovl().get("overlay_open") and ovl())
check("overlay_open_suspends_the_guest", o and o["suspended"] is True and o["title_running"] is True and o["in_menu"] is True, suspended=(o or {}).get("suspended"))
check("overlay_rows_in_the_menu", o and o["overlay_rows"] == ["Resume", "Close", "Switch to 3DS", "Switch to PSP"] and o["overlay_focus"] == 0, rows=(o or {}).get("overlay_rows"))
time.sleep(1.5)   # the GPU thread drains what the guest had queued
check("guest_frames_stop_while_suspended", flips_still(), flips=ovl().get("flips"))
b0 = ovl()["beats"]; time.sleep(7)
check("heartbeat_goes_on_while_suspended", ovl()["beats"] > b0 and ovl()["suspended"], beats=(b0, ovl()["beats"]))
check("overlay_down_moves_the_focus", otherhome.ctl(SOCK, "key down") == {"ok": True} and until(lambda: ovl()["overlay_focus"] == 1))
otherhome.ctl(SOCK, "key down"); until(lambda: ovl()["overlay_focus"] == 2); otherhome.ctl(SOCK, "key cross")
c = until(lambda: ovl().get("overlay_confirm") and ovl())
check("switch_row_asks_first", c and c["overlay_confirm"] == "Switch to 3DS?" and not sb["asked"], confirm=(c or {}).get("overlay_confirm"))
otherhome.ctl(SOCK, "key circle"); c = until(lambda: ovl()["overlay_confirm"] == "" and ovl())
check("cancel_goes_back_to_the_rows", c and c["overlay_open"] and c["suspended"] and c["overlay_focus"] == 2 and not sb["asked"])
otherhome.ctl(SOCK, "key down"); c = until(lambda: ovl()["overlay_focus"] == 0 and ovl())
check("greyed_home_is_skipped", c is not None, focus=ovl()["overlay_focus"])
check("resume_closes_and_releases", otherhome.ctl(SOCK, "key cross") == {"ok": True} and until(lambda: not ovl()["overlay_open"] and not ovl()["suspended"]))
mv3 = wait(moving, 30)
check("guest_frames_move_again_after_resume", mv3 and mv3["in_menu"] and mv3["title_running"], flips=(mv3 or {}).get("flips"))
# the HOME counter of sysbridge opens and closes it (the first reading is a baseline, a rise is a toggle)
time.sleep(0.6); sb["toggles"] += 1
check("home_counter_opens_it", until(lambda: ovl()["overlay_open"] and ovl()["suspended"]) is not None)
time.sleep(0.5); sb["toggles"] += 1
check("home_counter_closes_it", until(lambda: not ovl()["overlay_open"] and not ovl()["suspended"]) is not None)
# Switch, refused by sysbridge: the overlay closes and the guest goes on
sb["answer"] = '{"ok":false}'
otherhome.ctl(SOCK, "overlay open"); until(lambda: ovl()["overlay_open"])
for k in ("key down", "key down", "key cross", "key cross"): otherhome.ctl(SOCK, k); time.sleep(0.3)
check("switch_yes_asks_sysbridge", until(lambda: any('"mode":"3ds"' in x for x in sb["asked"])) is not None, asked=sb["asked"][-1:])
check("refused_switch_resumes", until(lambda: not ovl()["overlay_open"] and not ovl()["suspended"]) is not None)
# Close in the menu leaves the home through sysbridge (mode.return), not by itself
sb["answer"] = '{"ok":true}'; sb["asked"].clear()
otherhome.ctl(SOCK, "overlay open"); until(lambda: ovl()["overlay_open"])
for k in ("key down", "key cross"): otherhome.ctl(SOCK, k); time.sleep(0.3)
check("close_in_menu_asks_mode_return", until(lambda: any('"mode.return"' in x for x in sb["asked"])) is not None and not any("mode.switch" in x for x in sb["asked"]))
check("close_released_the_guest", until(lambda: not ovl()["overlay_open"] and not ovl()["suspended"]) is not None)
# quit while it is open must still end the process (parked cores are released first)
otherhome.ctl(SOCK, "overlay open"); until(lambda: ovl()["overlay_open"])
check("quit_while_suspended_exits", otherhome.ctl(SOCK, "quit") == {"ok": True} and wait(lambda: not runtime.pids("other"), 30) is not None)
rc = mode(["other", "--storage", STORE]); check("restart_after_quit_exit_0", rc == 0, rc=rc)
pid1 = wait(lambda: runtime.pids("other"), 30) or pid1; wait(moving, 120)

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
