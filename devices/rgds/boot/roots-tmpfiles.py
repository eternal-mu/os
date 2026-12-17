#!/usr/bin/env python3
"""Print systemd-tmpfiles `d` lines for the Connect roots (and the theme library) that live on the data partition, from the RG DS profile.
E2E 2026-12-16: the card never created /storage/eternalos/{games,music,transfer,system,art,themes}, so every Connect write failed with
"root directory missing". Paths under /home/kiosk/.local/share/azahar-emu (saves, states) are not here: that dir is a bind made by
eternalos-state.sh, which creates them after the bind. usage: roots-tmpfiles.py device.json"""
import json, sys

OWNER = {"/storage/eternalos/screenshots": "kiosk",   # grim runs as the kiosk user
         "/storage/eternalos": "kiosk",               # `eternalos-mode` runs as kiosk (sysbridge.run_mode_switch) and makes state/, run/, log/, saves/ under it
         "/storage/eternalos/state": "kiosk"}
p = json.load(open(sys.argv[1]))
paths = [r["path"] for r in p["usb_bridge"]["roots"].values()] + [p.get("themes", {}).get("library_dir"), "/storage/eternalos/state", "/storage/eternalos"]
for path in sorted({x for x in paths if x and x.startswith("/storage/eternalos")}):
    o = OWNER.get(path, "root")
    print("d %s 0755 %s %s -" % (path, o, o))
