"""python3 -m games sync | list | remove ID   (cwd or PYTHONPATH = the directory holding games/, /opt/eternalos on the image)
  --storage DIR   the games partition (default /storage/eternalos)     --azahar DIR   Azahar's user dir (default /home/kiosk/.local/share/azahar-emu)"""
import argparse
import json
import sys

from .library import Library


def main(argv=None):
    ap = argparse.ArgumentParser(prog="games")
    ap.add_argument("--storage", default="/storage/eternalos")
    ap.add_argument("--azahar", default="/home/kiosk/.local/share/azahar-emu")
    ap.add_argument("cmd", choices=["sync", "list", "remove"])
    ap.add_argument("id", nargs="?")
    a = ap.parse_args(argv)
    lib = Library(a.storage, a.azahar)
    if a.cmd == "sync":
        r = lib.sync()
        print(json.dumps({k: v for k, v in r.items() if v}, sort_keys=True))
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
