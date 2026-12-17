"""Wi-Fi transport end to end over socketpairs and real loopback sockets: HTTP static files, the WebSocket upgrade, auth, and verbs through
the real service.py dispatch (usbbridge/wifi.py, wificlient.py)."""
import json
import os
import socket
import struct
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "sysbridge"))
import connectwifi as C  # noqa: E402
from usbbridge import wifi, wsframe as W  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402
from usbbridge.wificlient import BridgeError, WifiClient  # noqa: E402
from usbbridge.wire import CAP_WIFI, CMD, ERR, crc32  # noqa: E402

PW = "abcd2345"
INFO = lambda: {"model": "test", "os_version": "1.2.3", "channel": "stable"}


class Clock:
    t = 1000.0

    def __call__(self):
        return self.t


class Rig:
    """A device: real Bridge + FileService on temp roots, a credential for PW, a temp web root."""
    def __init__(self, max_chunk=65536, transport="wifi", manage=None, **ctxkw):
        self.tmp = tempfile.TemporaryDirectory()
        t = self.tmp.name
        for d in ("games", "saves", "web", "web/sub"):
            os.makedirs(os.path.join(t, d))
        os.makedirs(os.path.join(t, "ro"))
        open(os.path.join(t, "web", "index.html"), "w").write("<title>placeholder</title>")
        open(os.path.join(t, "web", "app.js"), "w").write("var a=1;")
        open(os.path.join(t, "secret.txt"), "w").write("outside the web root")
        os.symlink(os.path.join(t, "secret.txt"), os.path.join(t, "web", "link.txt"))
        roots = {"games": {"path": t + "/games"}, "saves": {"path": t + "/saves"}, "ro": {"path": t + "/ro", "readonly": True}}
        self.bridge = Bridge(FileService(roots), INFO, max_chunk, transport=transport, manage_fn=manage)
        self.cred = C.make_credential(PW)
        self.clock = Clock()
        self.auth = C.Auth(lambda: self.cred, clock=self.clock)
        self.ctx = wifi.Context(self.bridge, self.auth, threading.Lock(), t + "/web", **ctxkw)
        self.threads = []

    def sock(self):
        a, b = socket.socketpair()
        th = threading.Thread(target=wifi.serve_connection, args=(b, self.ctx), daemon=True)
        th.start()
        self.threads.append(th)
        a.settimeout(30)   # PUT_END fsyncs and re-reads: a busy disk can take seconds
        return a

    def client(self, login=True, **kw):
        c = WifiClient(self.sock())
        c.handshake(**kw)
        if login:
            c.login(PW)
        return c

    def http(self, raw):
        s = self.sock()
        s.sendall(raw)
        buf = b""
        while True:
            d = s.recv(65536)
            if not d:
                break
            buf += d
        s.close()
        head, _, body = buf.partition(b"\r\n\r\n")
        lines = head.decode("latin-1").split("\r\n")
        return int(lines[0].split()[1]), {k.lower(): v for k, v in (l.split(": ", 1) for l in lines[1:])}, body

    def get(self, path, method="GET", extra=""):
        return self.http(("%s %s HTTP/1.1\r\nHost: dev\r\n%s\r\n" % (method, path, extra)).encode())

    def close(self):
        self.tmp.cleanup()


class Static(unittest.TestCase):
    def setUp(self):
        self.r = Rig()

    def tearDown(self):
        self.r.close()

    def test_index_and_files_are_served(self):
        st, h, body = self.r.get("/")
        self.assertEqual((st, body), (200, b"<title>placeholder</title>"))
        self.assertTrue(h["content-type"].startswith("text/html"))
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertEqual(h["cache-control"], "no-cache")
        st, h, body = self.r.get("/app.js")
        self.assertEqual((st, body), (200, b"var a=1;"))
        self.assertIn("javascript", h["content-type"])

    def test_head_has_no_body(self):
        st, h, body = self.r.get("/", method="HEAD")
        self.assertEqual((st, body, h["content-length"]), (200, b"", "26"))

    def test_nothing_outside_the_web_root(self):
        for p in ("/../secret.txt", "/%2e%2e/secret.txt", "/sub/../../secret.txt", "/link.txt", "//etc/passwd", "/%00", "/a\\..\\b", "/sub", "/missing"):
            st, _, body = self.r.get(p)
            self.assertIn(st, (400, 404), p)
            self.assertNotIn(b"outside", body, p)

    def test_methods_and_garbage(self):
        self.assertEqual(self.r.get("/", method="POST")[0], 405)
        self.assertEqual(self.r.http(b"nonsense\r\n\r\n")[0], 400)
        self.assertEqual(self.r.http(b"GET / HTTP/1.1\r\nX: " + b"a" * 20000 + b"\r\n\r\n")[0], 431)

    def test_the_bridge_path_needs_an_upgrade(self):
        self.assertEqual(self.r.get("/bridge")[0], 426)


