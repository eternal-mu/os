#!/usr/bin/env python3
"""A real sysbridge (sysbridge.py's Bridge, fake Wi-Fi, a throw-away store) on a Unix socket, for the DS/DSi applet host test.
   fake_bridge.py SOCKET STATE_DIR [MODE]      prints 'ready' once it listens; runs until killed. Writes every mode.switch / applet.open to STATE_DIR/ran."""
import os, sys
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
sys.path[:0] = [ROOT, os.path.join(ROOT, "sysbridge")]
from backends import FakeWifi  # noqa: E402
from crashes import Crashes  # noqa: E402
from report import Reports  # noqa: E402
from saves.api import SavesApi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402


def main():
    sock, d = sys.argv[1], sys.argv[2]
    mode = sys.argv[3] if len(sys.argv) > 3 else "ds"
    os.makedirs(d + "/applets", exist_ok=True); os.makedirs(d + "/reports", exist_ok=True)
    open(d + "/mode", "w").write(mode + "\n")
    ran = open(d + "/ran", "a")
    def runner(m, game=None):
        ran.write("%s %s\n" % (m, game or "")); ran.flush()
    store = Store(d + "/store.json")
    profile = {"name": "host-test", "reserved_keys": ["select+r", "select+l", "start+select", "l+r+down"]}
    release = {"version": "0.5.0", "build": 1}
    for sub in ("saves", "backups", "transfer"):
        os.makedirs(d + "/" + sub, exist_ok=True)
    reports = Reports(store, profile, release, d + "/reports")
    os.makedirs(d + "/spool", exist_ok=True)
    b = Bridge(FakeWifi({}), store=store, reports=reports, crash=Crashes(reports, store, spool=d + "/spool", core_dirs=(d + "/cores",)),
               saves=SavesApi({"saves": d + "/saves"}, d + "/backups", d + "/transfer", version_fn=lambda: "0.5.0"), mode_file=d + "/mode", mode_runner=runner, applet_dir=d + "/applets",
               files_probe=lambda: "built-in", report={"dir": d + "/reports", "units": [], "files": []},
               profile=profile, release=release)
    srv = make_server(sock, b)
    print("ready", flush=True)
    srv.serve_forever()


main()
