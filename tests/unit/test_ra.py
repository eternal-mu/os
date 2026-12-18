"""3DS applet RetroAchievements sign-in (sysbridge/ra.py + ra_login.py). Only ever talks to a local HTTP stub: never the real RetroAchievements server."""
import json, os, re, stat, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
from backends import FakeWifi, WifiError  # noqa: E402
from sysbridge import Bridge  # noqa: E402
import ra  # noqa: E402
import schema  # noqa: E402

TOKEN = "T0k3nT0k3nAbCd"


class Stub(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("content-length", 0))).decode()
        q = {k: v[0] for k, v in parse_qs(body).items()}
        Stub.seen.append({"path": self.path, "q": q, "ua": self.headers.get("user-agent"), "ct": self.headers.get("content-type")})
        if q.get("r") != "login2":
            out = {"Success": False, "Error": "unknown request"}
        elif q.get("u") == "Guest" and q.get("p") == "pw!&=% x":
            out = {"Success": True, "User": "Guest", "Token": TOKEN, "Score": 1}
        elif q.get("u") == "Down":
            self.send_response(500); self.end_headers(); return
        elif q.get("u") == "Limit":
            self.send_response(429); self.end_headers(); return
        elif q.get("u") == "Junk":
            self.send_response(200); self.end_headers(); self.wfile.write(b"<html>not json"); return
        else:
            out = {"Success": False, "Error": "Invalid User/Password combination.", "Code": "invalid_credentials"}
        b = json.dumps(out).encode()
        self.send_response(200); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def log_message(self, *a):
        pass


class RaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.host = "http://127.0.0.1:%d" % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def setUp(self):
        Stub.seen.clear()
        self.d = tempfile.mkdtemp()
        self.ra = ra.Ra(self.d, host=self.host, timeout=10)
        self.tok = os.path.join(self.d, "token.json")

    def test_status_signed_out_then_reads_the_token_file(self):
        self.assertEqual(self.ra.status()["state"], "signed_out")
        self.assertEqual(self.ra.status()["text"], "Not signed in")
        with open(self.tok, "w") as f:
            json.dump({"user": "Guest", "token": TOKEN}, f)
        s = self.ra.status()
        self.assertEqual((s["state"], s["user"]), ("signed_in", "Guest"))
        self.assertIn("Guest", s["text"])
        self.assertNotIn(TOKEN, json.dumps(s))   # the token never goes to a settings client

    def test_status_ignores_a_damaged_token_file(self):
        for junk in ("", "{", '{"user":"x"}', '{"user":"","token":"abc"}', "[]"):
            with open(self.tok, "w") as f:
                f.write(junk)
            self.assertEqual(self.ra.status()["state"], "signed_out", junk)

    def test_login_stores_token_not_password(self):
        r = self.ra.login("Guest", "pw!&=% x")
        self.assertEqual((r["state"], r["user"]), ("signed_in", "Guest"))
        self.assertNotIn(TOKEN, json.dumps(r))
        self.assertEqual(json.load(open(self.tok)), {"user": "Guest", "token": TOKEN})
        self.assertEqual(stat.S_IMODE(os.stat(self.tok).st_mode), 0o600)
        self.assertEqual(os.listdir(self.d), ["token.json"])   # no temp file left
        for root, _, files in os.walk(self.d):
            for n in files:
                self.assertNotIn("pw!", open(os.path.join(root, n)).read())
        self.assertEqual(len(Stub.seen), 1)
        c = Stub.seen[0]
        self.assertEqual((c["path"], c["q"]["r"], c["q"]["u"], c["q"]["p"]), ("/dorequest.php", "login2", "Guest", "pw!&=% x"))
        self.assertTrue(c["ua"].startswith("EternalOS") and "(Linux)" in c["ua"])
        self.assertEqual(self.ra.status()["state"], "signed_in")

    def test_wrong_password_stores_nothing_and_leaks_nothing(self):
        with self.assertRaises(WifiError) as cm:
            self.ra.login("Guest", "wrongpassword")
        self.assertEqual(cm.exception.code, "bad_credentials")
        self.assertNotIn("wrongpassword", repr(cm.exception) + cm.exception.code)
        self.assertEqual(os.listdir(self.d), [])

    def test_failed_login_keeps_the_existing_token(self):
        with open(self.tok, "w") as f:
            json.dump({"user": "Old", "token": "oldoldold"}, f)
        with self.assertRaises(WifiError):
            self.ra.login("Guest", "nope")
        self.assertEqual(json.load(open(self.tok))["user"], "Old")

    def test_server_down_and_junk_answers(self):
        with self.assertRaises(WifiError) as cm:
            self.ra.login("Down", "x")
        self.assertEqual(cm.exception.code, "ra_server")
        with self.assertRaises(WifiError) as cm:
            self.ra.login("Junk", "x")
        self.assertEqual(cm.exception.code, "ra_unreachable")
        dead = ra.Ra(self.d, host="http://127.0.0.1:1", timeout=5)
        with self.assertRaises(WifiError) as cm:
            dead.login("Guest", "x")
        self.assertEqual(cm.exception.code, "ra_unreachable")
        self.assertEqual(os.listdir(self.d), [])

    def test_bad_input_never_reaches_the_helper(self):
        for u, p in (("", "x"), ("x", ""), ("a\nb", "x"), ("x", "a\nb"), ("x" * 100, "x"), (None, "x"), ("x", 5)):
            with self.assertRaises(WifiError) as cm:
                self.ra.login(u, p)
            self.assertEqual((cm.exception.code, cm.exception.message), ("bad_value", ra.ERROR_TEXT["bad_value"]))
        self.assertEqual(Stub.seen, [])

    def test_a_helper_that_hangs_is_killed_and_reads_as_unreachable(self):
        hang = os.path.join(self.d, "hang.py")
        with open(hang, "w") as f: f.write("import time\ntime.sleep(30)\n")
        slow = ra.Ra(os.path.join(self.d, "ra"), host=self.host, timeout=1, helper=hang)
        t0 = time.time()
        with self.assertRaises(WifiError) as cm:
            slow.login("Guest", "pw")
        self.assertEqual(cm.exception.code, "ra_unreachable")
        self.assertLess(time.time() - t0, 10)
        self.assertFalse(os.path.exists(os.path.join(self.d, "ra", "token.json")))

    def test_a_helper_that_cannot_start_reads_as_a_failed_sign_in(self):
        real = ra.subprocess.Popen
        def boom(*a, **kw): raise OSError("no python")
        ra.subprocess.Popen = boom
        try:
            with self.assertRaises(WifiError) as cm:
                self.ra.login("Guest", "pw")
        finally:
            ra.subprocess.Popen = real
        self.assertEqual((cm.exception.code, cm.exception.message), ("ra_failed", ra.ERROR_TEXT["ra_failed"]))

    def test_a_token_file_that_cannot_be_removed_says_so_and_keeps_signed_in(self):
        self.ra.login("Guest", "pw!&=% x")
        real = ra.os.unlink
        def deny(p): raise PermissionError("read-only")
        ra.os.unlink = deny
        try:
            with self.assertRaises(WifiError) as cm:
                self.ra.logout()
        finally:
            ra.os.unlink = real
        self.assertEqual(cm.exception.code, "ra_failed")
        self.assertEqual(self.ra.status()["state"], "signed_in")

    def test_logout_deletes_the_token_and_is_safe_when_signed_out(self):
        self.ra.login("Guest", "pw!&=% x")
        self.assertEqual(self.ra.logout()["state"], "signed_out")
        self.assertEqual(os.listdir(self.d), [])
        self.assertEqual(self.ra.logout()["state"], "signed_out")   # again: no error, nothing to delete
        os.makedirs(os.path.join(self.d, "sub")); open(os.path.join(self.d, "keep.txt"), "w").close()
        self.ra.logout()
        self.assertEqual(sorted(os.listdir(self.d)), ["keep.txt", "sub"])   # only the token file (and its temp) is ever removed

    def test_helper_gets_password_on_stdin_only(self):
        seen = {}
        real = ra.subprocess.Popen

        def spy(argv, **kw):
            seen["argv"], seen["env"] = list(argv), kw.get("env")
            return real(argv, **kw)
        ra.subprocess.Popen = spy
        try:
            self.ra.login("Guest", "pw!&=% x")
        finally:
            ra.subprocess.Popen = real
        self.assertFalse(any("pw!" in a or "Guest" in a for a in seen["argv"]))
        self.assertFalse(any("pw!" in str(v) for v in (seen["env"] or {}).values()))

    def test_every_error_has_plain_text_and_unknown_codes_fall_back(self):
        for code, text in ra.ERROR_TEXT.items():
            self.assertTrue(text.endswith(".") and len(text) <= 52 and "_" not in text and not re.search(r"eternalos|ds-os|eternalos", text, re.I), code)
        self.assertEqual(ra.error_text("nonsense_code"), ra.ERROR_TEXT["ra_failed"])
        self.assertEqual(ra.error_text(None), ra.ERROR_TEXT["ra_failed"])
        e = ra.ra_error("weird"); self.assertEqual((e.code, e.message), ("ra_failed", ra.ERROR_TEXT["ra_failed"]))

    def test_login_failures_carry_the_text(self):
        for user, code in (("Guest", "bad_credentials"), ("Down", "ra_server")):
            with self.assertRaises(WifiError) as cm:
                self.ra.login(user, "wrongpassword")
            self.assertEqual((cm.exception.code, cm.exception.message), (code, ra.ERROR_TEXT[code]))
        with self.assertRaises(WifiError) as cm:
            self.ra.login("Limit", "x")
        self.assertEqual((cm.exception.code, cm.exception.message), ("ra_rate_limited", ra.ERROR_TEXT["ra_rate_limited"]))
        with self.assertRaises(WifiError) as cm:
            ra.Ra(self.d, host="http://127.0.0.1:1", timeout=5).login("Guest", "x")
        self.assertEqual(cm.exception.message, ra.ERROR_TEXT["ra_unreachable"])

    def test_socket_reply_carries_the_message(self):
        import socket, sysbridge as sbmod
        sock = os.path.join(self.d, "s.sock")
        srv = sbmod.make_server(sock, Bridge(FakeWifi({}), ra=self.ra))
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = socket.socket(socket.AF_UNIX); c.connect(sock)
            c.sendall(b'{"v":1,"id":3,"cmd":"ra.login","user":"Guest","password":"nope"}\n')
            r = json.loads(c.makefile().readline()); c.close()
        finally:
            srv.shutdown(); srv.server_close()
        self.assertEqual((r["ok"], r["error"], r["message"]), (False, "bad_credentials", ra.ERROR_TEXT["bad_credentials"]))

    def test_bridge_dispatch_and_error_codes(self):
        b = Bridge(FakeWifi({}), ra=self.ra)
        self.assertEqual(b.handle({"cmd": "ra.status"})["state"], "signed_out")
        self.assertEqual(b.handle({"cmd": "ra.login", "user": "Guest", "password": "pw!&=% x"})["state"], "signed_in")
        self.assertEqual(b.handle({"cmd": "ra.status"})["user"], "Guest")
        self.assertEqual(b.handle({"cmd": "ra.logout"})["state"], "signed_out")
        with self.assertRaises(WifiError):
            b.handle({"cmd": "ra.login", "user": "Guest", "password": "bad"})
        with self.assertRaises(WifiError) as cm:
            b.handle({"cmd": "ra.login", "user": "Guest"})
        self.assertEqual(cm.exception.code, "bad_value")
        with self.assertRaises(ValueError):
            b.handle({"cmd": "ra.nope"})
        self.assertEqual(Bridge(FakeWifi({})).handle({"cmd": "ra.status"})["state"], "signed_out")   # no RA helper configured: status still answers

    def test_schema_has_one_definition_for_all_three_applets(self):
        cmds = lambda pages, pid: [(r.get("cmd"), r.get("key")) for p in pages if p["id"] == pid for r in p["rows"] if (r.get("cmd") or r.get("key") or "").startswith("ra.")]
        self.assertEqual(cmds(schema.PAGES, "overlay"), cmds(schema.DS_PAGES, "controls"))
        self.assertEqual(cmds(schema.PAGES, "overlay"), [("ra.status", None), ("ra.login", None), ("ra.logout", None), (None, "ra.enabled"), (None, "ra.hardcore"), (None, "ra.classic.hardcore")])

    def test_the_hardcore_row_is_in_every_applet_one_tap_default_off_and_says_what_it_does(self):
        self.assertIs(schema.RA_HARDCORE_ALLOWED, True)
        for pages, page in ((schema.PAGES, "overlay"), (schema.DS_PAGES, "controls")):
            rows = [r for p in pages if p["id"] == page for r in p["rows"] if r.get("key") == "ra.hardcore"]
            self.assertEqual(len(rows), 1, page)
        self.assertEqual(schema.KEYS["ra.hardcore"], (bool, None, None, False))        # a plain toggle: one tap, off by default
        m = schema.META["ra.hardcore"]
        self.assertNotEqual(m["label"], schema.META["ra.classic.hardcore"]["label"])    # two rows, two names
        for word in ("RetroArch", "loading states", "cheats", "rewind", "slow motion"): self.assertIn(word, m["help"])
        self.assertNotIn("approved EternalOS", m["help"])                                  # the old "until RetroAchievements approves EternalOS" text is gone

    def test_flag_off_removes_the_row_again(self):
        import importlib
        self.assertTrue(schema.ra_rows(False) and "ra.hardcore" not in [r.get("key") for r in schema.ra_rows(False)])
        self.assertIn("ra.hardcore", [r.get("key") for r in schema.ra_rows(True)])
        self.assertEqual(len(schema.PAGES), 11)   # home stays 7 tiles + the Crash Reports, Switch System, Connect over Wi-Fi and Classic consoles sub-pages