class HostChecks(unittest.TestCase):
    def test_host_and_origin_must_name_this_device(self):
        r = Rig(hosts_fn=lambda: {"192.168.1.23", "eternalos.local"})
        try:
            self.assertEqual(r.get("/", extra="")[0], 400)                                        # Host: dev is not us (DNS rebinding)
            for host in ("192.168.1.23:8731", "eternalos.local:8731", "ETERNALOS.local"):
                self.assertEqual(r.http(("GET / HTTP/1.1\r\nHost: %s\r\n\r\n" % host).encode())[0], 200, host)
            ok = r.client(host="192.168.1.23:8731", origin="http://192.168.1.23:8731")
            self.assertTrue(ok.hello()["caps"] & CAP_WIFI)
            for origin in ("https://eternal.mu", "http://evil.example", "http://192.168.1.23:9999", "null"):
                with self.assertRaises(WifiClient.HandshakeFailed) as c:
                    r.client(login=False, host="192.168.1.23:8731", origin=origin)
                self.assertEqual(c.exception.status, 403, origin)
        finally:
            r.close()

    def test_origin_is_optional_for_non_browser_clients(self):
        r = Rig()
        try:
            self.assertTrue(r.client().hello())
        finally:
            r.close()


class Session(unittest.TestCase):
    def setUp(self):
        self.r = Rig()

    def tearDown(self):
        self.r.close()

    def test_hello_before_login_reports_the_transport(self):
        c = self.r.client(login=False)
        h = c.hello()
        self.assertEqual((h["version"], h["mode"], h["max_chunk"]), (2, 2, 65536))
        self.assertTrue(h["caps"] & CAP_WIFI and h["caps"] & 2 and not h["caps"] & 1)

    def test_nothing_else_works_before_login(self):
        c = self.r.client(login=False)
        for cmd in ("INFO", "LIST", "GET", "PUT_BEGIN", "DELETE", "FREE", "SAVES", "HOMES", "CRASHES", "CRASH_SEND", "LOGS"):
            with self.assertRaises(BridgeError) as e:
                c.call(CMD[cmd], {})
            self.assertEqual(e.exception.code, ERR["AUTH_REQUIRED"], cmd)

    def test_login_then_verbs_work(self):
        c = self.r.client()
        self.assertEqual(c.call(CMD["INFO"], {})["transport"], "wifi")
        self.assertEqual(c.call(CMD["LIST"], {"root": "games"})["entries"], [])
        self.assertIn("free", c.call(CMD["FREE"], {"root": "games"}))

    def test_the_proof_never_carries_the_password(self):
        sent = []
        class Tap:
            def __init__(self, s):
                self.s = s

            def sendall(self, d):
                sent.append(bytes(d))
                self.s.sendall(d)

            def __getattr__(self, n):
                return getattr(self.s, n)
        c = WifiClient(Tap(self.r.sock()))
        c.handshake()
        c.login(PW)
        self.assertNotIn(PW.encode(), b"".join(sent))

    def test_wrong_password_then_lockout_across_connections(self):
        for i in range(4):
            c = self.r.client(login=False)
            with self.assertRaises(BridgeError) as e:
                c.login("wrong234")
            self.assertEqual((e.exception.code, e.exception.aux), (ERR["AUTH_FAILED"], 4 - i))   # aux = tries left
        c = self.r.client(login=False)
        with self.assertRaises(BridgeError) as e:
            c.login("wrong234")
        self.assertEqual((e.exception.code, e.exception.aux), (ERR["LOCKED_OUT"], 60))
        with self.assertRaises(BridgeError) as e:                      # a brand new socket is locked too, with the right password
            self.r.client(login=True)
        self.assertEqual(e.exception.code, ERR["LOCKED_OUT"])
        self.r.clock.t += 60
        self.assertTrue(self.r.client().hello())

    def test_replayed_proof_from_another_connection_fails(self):
        s1 = self.r.client(login=False)
        ch = s1.call(CMD["AUTH_BEGIN"], {})
        proof = C.client_proof(PW, ch["salt"], ch["iterations"], ch["nonce"])
        s1.call(CMD["AUTH"], {"nonce": ch["nonce"], "proof": proof})
        s2 = self.r.client(login=False)
        s2.call(CMD["AUTH_BEGIN"], {})
        with self.assertRaises(BridgeError) as e:
            s2.call(CMD["AUTH"], {"nonce": ch["nonce"], "proof": proof})
        self.assertEqual(e.exception.code, ERR["AUTH_FAILED"])

    def test_bad_auth_requests(self):
        c = self.r.client(login=False)
        for body in ({}, {"nonce": 1, "proof": 2}, {"nonce": "zz", "proof": "zz"}):
            with self.assertRaises(BridgeError) as e:
                c.call(CMD["AUTH"], body)
            self.assertIn(e.exception.code, (ERR["BAD_REQUEST"], ERR["AUTH_FAILED"]))

    def test_install_verbs_are_usb_only(self):
        c = self.r.client()
        for cmd in ("BEGIN", "CHUNK", "END_ENTRY", "DONE", "ABORT"):
            with self.assertRaises(BridgeError) as e:
                c.call(CMD[cmd], {})
            self.assertEqual(e.exception.code, ERR["USB_ONLY"], cmd)

    def test_second_login_takes_over_and_retires_the_first(self):
        a = self.r.client()
        data = b"abcd"
        begin = {"root": "games", "path": "x.bin", "size": len(data), "crc": crc32(data)}
        h = a.call(CMD["PUT_BEGIN"], begin, raw=True)
        handle, _ = struct.unpack("<IQ", h)
        a.request(CMD["PUT_CHUNK"], struct.pack("<IQ", handle, 0) + data[:2], ok=True)
        b = self.r.client()
        with self.assertRaises(BridgeError) as e:                       # the first session is no longer logged in
            a.call(CMD["LIST"], {"root": "games"})
        self.assertEqual(e.exception.code, ERR["AUTH_REQUIRED"])
        self.assertEqual(b.call(CMD["LIST"], {"root": "games"})["entries"], [])
        self.assertEqual(len(self.r.bridge.files.uploads), 0)
        h = b.call(CMD["PUT_BEGIN"], dict(begin, resume=True), raw=True)
        handle, committed = struct.unpack("<IQ", h)
        self.assertEqual(committed, 2)
        b.request(CMD["PUT_CHUNK"], struct.pack("<IQ", handle, committed) + data[committed:], ok=True)
        b.request(CMD["PUT_END"], struct.pack("<I", handle), ok=True)
        self.assertEqual([e["name"] for e in b.call(CMD["LIST"], {"root": "games"})["entries"]], ["x.bin"])

    def test_dropping_the_connection_abandons_open_uploads(self):
        c = self.r.client()
        c.call(CMD["PUT_BEGIN"], {"root": "games", "path": "y.bin", "size": 4, "crc": 0}, raw=True)
        self.assertEqual(len(self.r.bridge.files.uploads), 1)
        c.sock.close()
        for th in self.r.threads:
            th.join(5)
        self.assertEqual(len(self.r.bridge.files.uploads), 0)


