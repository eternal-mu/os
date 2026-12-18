"""ra_login.py main(): the helper sysbridge runs for a RetroAchievements sign-in (stdin: user and password, stdout: one JSON line, exit 0/1).
Only a local HTTP stub, never the real server."""
import contextlib
import io
import json
import os
import stat
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "sysbridge"))
import ra_login  # noqa: E402
import ra  # noqa: E402

TOKEN = "T0k3nT0k3nAbCd"


class Stub(BaseHTTPRequestHandler):
    def do_POST(self):
        q = {k: v[0] for k, v in parse_qs(self.rfile.read(int(self.headers.get("content-length", 0))).decode()).items()}
        if q.get("u") == "Limit":
            return self.send_response(429), self.end_headers()
        if q.get("u") == "Down":
            return self.send_response(503), self.end_headers()
        out = {"Success": True, "User": "Guest", "Token": TOKEN} if (q.get("u"), q.get("p")) == ("Guest", "pw") else {"Success": False, "Code": "invalid_credentials"}
        body = json.dumps(out).encode()
        self.send_response(200); self.send_header("content-length", str(len(body))); self.end_headers(); self.wfile.write(body)

    def log_message(self, *a):
        pass


class RaLoginMain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = HTTPServer(("127.0.0.1", 0), Stub)
        cls.host = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def run_main(self, stdin, *args):
        out = io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out):
                code = ra_login.main(list(args))
        finally:
            sys.stdin = old
        lines = out.getvalue().strip().splitlines()
        return code, json.loads(lines[-1]) if lines else None, out.getvalue()

    def test_a_good_sign_in_writes_the_token_and_prints_the_user_never_the_password(self):
        with tempfile.TemporaryDirectory() as t:
            d = os.path.join(t, "ra")
            code, reply, raw = self.run_main("Guest\npw\n", "--dir", d, "--host", self.host)
            self.assertEqual((code, reply), (0, {"ok": True, "user": "Guest"}))
            self.assertNotIn("pw", raw.replace('"ok"', ""))
            self.assertEqual(json.load(open(os.path.join(d, "token.json"))), {"user": "Guest", "token": TOKEN})
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, "token.json")).st_mode), 0o600)

    def test_a_missing_user_or_password_is_bad_credentials_and_makes_no_request(self):
        for stdin in ("", "\n\n", "Guest\n", "Guest\n\n", "\npw\n"):
            with tempfile.TemporaryDirectory() as t:
                code, reply, _ = self.run_main(stdin, "--dir", t + "/ra", "--host", "http://127.0.0.1:1")   # a port nobody listens on: a request would say ra_unreachable
                self.assertEqual((code, reply), (1, {"ok": False, "error": "bad_credentials"}), repr(stdin))
                self.assertFalse(os.path.exists(t + "/ra"))

    def test_a_refused_sign_in_keeps_an_existing_token(self):
        with tempfile.TemporaryDirectory() as t:
            ra_login.save(t + "/ra", "Old", "oldtoken")
            code, reply, _ = self.run_main("Guest\nnope\n", "--dir", t + "/ra", "--host", self.host)
            self.assertEqual((code, reply), (1, {"ok": False, "error": "bad_credentials"}))
            self.assertEqual(json.load(open(t + "/ra/token.json"))["user"], "Old")

    def test_the_failure_codes_the_applet_text_knows(self):
        with tempfile.TemporaryDirectory() as t:
            for user, want in (("Limit", "ra_rate_limited"), ("Down", "ra_server")):
                self.assertEqual(self.run_main(user + "\npw\n", "--dir", t, "--host", self.host)[:2], (1, {"ok": False, "error": want}))
            self.assertEqual(self.run_main("Guest\npw\n", "--dir", t, "--host", "http://127.0.0.1:1", "--timeout", "2")[:2], (1, {"ok": False, "error": "ra_unreachable"}))

    def test_a_token_that_cannot_be_saved_says_ra_failed_not_a_path(self):
        """An unwritable folder raises PermissionError, which the helper once printed as '[Errno 13] Permission denied: <path>' (not one of its codes, and a path in the reply)."""
        with tempfile.TemporaryDirectory() as t:
            os.chmod(t, 0o500)
            try:
                if os.access(t, os.W_OK):
                    self.skipTest("running as a user who can write anywhere")
                code, reply, raw = self.run_main("Guest\npw\n", "--dir", t + "/ra", "--host", self.host)
            finally:
                os.chmod(t, 0o700)
        self.assertEqual((code, reply), (1, {"ok": False, "error": "ra_failed"}))
        self.assertNotIn(t, raw)

    def test_every_code_the_helper_prints_has_a_sentence(self):
        for code in ("bad_credentials", "ra_unreachable", "ra_rate_limited", "ra_server", "ra_failed"):
            self.assertIn(code, ra.ERROR_TEXT)

    def test_arguments(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                ra_login.main([])   # --dir is required
            self.assertEqual(e.exception.code, 2)
            with self.assertRaises(SystemExit) as e:
                ra_login.main(["--dir", "x", "--timeout", "soon"])
            self.assertEqual(e.exception.code, 2)
            with self.assertRaises(SystemExit) as e:
                ra_login.main(["--dir", "x", "--password", "pw"])   # nothing secret in argv: there is no such option
            self.assertEqual(e.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
