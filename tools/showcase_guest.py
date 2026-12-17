"""Runs on a fresh QEMU snapshot only. No production or device homes."""

import json
import subprocess
import sys
from pathlib import Path

import guestcfg

sys.path[:0] = ["/opt/eternalos/sysbridge", "/opt/eternalos/modes/common"]
import sbclient

import firstboot

az = Path("/home/kiosk/.local/share/azahar-emu")


def init():
    if Path("/data/showcase").read_text().strip() != "EternalOS":
        raise RuntimeError("not a showcase disk")
    if sbclient.settings().get("user.nickname") != "EternalOS":
        raise RuntimeError("not a neutral user")
    subprocess.run(["mount", "--bind", "/data/system", "/storage/eternalos/system"], check=True)
    Path(firstboot.DEFAULT_STATE).write_text(json.dumps({"schema": firstboot.STATE_SCHEMA, "done": True}))
    subprocess.run(["systemctl", "restart", "kiosk"], check=True)


def personalize():
    # Azahar has now created its default, full config. Preserve every other block.
    subprocess.run(["systemctl", "stop", "kiosk"], check=True)
    (path,) = (az / "nand/data").glob("*/sysdata/00010017/00000000/config")
    name = "EternalOS".encode("utf-16le").ljust(28, b"\0")
    path.write_bytes(
        guestcfg.cfg_put(path.read_bytes(), guestcfg.USERNAME_BLOCK, name, guestcfg.ACCESS_GLOBAL)
    )
    if guestcfg.cfg_read(path.read_bytes())["nickname"] != "EternalOS":
        raise RuntimeError("profile check failed")
    subprocess.run(["systemctl", "start", "kiosk"], check=True)


if __name__ == "__main__":
    if not Path("/data/showcase").is_file() or "Virtual-1" not in Path("/etc/eternalos/splash.conf").read_text():
        sys.exit("not a showcase VM")
    {"init": init, "personalize": personalize}[sys.argv[1]]()
