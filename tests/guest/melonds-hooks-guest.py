#!/usr/bin/env python3
"""Runs INSIDE the VM (root): the melonDS patch's hooks against a fake sysbridge. Started by tests/melonds-hooks.sh.
DS part needs only our own homebrew stub (FreeBIOS, no user files); the DSi part runs when the user's own DSi files were put on the data disk.
Prints PASS/FAIL per check and 'hooks-guest: ALL PASS'."""
import glob, json, os, socket, subprocess, sys, time
RUN = "/tmp/dsrun"; os.environ["ETERNALOS_RUN"] = RUN; os.environ["ETERNALOS_LIBS"] = "/opt/melonds/libs"
sys.path.insert(0, "/opt/eternalos/modes/common")
import modelib, runtime

FAKE, FCTL, FLOG, CTL = "/tmp/fake-sb.sock", "/tmp/fake-sb.ctl", "/tmp/fake-sb.log", f"{RUN}/melonds.sock"
failed = 0


def check(name, ok, extra=""):
    global failed
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra and not ok else ""), flush=True)
    failed |= not ok


def uds(path, line, t=5):
    s = socket.socket(socket.AF_UNIX); s.settimeout(t); s.connect(path); s.sendall((line + "\n").encode())
    r = s.makefile().readline(); s.close(); return r.strip()


def ctl(line, t=20): return json.loads(uds(CTL, line, t))
def fake(line): return uds(FCTL, line)
def status():
    try: return json.load(open(f"{RUN}/melonds-status.json"))
    except (OSError, ValueError): return {}
def live(): return json.loads(uds(CTL, "status"))
def flog(): return [json.loads(l) for l in open(FLOG)] if os.path.exists(FLOG) else []
def wait(fn, t=15, step=0.3):
    end = time.time() + t
    while time.time() < end:
        try:
            v = fn()
            if v: return v
        except (OSError, ValueError, KeyError, TypeError): pass
        time.sleep(step)
    return None


M = modelib.load_modes(); M["melonds"]["binary"] = "/opt/melonds/melonDS"
real = runtime.Real(M, "/storage")
EXTRA = {"ETERNALOS_SYSBRIDGE": FAKE, "ETERNALOS_CTL": CTL, "ETERNALOS_RUN": RUN, "ETERNALOS_TEST_HOOKS": "1", "ETERNALOS_SHOT_DIR": f"{RUN}/shots"}


def launch(mode, game, bios):
    for kind in ("melonds", "azahar"):
        if runtime.pids(M["melonds"]["process"] if kind == "melonds" else M["modes"]["3ds"]["process"]): real.stop(kind)
    wait(lambda: not runtime.pids("melonDS") and not runtime.pids("azahar"), 20)
    for f in (f"{RUN}/melonds-status.json", CTL): 
        if os.path.exists(f): os.unlink(f)
    if mode == "dsi": real.prepare(mode)   # the product's order (modelib.switch): the NAND work copy state/dsi/nand.bin exists before the config names it
    real.write_config(mode, game)
    toml = f"{real.env['XDG_CONFIG_HOME']}/melonDS/melonDS.toml"
    if not bios:  # FreeBIOS: no BIOS files for the DS part
        t = open(toml).read().replace("ExternalBIOSEnable = true", "ExternalBIOSEnable = false"); open(toml, "w").write(t)
    real.env.update(EXTRA); real.start(mode, game)
    ok = wait(lambda: status().get("ticks", 0) > 20 and live()["console"] == mode.replace("ds", "ds"), 60)
    return ok


os.makedirs(RUN, exist_ok=True); subprocess.run(["chown", "kiosk:kiosk", RUN]); open(FLOG, "w").close()
fp = subprocess.Popen([sys.executable, "/opt/eternalos/tests/fake-sysbridge.py", FAKE, FCTL, FLOG, "/opt/eternalos/tests/overlay_rows.json"])
time.sleep(1); fake("set power.percent 80")

