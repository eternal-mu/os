"""Run the VM worker on a Mac over SSH. Copy back only catalogued media."""

import json
import re
import subprocess
from pathlib import Path

import shots_privacy as privacy

ROOT = Path(__file__).resolve().parents[1]


def collect(host, remote, dest, specs):
    def copy(name):
        subprocess.run(["scp", "-q", f"{host}:{remote}/shots/out/{name}", dest / name], check=True)

    copy("manifest.json")
    rows = json.loads((dest / "manifest.json").read_text())
    privacy.validate(rows, specs)
    for row in rows:
        if row["backend"] != "vm" or not row["file"].endswith(".png"):
            raise ValueError("unexpected VM output")
        copy(row["file"])
        if privacy.digest(dest / row["file"]) != row["sha256"]:
            raise ValueError("VM transfer failed checksum")
    return rows


def run(host, tmp, items):
    if not re.fullmatch(r"[\w][\w@.-]*", host):
        raise ValueError("invalid SSH host")

    def ssh(command, **kw):
        return subprocess.run(["ssh", "-oBatchMode=yes", host, command], check=True, **kw)

    remote = ssh('mktemp -d "$HOME/eternalos/work/s.XXXXXXXX"', capture_output=True, text=True).stdout.strip()
    if not re.fullmatch(r"/Users/[\w.-]+/eternalos/work/s\.[A-Za-z0-9]+", remote):
        raise ValueError("unexpected work directory")
    try:
        files = subprocess.check_output(
            [
                "git",
                "ls-files",
                "-z",
                "--",
                "tools/shots*.py",
                "tools/showcase*",
                "tools/guestshot.py",
                "tools/gx.py",
                "tools/qmp.py",
                "tools/run-arm64.sh",
                "tools/boottime.py",
                "tools/install_cias.py",
                "tools/decrypt_cia.py",
                "modes/common/guestcfg.py",
                "image/assemble-disk.sh",
                "shots/shots.toml",
                "devices/rgds/ota-release.json",
                "gamescart",
                "settings-app/3ds",
                "settings-app/shared",
                "settings-app/nds",
                "melonds/eternalos/mailbox_guest.h",
            ],
            cwd=ROOT,
        )
        payload = subprocess.check_output(["tar", "cf", "-", "--null", "-T", "-"], input=files, cwd=ROOT)
        ssh(f"cd {remote} && tar xf -", input=payload)
        ids = ",".join(s["id"] for s in items)
        ssh(f"cd {remote} && PATH=/opt/homebrew/bin:$PATH python3 -u tools/shots.py run --only {ids}")
        return collect(host, remote, tmp, items)
    finally:
        ssh(f'd={remote}; find "${{d:?}}" -mindepth 1 -delete && rmdir "$d"')