class TokenFileOwner(unittest.TestCase):
    """The sign-in made from the 3DS applet is written by root (sysbridge), but melonDS and PPSSPP read it as the session user: the folder and the file go to
    the owner of the folder above (the games partition, owned by the session user), or the DS, DSi and PSP homes would show signed out (SR-18)."""
    def test_token_file_and_folder_follow_the_owner_of_the_folder_above(self):
        import ra_login
        t = tempfile.mkdtemp(prefix="ra-own-"); self.addCleanup(__import__("shutil").rmtree, t, True)
        calls, real = [], (os.chown, os.fchown)
        os.chown = lambda p, u, g, **k: calls.append(("dir", os.path.basename(str(p)), u, g))
        os.fchown = lambda fd, u, g: calls.append(("file", None, u, g))
        try:
            ra_login.save(t + "/ra", "Player_1", "tok3n")
        finally:
            os.chown, os.fchown = real
        up = os.stat(t)
        self.assertIn(("dir", "ra", up.st_uid, up.st_gid), calls); self.assertIn(("file", None, up.st_uid, up.st_gid), calls)
        self.assertEqual(os.stat(t + "/ra/token.json").st_mode & 0o777, 0o600)

    def test_a_refused_chown_still_saves_the_token(self):
        import ra_login
        t = tempfile.mkdtemp(prefix="ra-own-"); self.addCleanup(__import__("shutil").rmtree, t, True)
        real = (os.chown, os.fchown)
        def deny(*a, **k): raise PermissionError()
        os.chown = os.fchown = deny
        try:
            ra_login.save(t + "/ra", "Player_1", "tok3n")
        finally:
            os.chown, os.fchown = real
        self.assertTrue(os.path.isfile(t + "/ra/token.json"))


if __name__ == "__main__":
    unittest.main()