print("== DS mode, homebrew stub, FreeBIOS")
check("melonDS (patched) starts, its loop ticks and the status file appears", launch("ds", "/storage/games/mbx.nds", False))
s0 = live()
if os.environ.get("HOOKS_ONLY") == "shot":   # dev aid: open the overlay and stop, so the panels can be captured by hand
    ctl("overlay open"); print("overlay open, waiting"); time.sleep(int(os.environ.get("HOLD", "90"))); sys.exit(0)
check("control line answers `status` (console ds, running)", s0.get("console") == "ds" and s0.get("running"))

# ---- mailbox
check("mailbox: the guest's block is found and its request forwarded", wait(lambda: live()["mailbox"]["bound"] and live()["mailbox"]["requests"] >= 1, 20))
check("mailbox: sysbridge saw the guest's line and the reply was written back", wait(lambda: live()["mailbox"]["served"] >= 1, 10)
      and any(r.get("cmd") == "ping" and r.get("id") == 7 for r in flog()))
sv = ctl("state save 5")
data = open(sv["state"], "rb").read() if sv.get("ok") else b""
check("mailbox: the reply is in the guest's RAM (found in a saved state)", b'{"v":1,"id":7,"ok":true,"result":{"pong":true}}' in data, sv)

# ---- liveness
n0 = len([r for r in flog() if r["cmd"] == "app.beat"]); time.sleep(7)
n1 = len([r for r in flog() if r["cmd"] == "app.beat"])
check("beat: the emulation loop beats about every 3 s", n1 - n0 >= 2, f"{n0}->{n1}")
sys.path.insert(0, "/opt/eternalos/modes/common"); import agent
check("agent: sees the patched emulator, so its stand-in beat and its app.poll stay off", agent.patched() is not None)
t_h = time.time(); ctl("hang 14"); time.sleep(16)
bt = [r["t"] for r in flog() if r["cmd"] == "app.beat"]
gap = [t for t in bt if t_h + 4 < t < t_h + 13]
check("beat: stops while the emulation loop hangs (14 s hang, none in the middle)", not gap, f"{gap}")
check("beat: resumes when the loop is back", wait(lambda: any(t > t_h + 14.5 for t in [r["t"] for r in flog() if r["cmd"] == "app.beat"]), 8))

# ---- hardware to the guest (DS)
fake("set power.percent 5")
check("battery: low sysbridge percent clears the DS 'battery okay' bit", wait(lambda: live()["battery"]["guest_okay"] == 0, 8), live().get("battery"))
fake("set power.percent 80")
check("battery: back to okay", wait(lambda: live()["battery"]["guest_okay"] == 1, 8))
n = len([r for r in flog() if r["cmd"] == "power.sleep"]); ctl("lid closed")
check("lid: closed reaches the guest and takes the sleep path (power.sleep)", wait(lambda: live()["lid"]["guest_closed"] == 1, 5)
      and wait(lambda: len([r for r in flog() if r["cmd"] == "power.sleep"]) == n + 1, 5))
ctl("lid open"); check("lid: open reaches the guest", wait(lambda: live()["lid"]["guest_closed"] == 0, 5))

# ---- states: control line, overlay slots, sleep protocol
check("state: save to slot 3 writes a file, load answers ok", ctl("state save 3").get("ok") and ctl("state load 3").get("ok") and live()["states"]["loaded"] >= 1)
check("state: loading an empty slot is refused", not ctl("state load 9").get("ok") and ctl("state load 9").get("error") == "state_missing")
fake("want save 99")
ack = wait(lambda: [r for r in flog() if r["cmd"] == "app.ack" and r.get("ok") and r.get("seq") == 1], 10)
check("sleep protocol: app.poll save -> state written (slot 99 mapped to the reserved slot) and acked", ack and ack[0]["state"].endswith(".ml8") and os.path.exists(ack[0]["state"]), ack)
fake("want load 99")
check("sleep protocol: app.poll load -> loaded and acked ok", wait(lambda: [r for r in flog() if r["cmd"] == "app.ack" and r.get("ok") and r.get("seq") == 2], 10))
if ack: os.unlink(ack[0]["state"])
fake("want load 99")
miss = wait(lambda: [r for r in flog() if r["cmd"] == "app.ack" and r.get("seq") == 3], 10)
check("sleep protocol: a missing state is acked state_missing, not ok", miss and not miss[0]["ok"] and miss[0].get("error") == "state_missing", miss)

