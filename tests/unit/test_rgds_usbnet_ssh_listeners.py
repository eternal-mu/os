"""eternalos-usbnet.sh must run a key-only dropbear on EVERY link-local address of the USB interface.

2026-12-16 boot tries 2-3: the  pings ff02::1 and connects to the address that answers (the kernel's EUI-64
fe80::80ba:1cff:fe92:78b1), our listeners were on 169.254.170.2 and fe80::2 only, so the lease never reached dropbear.
The supervisor's per-address block runs here against a fake `ip` and `dropbear`.
"""
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "devices/rgds/boot/eternalos-usbnet.sh"
IP_OUT = """\
5: usb0    inet6 fe80::80ba:1cff:fe92:78b1/64 scope link \\       valid_lft forever preferred_lft forever
5: usb0    inet6 fe80::2/64 scope link \\       valid_lft forever preferred_lft forever
5: usb0    inet6 2001:db8::5/64 scope global \\       valid_lft forever preferred_lft forever
"""


def block(text):
    m = re.search(r"^  for a6 in .*?^  done\n", text, re.S | re.M)
    assert m, "per-address listener loop not found in eternalos-usbnet.sh"
    return m.group(0)


def run(script_text, ip_out=IP_OUT):
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        (d / "bin").mkdir()
        (d / "run").mkdir()
        (d / "bin/ip").write_text(f"#!/bin/sh\ncat <<'X'\n{ip_out}X\n")
        (d / "bin/dropbear").write_text(f"#!/bin/sh\necho \"$@\" >> {d}/calls\n")
        for f in ("ip", "dropbear"):
            (d / "bin" / f).chmod(0o755 | stat.S_IXUSR)
        body = block(script_text).replace("/run/eternalos/", f"{d}/run/").replace("/dev/kmsg", "/dev/null")
        subprocess.run(["sh", "-c", f'UIF=usb0\n{body}'], check=True, env={**os.environ, "PATH": f"{d}/bin:{os.environ['PATH']}"})
        calls = d / "calls"
        return calls.read_text().splitlines() if calls.exists() else []


class UsbnetListeners(unittest.TestCase):
    def test_dropbear_on_every_link_local_address(self):
        calls = run(SCRIPT.read_text())
        listen = sorted(re.search(r"-p (\S+)", c).group(1) for c in calls)
        self.assertEqual(listen, ["[fe80::2%usb0]:22", "[fe80::80ba:1cff:fe92:78b1%usb0]:22"])

    def test_no_global_address_listener(self):
        self.assertFalse([c for c in run(SCRIPT.read_text()) if "2001" in c])


if __name__ == "__main__":
    unittest.main()