class Verbs(unittest.TestCase):
    """The same file-service rules as over USB, through the socket (service.py is not copied: this is the real dispatch)."""
    def setUp(self):
        self.r = Rig()
        self.c = self.r.client()
        self.games = self.r.tmp.name + "/games"

    def tearDown(self):
        self.r.close()

    def put(self, path, data, overwrite=False, root="games"):
        h = self.c.call(CMD["PUT_BEGIN"], {"root": root, "path": path, "size": len(data), "crc": crc32(data), "overwrite": overwrite}, raw=True)
        handle, _ = struct.unpack("<IQ", h)
        for off in range(0, len(data), 1000):
            self.c.request(CMD["PUT_CHUNK"], struct.pack("<IQ", handle, off) + data[off:off + 1000], ok=True)
        self.c.request(CMD["PUT_END"], struct.pack("<I", handle), ok=True)

    def test_put_get_list_delete_round_trip(self):
        data = os.urandom(5000)
        self.put("a/b.bin", data)
        self.assertEqual(open(self.games + "/a/b.bin", "rb").read(), data)
        self.assertEqual([e["name"] for e in self.c.call(CMD["LIST"], {"root": "games", "path": "a"})["entries"]], ["b.bin"])
        got = self.c.request(CMD["GET"], json.dumps({"root": "games", "path": "a/b.bin", "offset": 100, "length": 50}).encode(), ok=True)
        self.assertEqual((struct.unpack_from("<Q", got)[0], got[8:]), (5000, data[100:150]))
        self.c.call(CMD["DELETE"], {"root": "games", "path": "a/b.bin"})
        self.assertFalse(os.path.exists(self.games + "/a/b.bin"))

    def test_path_rules_hold_over_wifi(self):
        open(self.r.tmp.name + "/keep.txt", "w").write("keep")
        for bad in ("../keep.txt", "a/../../keep.txt", "/etc/passwd", "a//b", ".", "a\\b", "x\x00y"):
            for cmd, body in (("DELETE", {}), ("STAT", {}), ("LIST", {}), ("PUT_BEGIN", {"size": 1, "crc": 0})):
                with self.assertRaises(BridgeError) as e:
                    self.c.call(CMD[cmd], dict(body, root="games", path=bad), raw=cmd == "PUT_BEGIN")
                self.assertIn(e.exception.code, (ERR["BAD_PATH"], ERR["BAD_REQUEST"]), (cmd, bad))
        self.assertEqual(open(self.r.tmp.name + "/keep.txt").read(), "keep")

    def test_delete_is_as_careful_as_over_usb(self):
        os.makedirs(self.games + "/d")
        open(self.r.tmp.name + "/ro/f", "w").write("x")
        open(self.games + "/f", "w").write("x")
        os.symlink(self.r.tmp.name + "/secret.txt", self.games + "/s")
        cases = [({"root": "games", "path": "d"}, "IS_DIR"), ({"root": "games", "path": "nope"}, "NOT_FOUND"), ({"root": "ro", "path": "f"}, "READONLY"),
                 ({"root": "games", "path": "s"}, "BAD_PATH"), ({"root": "nowhere", "path": "f"}, "BAD_ROOT"), ({"root": "games"}, "BAD_PATH")]
        for body, code in cases:
            with self.assertRaises(BridgeError) as e:
                self.c.call(CMD["DELETE"], body)
            self.assertEqual(e.exception.code, ERR[code], body)
        self.assertTrue(os.path.isdir(self.games + "/d") and os.path.exists(self.games + "/f") and os.path.exists(self.r.tmp.name + "/secret.txt"))
        self.assertEqual(open(self.r.tmp.name + "/ro/f").read(), "x")

    def test_overwrite_is_refused_unless_asked(self):
        self.put("f.bin", b"old")
        with self.assertRaises(BridgeError) as e:
            self.put("f.bin", b"new")
        self.assertEqual(e.exception.code, ERR["EXISTS"])
        self.assertEqual(open(self.games + "/f.bin", "rb").read(), b"old")
        self.put("f.bin", b"new", overwrite=True)
        self.assertEqual(open(self.games + "/f.bin", "rb").read(), b"new")

    def test_a_bad_crc_discards_staging_and_keeps_the_old_file(self):
        self.put("g.bin", b"old")
        h = self.c.call(CMD["PUT_BEGIN"], {"root": "games", "path": "g.bin", "size": 3, "crc": 1, "overwrite": True}, raw=True)
        handle = struct.unpack_from("<I", h)[0]
        self.c.request(CMD["PUT_CHUNK"], struct.pack("<IQ", handle, 0) + b"bad", ok=True)
        with self.assertRaises(BridgeError) as e:
            self.c.request(CMD["PUT_END"], struct.pack("<I", handle), ok=True)
        self.assertEqual(e.exception.code, ERR["VERIFY"])
        self.assertEqual(open(self.games + "/g.bin", "rb").read(), b"old")
        self.assertEqual(os.listdir(self.games), ["g.bin"])


