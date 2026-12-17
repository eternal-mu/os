#!/usr/bin/env python3
"""Check indexed homebrew on a running two-screen VM. See docs/classic-consoles.md."""
import csv
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from games import consoles
from tools.qmp import Q


def guest(cmd):
    out = subprocess.check_output([sys.executable, ROOT / "tools/gx.py", "-t", "90", cmd], text=True)
    return out.strip().splitlines()[-1] if out.strip() else ""


def python(code):
    return guest("python3 -c " + shlex.quote("import json,socket; " + code))


def run(qmp, shots, row, core):
    system, filename = row["system"], row["file"]
    path = "classic/" + filename
    # Use the same game id and request as the installed forwarder. Never select a user's other game.
    gid = python(
        'root="/storage/eternalos/state/"; games=json.load(open(root+"games.json"))["games"]; '
        'tiles=json.load(open(root+"forwarders.json"))["forwarders"]; '
        f'print(next(g for g,e in games.items() if e["path"]=={path!r} and e["system"]=={system!r} '
        f'and tiles[g]["mode"]=="retro" and tiles[g]["folder"]=={consoles.folder(system)!r}))')
    rom = "/storage/eternalos/games/" + path
    if guest("sha256sum " + shlex.quote(rom)).split()[0] != row["sha256"]:
        raise SystemExit(f"{system}: unexpected test file")
    request = dict(id=1, cmd="mode.switch", mode="retro", game=gid, origin="3ds")
    reply = json.loads(python(
        's=socket.socket(socket.AF_UNIX); s.connect("/run/sysbridge.sock"); '
        f's.sendall((json.dumps({request!r})+chr(10)).encode()); print(s.makefile().readline().strip())'))
    if not reply.get("ok"):
        raise SystemExit(f"{system}: {reply.get('error')}")
    if not guest("for i in $(seq 1 60); do pgrep -u kiosk -x retroarch && break; sleep 1; done"):
        raise SystemExit(f"{system}: RetroArch did not start")
    time.sleep(7)
    cmd = guest("pgrep -u kiosk -a -x retroarch")
    if core not in cmd or rom not in cmd:
        raise SystemExit(f"{system}: wrong game or core")
    frames = []
    for i, key in enumerate((None, "right", "ret", "z", "down")):
        if key:
            qmp.key([key], 220)
            time.sleep(1.5)
        file = shots / f"{system}-{i}.png"
        result = qmp.cmd("screendump", format="png", filename=str(file))
        if "error" in result:
            raise SystemExit(result["error"])
        frames.append(Image.open(file).convert("RGB"))
    qmp.key(["b"], 250)
    guest("exit_code=1; for i in $(seq 1 60); do if ! pgrep -u kiosk -x retroarch >/dev/null && "
          "pgrep -u kiosk -x azahar; then exit_code=0; break; fi; sleep 1; done; test \"$exit_code\" = 0")
    changed = any(ImageChops.difference(frames[0], frame).getbbox() for frame in frames[1:])
    print(system, "HOME returned,", "frames differ (inspect shots)" if changed else "STATIC", flush=True)
    return changed


if __name__ == "__main__":
    shots = Path(os.environ["SHOTS"]).resolve()
    if ROOT in (shots, *shots.parents):
        raise SystemExit("Keep private screenshots outside the repository")
    shots.mkdir(parents=True, exist_ok=True)
    with Path(__file__).with_name("classic-cards.tsv").open() as f:
        cards = {row["system"]: row for row in csv.DictReader(f, delimiter="\t")}
    cores = json.loads((ROOT / "modes/modes.json").read_text())["retroarch"]["cores"]
    q = Q(os.path.join(os.environ["R"], "qmp.sock"))
    systems = sys.argv[1:] or [s for s in cards if s in consoles.SHOWN]
    results = [run(q, shots, cards[s], cores[s]) for s in systems]
    sys.exit(0 if results and all(results) else 1)
