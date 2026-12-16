"""python3 -m music sync | status   (PYTHONPATH = /opt/eternalos on the image)
  --profile /etc/eternalos/device.json   roots.music = the library; the `music` block names the Azahar user dir and the DSi SD folder.
  --force-dsi  sync the DSi folder even if melonDS looks to be running (the mode switch calls this while it is stopped)."""
import argparse
import json
import sys

from usbbridge.usbd import load_json, music_from_profile, melonds_running  # noqa: F401


def main(argv=None):
    ap = argparse.ArgumentParser(prog="music")
    ap.add_argument("--profile", default="/etc/eternalos/device.json")
    ap.add_argument("--force-dsi", action="store_true")
    ap.add_argument("cmd", choices=["sync", "status"])
    a = ap.parse_args(argv)
    m = music_from_profile(load_json(a.profile, {}) or {})
    if m is None:
        print("no music root in the profile", file=sys.stderr)
        return 0
    if a.force_dsi:
        m.dsi_busy = lambda: False
    print(json.dumps(m.sync() if a.cmd == "sync" else m.status(), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