class Framing(unittest.TestCase):
    def setUp(self):
        self.r = Rig()
        self.c = self.r.client()

    def tearDown(self):
        self.r.close()

    def test_ping_is_answered_with_a_pong_carrying_the_payload(self):
        self.c.send_frame(W.OP_PING, b"abc")
        self.assertEqual(self.c.recv_event(), ("pong", b"abc"))

    def test_fragmented_request_is_one_request(self):
        from usbbridge.wire import encode
        msg = encode(CMD["HELLO"], 9)
        self.c.send_frame(W.OP_BINARY, msg[:5], fin=False)
        self.c.send_frame(W.OP_PING, b"x")
        self.c.send_frame(W.OP_CONT, msg[5:])
        got = [self.c.recv_event(), self.c.recv_event()]
        self.assertEqual(got[0], ("pong", b"x"))
        self.assertEqual(got[1][0], "message")

    def test_close_is_echoed_and_the_session_is_retired(self):
        self.c.send_frame(W.OP_CLOSE, struct.pack(">H", 1000))
        self.assertEqual(self.c.recv_event()[0:2], ("close", 1000))
        self.assertEqual(self.c.sock.recv(10), b"")

    def test_protocol_violations_close_with_the_rfc_code(self):
        for send, code in ((lambda c: c.send_frame(W.OP_TEXT, b"hi"), 1003), (lambda c: c.send_raw(b"\x82\x03abc"), 1002),
                           (lambda c: c.send_raw(b"\x82\xff" + struct.pack(">Q", 1 << 30)), 1009)):
            c = self.r.client()
            send(c)
            self.assertEqual(c.recv_event()[0:2], ("close", code))

    def test_a_garbage_bridge_message_is_an_error_reply_not_a_disconnect(self):
        self.c.send_frame(W.OP_BINARY, b"short")
        kind, data = self.c.recv_event()
        self.assertEqual(kind, "message")
        self.assertEqual(data[4], 0xFF)
        self.assertTrue(self.c.hello())

    def test_idle_connection_is_pinged_then_dropped(self):
        r = Rig(idle_s=0.05, max_idle=2)
        try:
            c = r.client()
            ev = []
            while True:
                try:
                    e = c.recv_event()
                except (OSError, EOFError):
                    break
                ev.append(e)
                if e[0] == "close":
                    break
            self.assertTrue(any(e[0] == "ping" for e in ev), ev)
        finally:
            r.close()