# ---- overlay
ctl("ff on"); check("fast forward switch reaches the emulator", live()["ff"]); ctl("ff off")
check("overlay: opens (control line), emulation pauses", ctl("overlay open").get("ok") and wait(lambda: live()["overlay"]["open"] and not live()["running"], 8))
time.sleep(1); shot = ctl("screenshot"); png = wait(lambda: glob.glob(f"{RUN}/shots/*.png"), 8)
check("overlay: a screenshot lands as a PNG", png and open(png[0], "rb").read(8) == b"\x89PNG\r\n\x1a\n", png)
ctl("overlay close")
check("overlay: closes, emulation runs again", wait(lambda: not live()["overlay"]["open"] and live()["running"], 8))
fake("toggle")
check("overlay: the sysbridge trigger (overlay.toggle counter) opens it", wait(lambda: live()["overlay"]["open"], 6))
fake("toggle")
check("overlay: the same trigger closes it", wait(lambda: not live()["overlay"]["open"] and live()["running"], 6))
check("overlay: opened at least twice in total", live()["overlay"]["opens"] >= 2)

# ---- DSi
dsi = os.path.exists("/storage/eternalos/system/dsi/nand.bin")
print("== DSi mode" + ("" if dsi else "  (skipped: no DSi files on the data disk)"))
if dsi:
    check("DSi: the DSi Menu boots under the patched emulator", launch("dsi", None, True))
    time.sleep(8)
    fake("set power.level 2"); fake("set power.charging true")
    check("battery: level 2 -> BPTWL 0x3, charging", wait(lambda: live()["battery"]["guest_level"] == 3 and live()["battery"]["guest_charging"] == 1, 8), live().get("battery"))
    fake("set power.level 5"); check("battery: level 5 -> BPTWL 0xF", wait(lambda: live()["battery"]["guest_level"] == 15, 8))
    fake("set brightness 100"); check("brightness: store 100 -> DSi step 4", wait(lambda: live()["brightness"]["guest_step"] == 4, 8), live().get("brightness"))
    fake("set brightness 30"); check("brightness: store 30 -> DSi step 1", wait(lambda: live()["brightness"]["guest_step"] == 1, 8))
    ctl("guestbright 3")
    check("brightness: the guest's own change (step 3) is written to the store as 75 and stays", wait(lambda: any(
        r["cmd"] == "settings.set" and r.get("value") == 75 for r in flog()), 6) and wait(lambda: live()["brightness"]["guest_step"] == 3, 3) and
        (time.sleep(3) or live()["brightness"]["guest_step"] == 3))
    p0 = live()["power_button"]["presses"]; ctl("power hold"); time.sleep(0.2)
    check("power button: hold reaches the guest", live()["power_button"]["held"] == 1 and live()["power_button"]["presses"] == p0 + 1)
    ctl("power release"); check("power button: release", wait(lambda: live()["power_button"]["held"] == 0, 3))
    check("overlay on the DSi: opens and closes", ctl("overlay open").get("ok") and wait(lambda: live()["overlay"]["open"], 6) and ctl("overlay close").get("ok") and wait(lambda: not live()["overlay"]["open"], 6))

for kind in ("melonds",):
    if runtime.pids("melonDS"): real.stop(kind)
fp.terminate()
print("hooks-guest: " + ("FAILURES" if failed else "ALL PASS"))
sys.exit(1 if failed else 0)
