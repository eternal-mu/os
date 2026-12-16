"""python3 -m games sync | list | remove ID   (cwd or PYTHONPATH = the directory holding games/, /opt/eternalos on the image)
  python3 -m games folders [--once] [--timeout S]   file the forwarders and 3DS homebrew into HOME's "DS" and "Homebrew" folders (tools/home_layout.py): wait for HOME to
                    list them, then restart HOME once; --once files what HOME lists now and stops
  --storage DIR   the games partition (default /storage/eternalos)     --azahar DIR   Azahar's user dir (default /home/kiosk/.local/share/azahar-emu)"""
import argparse
import json
import os
import sys

from .library import Library


def main(argv=None):
    ap = argparse.ArgumentParser(prog="games")
    ap.add_argument("--storage", default="/storage/eternalos")
    ap.add_argument("--azahar", default="/home/kiosk/.local/share/azahar-emu")
    ap.add_argument("cmd", choices=["sync", "list", "remove", "folders"])
    ap.add_argument("id", nargs="?")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--timeout", type=int, default=600)
    a = ap.parse_args(argv)
    lib = Library(a.storage, a.azahar)
    if a.cmd == "sync":
        r = lib.sync()
        print(json.dumps({k: v for k, v in r.items() if v}, sort_keys=True))
    elif a.cmd == "folders":
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
        import home_layout
        tiles = lib.layout_tiles()
        if a.once:
            print(home_layout.apply_folders(a.azahar, tiles))
        else:
            home_layout.watch_folders(a.azahar, tiles, timeout=a.timeout)
    elif a.cmd == "list":
        for g in lib.games().values():
            print(g["id"], g["system"], (g.get("install") or {}).get("state", "-"), g["title"])
    else:
        if not a.id or not lib.remove(a.id):
            print("not removed", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