class ManageUrls(unittest.TestCase):
    """HELLO (after its 32 fixed bytes) and INFO carry `manage_urls`: where the device serves Connect. The WebUSB page offers "Open EternalOS Connect"."""
    URLS = ["http://eternalos.local:8731/", "http://169.254.170.2:8731/"]

    def test_wifi_hello_and_info_report_them(self):
        r = Rig(manage=lambda: self.URLS)
        try:
            c = r.client(login=False)
            self.assertEqual(c.hello()["manage_urls"], self.URLS)
            c.login(PW)
            self.assertEqual(c.call(CMD["INFO"], {})["manage_urls"], self.URLS)
        finally:
            r.close()

    def test_the_webusb_bridge_reports_them_too_and_old_clients_still_parse_hello(self):
        from usbbridge.wire import decode, encode
        b = Bridge(FileService({}), INFO, 1000, manage_fn=lambda: self.URLS)
        _, _, p = decode(b.process(encode(CMD["HELLO"], 1)))
        self.assertEqual(struct.unpack_from("<IIQQII", p), (2, 1000, 0, 0xFFFFFFFFFFFFFFFF, 2, 2))   # the first 32 bytes are as before
        self.assertEqual(json.loads(p[32:]), {"manage_urls": self.URLS})
        _, _, p = decode(b.process(encode(CMD["INFO"], 2)))
        self.assertEqual(json.loads(p)["manage_urls"], self.URLS)

    def test_nothing_is_added_when_there_is_nothing_to_say(self):
        from usbbridge.wire import decode, encode
        for fn in (None, lambda: []):
            b = Bridge(FileService({}), INFO, 1000, manage_fn=fn)
            _, _, p = decode(b.process(encode(CMD["HELLO"], 1)))
            self.assertEqual(len(p), 32)
            _, _, p = decode(b.process(encode(CMD["INFO"], 2)))
            self.assertEqual(json.loads(p)["manage_urls"], [])

    def test_a_failing_manage_fn_never_breaks_hello(self):
        from usbbridge.wire import decode, encode
        def boom():
            raise OSError("no")
        b = Bridge(FileService({}), INFO, 1000, manage_fn=boom)
        _, _, p = decode(b.process(encode(CMD["HELLO"], 1)))
        self.assertEqual(len(p), 32)


