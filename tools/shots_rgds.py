"""Optional RG DS backend. Never switch the live user's session into showcase."""

import io
import json
import struct
import subprocess

from PIL import Image
from shots_vm import Skip

# Read-only audit. Keep this independent of the hardware capture/cleanup path.
NICKNAME = r"""
import json
from pathlib import Path
p = Path("/run/showcase-source/settings.json")
if not p.exists():
    p = Path("/var/lib/eternalos/settings.json")
doc = json.loads(p.read_text())
print(json.dumps(doc.get("values",doc)["user.nickname"]))
"""

# Executed by the already locked SSH client, against the image's own sysbridge.
REMOTE = r"""
import sys, os, json, subprocess, shutil
from pathlib import Path
sys.path[:0] = ["/opt/eternalos/sysbridge", "/opt/eternalos/modes/common"]
import hw, sbclient

def quiet():
    for p in Path("/sys/class/backlight").glob("*/brightness"):
        p.write_text("0")
    if sbclient.settings().get("audio.volume") != 0:
        r = sbclient.call("settings.set", key="audio.volume", value=0)
        if not r or not r.get("ok"):
            sys.exit(3)

def run():
    if not Path("/run/eternalos/boot/eternalos/bench-mute").exists():
        sys.exit(3)
    # All four binds must refer to the clean image-time profile, including
    # Azahar's data. A marker alone cannot authorize a capture.
    root = Path("/run/showcase")
    if not (root/"approved").is_file() or not (root/"approved").read_text().strip() == "EternalOS":
        sys.exit(3)
    for path in ("data","storage","home/kiosk","var/lib/eternalos"):
        if not os.path.samefile(root/path, "/"+path):
            sys.exit(3)
    if not os.path.samefile(root/"data/azahar", "/home/kiosk/.local/share/azahar-emu"):
        sys.exit(3)
    if sbclient.settings().get("user.nickname") != "EternalOS":
        sys.exit(3)
    quiet()
    if action == "probe":
        print(json.dumps([json.loads(Path("/etc/eternalos/ota-release.json").read_text())["version"],
                          bool(shutil.which("wf-recorder"))]))
    elif action == "mode":
        subprocess.run(hw.as_kiosk(["eternalos-mode",*args]),check=True,stdout=subprocess.DEVNULL)
    elif action == "panel":
        subprocess.run(hw.as_kiosk(["grim","-o",args[0],"-t","png","-"]),check=True)
    elif action == "frames":
        import struct, time
        # One SSH connection for the whole switch. Prefix each PNG with
        # elapsed monotonic time and size so the encoder can preserve pacing.
        grab = hw.as_kiosk(["grim","-o","DSI-2","-t","png","-"])
        switch = subprocess.Popen(hw.as_kiosk(["eternalos-mode",args[1]]), stdout=subprocess.DEVNULL)
        start = time.monotonic()
        try:
            while True:
                png = subprocess.check_output(grab,timeout=10)
                elapsed = time.monotonic() - start
                sys.stdout.buffer.write(struct.pack("!dI",elapsed,len(png)) + png)
                if elapsed >= float(args[0]):
                    break
        finally:
            if switch.wait(timeout=120):
                sys.exit(4)
    elif action == "clip":
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            shutil.chown(d, "kiosk")
            dest = d + "/clip.mp4"
            rec = subprocess.Popen(hw.as_kiosk(["timeout","-s","INT",args[0],"wf-recorder",
                                    "-o","DSI-2","-r",args[1],"-f",dest]),stdout=subprocess.DEVNULL)
            try:
                subprocess.run(hw.as_kiosk(["eternalos-mode",args[2]]), check=True, stdout=subprocess.DEVNULL)
            finally:
                rec.wait(timeout=15)
            sys.stdout.buffer.write(Path(dest).read_bytes())
try:
    run()
finally:
    if Path("/run/eternalos/boot/eternalos/bench-mute").exists():
        quiet()
"""


def remote(action, *args):
    # Only constant code and catalog tokens are sent. Never echo device output on error.
    code = NICKNAME if action == "deny" else f"action, args = {action!r}, {args!r}\n" + REMOTE
    p = subprocess.run(
        ["ssh", "-oBatchMode=yes", "-oConnectTimeout=6", "rgds-rocknix", "python3 -B -"],
        input=code.encode(),
        capture_output=True,
        timeout=150,
        check=False,
    )
    if p.returncode:
        raise Skip(
            "no verified, isolated bench image" if p.returncode == 3 else "device or kiosk unavailable"
        )
    return p.stdout


def denylist():
    nickname = json.loads(remote("deny"))
    if not nickname or nickname.casefold() == "eternalos":
        raise Skip("personal nickname unavailable for publication check")
    return [nickname]


class RGDS:
    def __init__(self):
        self.version, self.recorder = json.loads(remote("probe"))

    def panel(self, output):
        return Image.open(io.BytesIO(remote("panel", output))).convert("RGB")

    def capture(self, shot):
        if shot["surface"] not in ("home", "transition"):
            raise Skip("use VM for this surface")
        # eternalos-mode waits for its first-frame probe and fails on fallback.
        remote("mode", *shot["steps"][0].split()[1:])
        return self.panel("DSI-2"), self.panel("DSI-1")

    def clip(self, shot, path, encode):
        remote("mode", *shot["steps"][0].split()[1:])
        target = shot["steps"][-1].split()[1]
        if self.recorder:
            print("recording with wf-recorder")
            path.write_bytes(remote("clip", str(shot["seconds"]), str(shot["fps"]), target))
            return
        print("recording with grim and ffmpeg")
        data = remote("frames", str(shot["seconds"]), target)
        encode(path, shot, timed_frames(data, shot["fps"], shot["seconds"]))


def timed_frames(data, fps, seconds):
    stream = io.BytesIO(data)
    index = 0
    while stream.tell() < len(data):
        timestamp, size = struct.unpack("!dI", stream.read(12))
        frame = Image.open(io.BytesIO(stream.read(size))).convert("RGB")
        while index < round(min(timestamp, seconds) * fps):
            yield frame
            index += 1
    if index != round(seconds * fps):
        raise ValueError("short grim recording")
