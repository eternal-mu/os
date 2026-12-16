#!/usr/bin/env python3
"""In the guest: sample melonDS's FPS counter (its window title "[emulated fps/ actual] melonDS ...") once a second.
usage: melonfps.py SECONDS  -> one line "<n> <emulated fps>" per second, then "mean <x>"  (title read from sway, no screenshots)"""
import glob, json, re, subprocess, sys, time
sock = (glob.glob("/run/user/1000/sway-ipc.*.sock") or [""])[0]
def titles():
    out = subprocess.run(["runuser", "-u", "kiosk", "--", "env", "XDG_RUNTIME_DIR=/run/user/1000", f"SWAYSOCK={sock}", "swaymsg", "-t", "get_tree", "-r"],
                         capture_output=True, text=True).stdout
    def walk(n):
        if n.get("app_id") == "net.kuribo64.melonDS": yield n.get("name") or ""
        for c in n.get("nodes", []) + n.get("floating_nodes", []): yield from walk(c)
    return list(walk(json.loads(out)))
vals = []
for i in range(int(sys.argv[1])):
    f = [int(m[1]) for t in titles() for m in [re.search(r"\[(\d+)/", t)] if m]
    if f: vals.append(max(f)); print(i, max(f), flush=True)
    time.sleep(1)
print("mean", round(sum(vals) / len(vals), 1) if vals else "none")
