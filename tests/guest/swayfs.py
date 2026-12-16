#!/usr/bin/env python3
"""Print how many melonDS windows sway reports as fullscreen (runs inside the guest as root; asks sway as the session user)."""
import glob, json, subprocess
sock = (glob.glob("/run/user/1000/sway-ipc.*.sock") or [""])[0]
out = subprocess.run(["runuser", "-u", "kiosk", "--", "env", "XDG_RUNTIME_DIR=/run/user/1000", f"SWAYSOCK={sock}", "swaymsg", "-t", "get_tree", "-r"],
                     capture_output=True, text=True).stdout
def walk(n):
    if n.get("app_id") == "net.kuribo64.melonDS": yield n
    for c in n.get("nodes", []) + n.get("floating_nodes", []): yield from walk(c)
print(sum(1 for n in walk(json.loads(out)) if n.get("fullscreen_mode") == 1))
