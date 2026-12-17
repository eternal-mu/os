"""Security review 2026-12 (docs/security-review.md): what an unauthenticated peer on the Wi-Fi may cost the device.
SR-01 a message before login is small; SR-02 open connections are capped per peer and in total; SR-03 the Connect password is 10 characters."""
import os
import socket
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
import connectwifi as C  # noqa: E402
from test_wifi_server import PW, Rig  # noqa: E402
from usbbridge import wifi, wsframe as W  # noqa: E402
from usbbridge.wificlient import BridgeError, WifiClient  # noqa: E402
from usbbridge.wire import CMD, ERR  # noqa: E402


class PreAuthMessageSize(unittest.TestCase):
    def setUp(self):
        self.r = Rig()

    def tearDown(self):
        self.r.close()

    def test_a_big_message_before_login_closes_with_1009(self):
        c = self.r.client(login=False)
        c.send_frame(W.OP_BINARY, b"x" * 20000)
        self.assertEqual(c.recv_event()[0:2], ("close", 1009))

    def test_the_login_messages_fit(self):
        c = self.r.client(login=False)
        self.assertTrue(c.hello())
        c.login(PW)

    def test_after_login_a_big_message_is_an_ordinary_reply(self):
        c = self.r.client()
        with self.assertRaises(BridgeError) as e:
            c.call(CMD["LIST"], {"root": "games", "path": "a" * 20000})
        self.assertEqual(e.exception.code, ERR["BAD_PATH"])


class ConnectionCaps(unittest.TestCase):
    def peer_sock(self, r, ip):
        a, b = socket.socketpair()
        th = threading.Thread(target=wifi.serve_connection, args=(b, r.ctx, (ip, 4000)), daemon=True)
        th.start()
        a.settimeout(5)
        return a

    def status(self, s):
        try:
            s.sendall(b"GET / HTTP/1.1\r\nHost: dev\r\n\r\n")
        except OSError:   # a refused connection is already answered and closed
            pass
        buf = b""
        while b"\r\n" not in buf:
            d = s.recv(4096)
            if not d:
                break
            buf += d
        return int(buf.split()[1])

    def test_one_peer_cannot_hold_more_than_its_share(self):
        r = Rig(max_per_peer=3, max_total=50)
        try:
            held = [self.peer_sock(r, "192.0.2.9") for _ in range(3)]    # silent: each waits for a request head
            self.assertEqual(self.status(self.peer_sock(r, "192.0.2.9")), 503)
            self.assertEqual(self.status(self.peer_sock(r, "10.0.0.10")), 200)   # another peer is not shut out
            held[0].close()
            for _ in range(100):                                          # the slot is free again once the first thread has left
                if self.status(self.peer_sock(r, "192.0.2.9")) == 200:
                    break
            else:
                self.fail("a closed connection did not free its slot")
        finally:
            r.close()

    def test_the_total_is_capped(self):
        r = Rig(max_per_peer=50, max_total=3)
        try:
            held = [self.peer_sock(r, "10.0.0.%d" % i) for i in range(3)]
            self.assertEqual(self.status(self.peer_sock(r, "10.0.0.77")), 503)
            self.assertTrue(held)
        finally:
            r.close()


class PasswordLength(unittest.TestCase):
    def test_ten_characters_from_the_unambiguous_alphabet(self):
        for _ in range(50):
            p = C.new_password()
            self.assertEqual(len(p), 10)
            self.assertTrue(set(p) <= set(C.ALPHABET))


if __name__ == "__main__":
    unittest.main()


class ContentSecurityPolicy(unittest.TestCase):
    """SR-08: the page the device serves carries a CSP, and the shipped Connect app loads under it (no inline script, handler or style block)."""
    ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")

    def setUp(self):
        self.r = Rig()

    def tearDown(self):
        self.r.close()

    def policy(self):
        st, h, _ = self.r.get("/")
        self.assertEqual(st, 200)
        self.assertIn("content-security-policy", h)
        return {d.split()[0]: d.split()[1:] for d in h["content-security-policy"].split(";") if d.strip()}

    def test_the_page_and_its_files_and_errors_carry_it(self):
        for path in ("/", "/app.js", "/nope.js", "/../x"):
            st, h, _ = self.r.get(path)
            self.assertIn("content-security-policy", h, path)

    def test_scripts_only_from_this_origin_and_nothing_loads_by_default(self):
        p = self.policy()
        self.assertEqual(p["default-src"], ["'none'"])
        self.assertEqual(p["script-src"], ["'self'"])
        self.assertNotIn("'unsafe-inline'", p["script-src"] + p.get("script-src-elem", []))
        self.assertNotIn("'unsafe-eval'", " ".join(sum(p.values(), [])))
        self.assertEqual(p["base-uri"], ["'none'"])
        self.assertEqual(p["form-action"], ["'none'"])
        self.assertEqual(p["frame-ancestors"], ["'none'"])
        self.assertEqual(p["object-src"] if "object-src" in p else ["'none'"], ["'none'"])
        for d, v in p.items():  # no scheme-wide or wildcard source except the websocket back to the device
            if d != "connect-src":
                self.assertFalse({"*", "http:", "https:", "ws:", "wss:"} & set(v), d)

    def test_the_websocket_goes_back_to_the_device_only(self):
        c = self.policy()["connect-src"]
        self.assertIn("'self'", c)
        self.assertNotIn("*", c)

    def test_the_shipped_connect_app_loads_under_it(self):
        import re
        html = open(os.path.join(self.ROOT, "connect", "index.html"), encoding="utf-8").read()
        self.assertEqual(re.findall(r"<script\b(?![^>]*\bsrc=)[^>]*>", html), [], "no inline script")
        self.assertEqual(re.findall(r"<style\b", html), [], "no style block")
        self.assertEqual(re.findall(r"\son[a-z]+\s*=", html), [], "no inline event handler")
        self.assertEqual(re.findall(r"javascript:", html), [])
        for url in re.findall(r"""(?:src|href)=["']([^"']+)["']""", html):
            self.assertFalse(re.match(r"(?:[a-z]+:)?//|[a-z]+:", url), "loads from outside: " + url)
        js = open(os.path.join(self.ROOT, "connect", "app.js"), encoding="utf-8").read()
        self.assertNotRegex(js, r"\beval\(|new Function\(", "no eval: the policy has no 'unsafe-eval'")
        for rel in re.findall(r"""(?:src|href)=["']([^"':]+)["']""", html):
            self.assertTrue(os.path.exists(os.path.join(self.ROOT, "connect", rel)), rel)