class UsbLink(unittest.TestCase):
    """A session that came in over the USB network (trust_fn says the peer is on that link) skips the password; Wi-Fi never does."""
    def test_trusted_peer_needs_no_password(self):
        r = Rig(transport="usbnet", trust_fn=lambda ip: True)
        try:
            c = r.client(login=False)
            h = c.hello()
            self.assertTrue(h["caps"] & CAP_WIFI)
            self.assertEqual(c.call(CMD["AUTH_BEGIN"], {}), {"authenticated": True, "link": "usb"})
            self.assertEqual(c.call(CMD["INFO"], {})["transport"], "usbnet")
            self.assertEqual(c.call(CMD["LIST"], {"root": "games"})["entries"], [])
            c.call(CMD["AUTH"], {"nonce": "00", "proof": "00"})        # a page that logs in anyway is fine
        finally:
            r.close()

    def test_trust_is_decided_per_peer_address(self):
        seen = []
        r = Rig(transport="usbnet", trust_fn=lambda ip: seen.append(ip) or ip == "10.9.9.9")
        try:
            c = r.client(login=False)                                   # the socketpair peer is ("", 0): not on the USB link
            with self.assertRaises(BridgeError) as e:
                c.call(CMD["LIST"], {"root": "games"})
            self.assertEqual(e.exception.code, ERR["AUTH_REQUIRED"])
            self.assertEqual(seen, [""])
        finally:
            r.close()

    def test_no_trust_function_means_no_trust_and_wifi_needs_the_password(self):
        for kw in ({}, {"transport": "usbnet"}):
            r = Rig(**kw)
            try:
                c = r.client(login=False)
                with self.assertRaises(BridgeError) as e:
                    c.call(CMD["INFO"], {})
                self.assertEqual(e.exception.code, ERR["AUTH_REQUIRED"])
            finally:
                r.close()

    def test_a_trusted_login_takes_over_like_any_other(self):
        r = Rig(transport="usbnet", trust_fn=lambda ip: True)
        try:
            a = r.client(login=False)
            a.call(CMD["INFO"], {})
            b = r.client(login=False)
            b.call(CMD["INFO"], {})
            with self.assertRaises(BridgeError) as e:
                a.call(CMD["INFO"], {})
            self.assertEqual(e.exception.code, ERR["AUTH_REQUIRED"])
        finally:
            r.close()


class UsbUnchanged(unittest.TestCase):
    """The default transport is USB: same HELLO caps as before, no Wi-Fi verbs."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.b = Bridge(FileService({}), INFO, 1000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_hello_caps_and_info(self):
        from usbbridge.wire import REPLY_OK, decode, encode
        c, _, p = decode(self.b.process(encode(CMD["HELLO"], 1)))
        self.assertEqual(struct.unpack("<IIQQII", p)[5], 2)
        c, _, p = decode(self.b.process(encode(CMD["INFO"], 2)))
        self.assertEqual(json.loads(p)["transport"], "usb")

    def test_wifi_verbs_and_install_verbs_keep_their_old_answers(self):
        from usbbridge.wire import REPLY_ERR, decode, encode
        for cmd in ("AUTH_BEGIN", "AUTH", "BEGIN"):
            c, _, p = decode(self.b.process(encode(CMD[cmd], 3)))
            self.assertEqual((c, struct.unpack_from("<I", p)[0]), (REPLY_ERR, ERR["UNSUPPORTED"]), cmd)


if __name__ == "__main__":
    unittest.main()
