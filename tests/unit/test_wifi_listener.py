"""Wi-Fi transport: where the server listens (usbbridge/wifi.py Listener, main)."""
import json
import os
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
import connectwifi as C  # noqa: E402
from usbbridge import wifi  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402
from usbbridge.wificlient import WifiClient  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def can_connect(host, port):
    try:
        socket.create_connection((host, port), timeout=1).close()
        return True
    except OSError:
        return False


class State:
    def __init__(self):
        self.enabled, self.addr = True, "127.0.0.1"
        self.asked = []

    def addr_fn(self):
        self.asked.append("addr")
        return self.addr


def make_listener(state, port):
    tmp = tempfile.mkdtemp()
    os.makedirs(tmp + "/web")
    open(tmp + "/web/index.html", "w").write("hi")
    bridge = Bridge(FileService({}), lambda: {}, transport="wifi")
    ctx = wifi.Context(bridge, C.Auth(lambda: C.make_credential("abcd2345")), threading.Lock(), tmp + "/web")
    return wifi.Listener(ctx, lambda: state.enabled, state.addr_fn, port=port)


class Binding(unittest.TestCase):
    def setUp(self):
        self.st, self.port = State(), free_port()
        self.ls = make_listener(self.st, self.port)

    def tearDown(self):
        self.ls.close()

    def test_setting_off_means_nothing_is_bound_and_the_address_is_not_even_asked(self):
        self.st.enabled = False
        self.ls.reconcile()
        self.assertFalse(can_connect("127.0.0.1", self.port))
        self.assertEqual(self.st.asked, [])

    def test_no_wifi_address_means_nothing_is_bound(self):
        self.st.addr = None
        self.ls.reconcile()
        self.assertFalse(can_connect("127.0.0.1", self.port))

    def test_binds_the_wifi_address_and_only_that(self):
        self.st.addr = "127.0.0.2"                     # the whole of 127/8 is loopback: a stand-in for "the Wi-Fi address" vs everything else
        self.ls.reconcile()
        self.assertTrue(can_connect("127.0.0.2", self.port))
        self.assertFalse(can_connect("127.0.0.1", self.port))
        self.assertEqual(self.ls.server.server_address[0], "127.0.0.2")   # never 0.0.0.0

    def test_follows_address_changes_and_closes_the_old_listener(self):
        self.ls.reconcile()
        self.assertTrue(can_connect("127.0.0.1", self.port))
        self.st.addr = "127.0.0.2"
        self.ls.reconcile()
        self.assertFalse(can_connect("127.0.0.1", self.port))
        self.assertTrue(can_connect("127.0.0.2", self.port))
        self.st.addr = None                            # Wi-Fi dropped
        self.ls.reconcile()
        self.assertFalse(can_connect("127.0.0.2", self.port))

    def test_turning_the_setting_off_closes_open_sessions(self):
        self.ls.reconcile()
        c = WifiClient(socket.create_connection(("127.0.0.1", self.port), timeout=3))
        c.handshake()
        self.assertTrue(c.hello())
        self.st.enabled = False
        self.ls.reconcile()
        with self.assertRaises((EOFError, OSError)):
            for _ in range(5):
                c.hello()
        self.assertFalse(can_connect("127.0.0.1", self.port))

    def test_serves_over_real_tcp(self):
        self.ls.reconcile()
        s = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        self.assertIn(b"200", s.recv(200))
        s.close()


class Main(unittest.TestCase):
    def test_refuses_to_start_with_the_setting_off(self):
        d = tempfile.mkdtemp()
        json.dump({"enabled": False}, open(d + "/connect.json", "w"))
        open(d + "/device.json", "w").write("{}")
        port = free_port()
        self.assertEqual(wifi.main(["--profile", d + "/device.json", "--state-dir", d, "--port", str(port), "--webroot", d]), 3)
        self.assertFalse(can_connect("127.0.0.1", port))

    def test_refuses_without_any_state_file(self):
        d = tempfile.mkdtemp()
        open(d + "/device.json", "w").write("{}")
        self.assertEqual(wifi.main(["--profile", d + "/device.json", "--state-dir", d, "--port", str(free_port()), "--webroot", d]), 3)

    def test_the_wifi_interface_comes_from_the_profile_and_never_the_usb_one(self):
        self.assertEqual(C.wifi_iface({}), "wlan0")
        self.assertEqual(C.wifi_iface({"wifi": {"interface": "wlp2s0"}}), "wlp2s0")
        self.assertEqual(C.wifi_iface({"dev": {"wifi": {"iface": "wlan1"}, "usb": {"iface": "usb0"}}}), "wlan1")


if __name__ == "__main__":
    unittest.main()
