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


def make_listener(state, port, **kw):
    tmp = tempfile.mkdtemp()
    os.makedirs(tmp + "/web")
    open(tmp + "/web/index.html", "w").write("hi")
    bridge = Bridge(FileService({}), lambda: {}, transport="wifi")
    ctx = wifi.Context(bridge, C.Auth(lambda: C.make_credential("abcd2345")), threading.Lock(), tmp + "/web")
    return wifi.Listener(ctx, lambda: state.enabled, state.addr_fn, port=port, **kw)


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


class UsbListener(unittest.TestCase):
    """The USB-network listener: bound to the usb0 address and to the usb0 device, so only that link can reach it."""
    def setUp(self):
        self.st, self.port = State(), free_port()

    def test_binds_to_the_device_and_reports_it(self):
        bound = []
        ls = make_listener(self.st, self.port, device="lo", bind_device=lambda sock, dev: bound.append(dev))
        try:
            ls.reconcile()
            self.assertEqual(bound, ["lo"])
            self.assertTrue(ls.device_bound)
            self.assertTrue(can_connect("127.0.0.1", self.port))
        finally:
            ls.close()

    def test_a_device_bind_that_fails_is_not_trusted_but_still_serves(self):
        def deny(sock, dev):
            raise PermissionError("no")
        ls = make_listener(self.st, self.port, device="lo", bind_device=deny)
        try:
            ls.reconcile()
            self.assertFalse(ls.device_bound)                           # the caller must then require the password
            self.assertTrue(can_connect("127.0.0.1", self.port))
        finally:
            ls.close()

    def test_real_so_bindtodevice_on_loopback(self):
        ls = make_listener(self.st, self.port, device="lo")
        try:
            ls.reconcile()
            if not ls.device_bound:
                self.skipTest("SO_BINDTODEVICE not permitted here")
            self.assertTrue(can_connect("127.0.0.1", self.port))
        finally:
            ls.close()

    def test_peer_must_be_in_the_link_network(self):
        net = wifi.link_trust(lambda: type("L", (), {"device_bound": True})(), lambda: __import__("ipaddress").ip_network("169.254.0.0/16"))
        self.assertTrue(net("169.254.170.1"))
        self.assertFalse(net("192.168.1.9"))
        self.assertFalse(net(""))
        self.assertFalse(net("not an ip"))
        unbound = wifi.link_trust(lambda: type("L", (), {"device_bound": False})(), lambda: __import__("ipaddress").ip_network("169.254.0.0/16"))
        self.assertFalse(unbound("169.254.170.1"))                      # no device binding, no trust
        nonet = wifi.link_trust(lambda: type("L", (), {"device_bound": True})(), lambda: None)
        self.assertFalse(nonet("169.254.170.1"))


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

    def test_the_usb_listener_alone_keeps_the_server_running_and_trusts_the_link(self):
        """A real process: Wi-Fi setting off, usb on, the 'usb0' stand-in is loopback. No password is made or needed."""
        import subprocess
        probe = socket.socket()
        try:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b"lo")
        except OSError:
            self.skipTest("SO_BINDTODEVICE not permitted here")
        finally:
            probe.close()
        d = tempfile.mkdtemp()
        port = free_port()
        json.dump({"enabled": False, "usb": True, "usb_iface": "lo", "port": port, "name": "eternalos", "own_mdns": False}, open(d + "/connect.json", "w"))
        json.dump({"dev": {"usb": {"iface": "lo"}}, "wifi": {"interface": "lo"}}, open(d + "/device.json", "w"))
        os.makedirs(d + "/web")
        open(d + "/web/index.html", "w").write("usb page")
        p = subprocess.Popen([sys.executable, wifi.__file__, "--profile", d + "/device.json", "--state-dir", d, "--webroot", d + "/web", "--ota", d + "/none.json"],
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        try:
            for _ in range(600):
                if can_connect("127.0.0.1", port):
                    break
                import time
                time.sleep(0.1)
            self.assertTrue(can_connect("127.0.0.1", port), "server did not come up")
            c = WifiClient.connect("127.0.0.1", port)
            self.assertEqual(c.hello()["manage_urls"], ["http://eternalos.local:%d/" % port, "http://127.0.0.1:%d/" % port])
            self.assertEqual(c.call(0x20, {})["authenticated"], True)
            self.assertEqual(c.call(0x10, {})["transport"], "usbnet")
        finally:
            p.terminate()
            p.wait(5)
            for f in os.listdir(d):
                if os.path.isfile(os.path.join(d, f)):
                    os.unlink(os.path.join(d, f))

    def test_the_wifi_interface_comes_from_the_profile_and_never_the_usb_one(self):
        self.assertEqual(C.wifi_iface({}), "wlan0")
        self.assertEqual(C.wifi_iface({"wifi": {"interface": "wlp2s0"}}), "wlp2s0")
        self.assertEqual(C.wifi_iface({"dev": {"wifi": {"iface": "wlan1"}, "usb": {"iface": "usb0"}}}), "wlan1")


if __name__ == "__main__":
    unittest.main()
