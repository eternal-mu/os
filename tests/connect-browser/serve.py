"""The device's own web server (usbbridge/wifi.py) serving the shipped connect/ app with a test device behind it; the password is abcd2345 (a test value).
Used by check.mjs:  PORT=43811 python3 tests/connect-browser/serve.py &"""
import os
import sys
import tempfile
import threading

R = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, R)
sys.path.insert(0, os.path.join(R, "sysbridge"))
import connectwifi as C  # noqa: E402
from usbbridge import wifi  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402

t = tempfile.mkdtemp()
for d in ("games", "saves"):
    os.makedirs(t + "/" + d)
roots = {"games": {"path": t + "/games"}, "saves": {"path": t + "/saves"}}
b = Bridge(FileService(roots), lambda: {"model": "test", "os_version": "1.2.3", "channel": "stable"}, 65536, transport="wifi")
cred = C.make_credential("abcd2345")
ctx = wifi.Context(b, C.Auth(lambda: cred), threading.Lock(), os.path.join(R, "connect"))
s = wifi._Server(("127.0.0.1", int(os.environ.get("PORT", "43811"))), ctx)
print("up", flush=True)
s.serve_forever()
