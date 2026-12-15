"""python3 -m ota <status|check|apply|stage|rollback|good|channel X|auto on|off>  --config /etc/eternalos/ota.json
`good` is what the boot-health timer runs after HOME has been up for 60 s."""
import argparse
import json
import sys

from .api import from_file
from .errors import OtaError


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ota")
    ap.add_argument("--config", default="/etc/eternalos/ota.json")
    ap.add_argument("--device", default=None, help="device profile name (default: read from /etc/eternalos/device.json)")
    ap.add_argument("cmd", choices=["status", "check", "apply", "stage", "rollback", "good", "channel", "auto"])
    ap.add_argument("arg", nargs="?")
    a = ap.parse_args(argv)
    dev = a.device or json.load(open("/etc/eternalos/device.json"))["name"]
    try:
        api = from_file(a.config, dev)
        e = api.e
        out = {"status": e.status, "check": e.check, "apply": e.apply, "stage": e.stage, "rollback": e.rollback, "good": e.mark_good,
               "channel": lambda: api.handle("ota.channel", {"channel": a.arg} if a.arg else {}),
               "auto": lambda: api.handle("ota.auto", {"enabled": a.arg == "on"} if a.arg else {})}[a.cmd]()
    except OtaError as ex:
        print(json.dumps({"ok": False, "error": ex.code, "detail": ex.detail}))
        return 1
    print(json.dumps({"ok": True, "result": out}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
