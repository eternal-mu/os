#!/usr/bin/env python3
"""Runs INSIDE the VM (root): the DS and DSi settings applets' selftest builds in the patched melonDS (FreeBIOS, no Nintendo files) against the REAL
sysbridge. Started by tests/ds-dsi-applets.sh. Each applet walks every page and sets each store key through its own UI; we read the store from the
outside and check every key of every page took a new value through the mailbox -> sysbridge -> store path. Prints PASS/FAIL, 'applets-guest: ALL PASS'."""
import json, os, socket, subprocess, sys, time
RUN = "/tmp/dsrun"; os.environ["ETERNALOS_RUN"] = RUN; os.environ["ETERNALOS_LIBS"] = "/opt/melonds/libs"
sys.path.insert(0, "/opt/eternalos/modes/common")
import modelib, runtime

SB = os.environ.get("ETERNALOS_SYSBRIDGE", "/run/sysbridge.sock")
open("/run/eternalos-confirm-bypass", "w").close(); os.chmod("/run/eternalos-confirm-bypass", 0o600)   # SR-06: the selftest turns SSH and adb on and nobody holds the chord (sysbridge/confirm.py)
failed = 0


def check(name, ok, extra=""):
    global failed
    print(("PASS  " if ok else "FAIL  ") + name + (f"   [{extra}]" if extra and not ok else ""), flush=True)
    failed |= not ok


def sb(**req):
    s = socket.socket(socket.AF_UNIX); s.settimeout(10); s.connect(SB)
    s.sendall((json.dumps(dict(id=1, **req)) + "\n").encode()); r = json.loads(s.makefile().readline()); s.close(); return r


def store(): return sb(cmd="settings.all")["result"]["values"]
def wait(fn, t, step=1.0):
    end = time.time() + t
    while time.time() < end:
        v = fn()
        if v: return v
        time.sleep(step)
    return None


# the keys the applets' pages carry, straight from the generated table's source of truth (sysbridge asks the same schema)
sys.path.insert(0, "/opt/eternalos/sysbridge") if os.path.isdir("/opt/eternalos/sysbridge") else None
KEYS = ["screen.top.mode", "screen.bottom.mode", "gfx.resolution", "gfx.filter", "ui.appearance", "audio.interp", "audio.mic.input",
        "overlay.hotkey", "ff.key", "ff.speed", "dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb"]
M = modelib.load_modes(); M["melonds"]["binary"] = "/opt/melonds/melonDS"
real = runtime.Real(M, "/storage")
os.makedirs(RUN, exist_ok=True); subprocess.run(["chown", "kiosk:kiosk", RUN])

check("sysbridge answers hello with the new keys", all(k in sb(cmd="hello")["result"]["settings"] for k in KEYS))
check("sysbridge knows applet.open (answers bad_value, not unknown_cmd, on a 3DS system)", sb(cmd="applet.open").get("error") in ("bad_value", None))
for look in ("ds", "dsi"):
    print(f"== {look} applet (selftest build), melonDS, FreeBIOS")
    before = store()
    for kind in ("melonds", "azahar"):
        if runtime.pids(M["melonds"]["process"] if kind == "melonds" else M["modes"]["3ds"]["process"]): real.stop(kind)
    wait(lambda: not runtime.pids("melonDS") and not runtime.pids("azahar"), 20)
    game = f"/storage/games/eternalos-settings-{look}-selftest.nds"
    real.write_config("ds", game)
    toml = f"{real.env['XDG_CONFIG_HOME']}/melonDS/melonDS.toml"
    open(toml, "w").write(open(toml).read().replace("ExternalBIOSEnable = true", "ExternalBIOSEnable = false"))
    real.start("ds", game)
    done = wait(lambda: all(store()[k] != before[k] for k in KEYS), 120)
    after = store()
    for k in KEYS: check(f"{look}: {k} round-trips ({before[k]} -> {after[k]})", after[k] != before[k])
    check(f"{look}: fast-forward key and overlay hotkey differ", after["ff.key"] != after["overlay.hotkey"])
    check(f"{look}: overlay stays on (the self-test turns it back)", after["overlay.enabled"] is True)
    check(f"{look}: ui.appearance followed the applet's choice", after["ui.appearance"] in ("dark", "light"))
    check(f"{look}: melonDS still running (no crash)", bool(runtime.pids("melonDS")))
    real.stop("melonds")
    for k in KEYS + ["overlay.enabled"]:  # leave the store as we found it
        if k in before: sb(cmd="settings.set", key=k, value=before[k])
print("applets-guest:", "FAILURES" if failed else "ALL PASS")
sys.exit(1 if failed else 0)
