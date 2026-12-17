#!/usr/bin/env python3
"""First boot, from the system image: put our own 3DS applets where HOME lists them.
  install_applets.py [<applets dir> [<azahar-emu user dir>]]
    defaults: /usr/share/eternalos/applets/3ds  and  ~/.local/share/azahar-emu  (run as the session user, so the files are the user's)
The image carries each CIA beside its build manifest (settings-app/3ds/build.sh, ota/applets.py). A CIA is installed only when its sha256 is the
manifest's, its ticket's title id is the manifest's, and that id is inside our unique-id range (settings-app/titles.conf). The data partition keeps the
installed copy across an OTA slot swap; <user dir>/eternalos-applets.json remembers which sha256 is installed, so the next boot only installs again when
the new system image ships a different build (the install then also empties that title's slot in HOME's icon cache, home_layout.refresh_icons). Prints one `<title id> <result>` line per title. Exit 0 even when a title is refused: HOME must still start."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, ".."))   # ota/ sits beside tools/ in the repo and in /opt/eternalos
from ota import applets  # noqa: E402
import home_layout  # noqa: E402
import install_app  # noqa: E402

STAMP = "eternalos-applets.json"


def install_all(src, user):
    m = applets.load_manifest(os.path.join(src, "manifest.json"))
    res = {}
    stamp_path = os.path.join(user, STAMP)
    try:
        stamp = json.load(open(stamp_path))
    except (OSError, ValueError):
        stamp = {}
    if not isinstance(stamp, dict):
        stamp = {}
    for t in applets.titles(m):
        tid = str(t.get("title_id", "")).upper()
        cia = os.path.join(src, os.path.basename(str(t.get("file", ""))))
        if not applets.in_range(tid):
            res[tid] = "refused: outside our unique-id range"
        elif not os.path.isfile(cia):
            res[tid] = "refused: CIA missing"
        elif applets.sha256_file(cia) != t.get("sha256"):
            res[tid] = "refused: sha256 differs from the manifest"
        elif applets.cia_title_id(open(cia, "rb").read()) != tid:
            res[tid] = "refused: ticket title id differs from the manifest"
        else:
            z = "0" * 32
            there = os.path.isdir(os.path.join(user, "sdmc", "Nintendo 3DS", z, z, "title", tid[:8].lower(), tid[8:].lower(), "content"))
            if stamp.get(tid) == t["sha256"] and there:
                res[tid] = "current"
            else:
                install_app.install(user, cia, "sd")
                # HOME keeps the icon it cached for the title: empty our slot so the new build's tile shows (HOME is not running yet: Before=kiosk)
                try:
                    home_layout.refresh_icons(user, [tid])
                except Exception as e:  # noqa: BLE001  HOME must still start
                    print(tid, "icon cache not refreshed:", e)
                stamp[tid] = t["sha256"]
                try:
                    os.makedirs(user, exist_ok=True)
                    home_layout.write_json(stamp_path, stamp)
                except OSError as e:  # the stamp only says "skip next time": a full card must not fail a finished install
                    print(tid, "stamp not written:", e)
                res[tid] = "installed"
        print(tid, res[tid])
    return res


if __name__ == "__main__":
    a = sys.argv[1:]
    install_all(a[0] if a else "/usr/share/eternalos/applets/3ds", a[1] if len(a) > 1 else os.path.expanduser("~/.local/share/azahar-emu"))
