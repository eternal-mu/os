"""Test rig: the device-side Bridge on stdin/stdout, so the JS client can be tested against the real service without USB.
Each transfer is framed as u32 length + bytes in both directions.
  python3 rig.py NAME=DIR[:ro] ...   (info fields: model "rig", os_version "0.0.0", channel "test")
RIG_MANAGE_URLS=<json list> puts those URLs in HELLO (manage_urls).
RIG_PROFILE=<device.json path> adds the saves service from that profile's `saves` block."""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saves.api import from_profile  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.gamecheck import GAME_CHECKS  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402


def read_exact(f, n):
    b = b""
    while len(b) < n:
        c = f.read(n - len(b))
        if not c:
            return None
        b += c
    return b


def main(argv):
    roots = {}
    for a in argv:
        name, _, d = a.partition("=")
        ro = d.endswith(":ro")
        roots[name] = {"path": d[:-3] if ro else d, "readonly": ro}
    chunk = int(os.environ.get("RIG_MAX_CHUNK", 262144))
    saves = None
    if os.environ.get("RIG_PROFILE"):
        with open(os.environ["RIG_PROFILE"]) as f:
            saves = from_profile(json.load(f), lambda: "0.0.0")
    urls = json.loads(os.environ["RIG_MANAGE_URLS"]) if os.environ.get("RIG_MANAGE_URLS") else []   # a device that serves Connect over the network
    bridge = Bridge(FileService(roots, checks=GAME_CHECKS), lambda: {"model": "rig", "os_version": "0.0.0", "channel": "test"}, chunk, saves=saves,
                    manage_fn=lambda: urls)
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    while True:
        h = read_exact(inp, 4)
        if h is None:
            return 0
        msg = read_exact(inp, struct.unpack("<I", h)[0])
        if msg is None:
            return 0
        if msg == b"\xffDISCONNECT":
            bridge.disconnect()
            reply = b"ok"
        else:
            reply = bridge.process(msg)
        out.write(struct.pack("<I", len(reply)) + reply)
        out.flush()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
