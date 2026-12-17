"""RetroAchievements account for the 3DS settings applet (docs/retroachievements.md). The DS and DSi applets send ra.* to melonDS, which answers itself; the
3DS applet has no melonDS running, so sysbridge answers: ra.status and ra.logout read and delete $ETERNALOS_RA_DIR/token.json (the file melonDS reads), and
ra.login runs ra_login.py with the user name and password on its stdin only (never argv, environment, disk or a log). The password is dropped right after the
pipe write; the token never goes back to a client."""
import json
import os
import subprocess
import sys

from backends import WifiError
import safeio_path  # noqa: F401  (modes/common on sys.path)
import safeio

RA_DIR = os.environ.get("ETERNALOS_RA_DIR", "/storage/eternalos/ra")
HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ra_login.py")
MAX_FIELD = 64
# Every sign-in error code the helper and this module can return -> the sentence the applets show (fits the 3DS status line). Unknown codes fall back.
ERROR_TEXT = {
    "bad_credentials": "Wrong user name or password.",
    "ra_unreachable": "Couldn't reach RetroAchievements. Check Wi-Fi.",
    "ra_rate_limited": "Too many tries. Wait a minute and try again.",
    "ra_server": "RetroAchievements has a problem. Try again later.",
    "ra_failed": "Sign-in failed. Try again later.",
    "bad_value": "Enter a user name and password.",
}
FALLBACK_TEXT = ERROR_TEXT["ra_failed"]


def error_text(code):
    return ERROR_TEXT.get(code, FALLBACK_TEXT)


def ra_error(code):
    code = code if code in ERROR_TEXT else "ra_failed"
    return WifiError(code, ERROR_TEXT[code])


class Ra:
    def __init__(self, directory=None, host=None, timeout=30, helper=HELPER):
        self.dir, self.host, self.timeout, self.helper = directory or RA_DIR, host, timeout, helper
        self.token_path = os.path.join(self.dir, "token.json")

    def _user(self):
        try:
            d = json.loads(safeio.read_bounded(self.token_path, 4096))   # the folder is the session user's (SR-18): no link, no pipe, no huge file (SR-19)
        except (OSError, ValueError):
            return None
        user, token = (d.get("user"), d.get("token")) if isinstance(d, dict) else (None, None)
        return user if isinstance(user, str) and user and isinstance(token, str) and token else None

    def status(self):
        user = self._user()
        if not user:
            return {"state": "signed_out", "text": "Not signed in"}
        return {"state": "signed_in", "user": user, "text": "Signed in as " + user}

    def logout(self):
        for p in (self.token_path, self.token_path + ".tmp"):   # only ever these two files
            try:
                os.unlink(p)
            except FileNotFoundError:
                pass
            except OSError as e:
                raise ra_error("ra_failed") from e
        return {"state": "signed_out"}

    def login(self, user, password):
        for v in (user, password):
            if not isinstance(v, str) or not v or len(v) > MAX_FIELD or "\n" in v or "\r" in v:
                raise ra_error("bad_value")
        argv = [sys.executable, "-I", self.helper, "--dir", self.dir, "--timeout", str(max(1, self.timeout - 5))]
        if self.host:
            argv += ["--host", self.host]
        try:
            p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin"},
                                 close_fds=True)
            try:
                out, _ = p.communicate((user + "\n" + password + "\n").encode(), timeout=self.timeout)
            except subprocess.TimeoutExpired:
                p.kill(); p.communicate()
                raise ra_error("ra_unreachable") from None
        except OSError:
            raise ra_error("ra_failed") from None
        finally:
            user = password = None   # dropped right after the pipe write
        try:
            r = json.loads(out.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise ra_error("ra_failed") from None
        if not (isinstance(r, dict) and r.get("ok") is True):
            err = r.get("error") if isinstance(r, dict) else None
            raise ra_error(err)
        return {"state": "signed_in", "user": r.get("user"), "text": "Signed in as %s" % r.get("user")}

    def dispatch(self, cmd, req):
        if cmd == "ra.status":
            return self.status()
        if cmd == "ra.logout":
            return self.logout()
        if cmd == "ra.login":
            return self.login(req.get("user"), req.get("password"))
        raise ValueError("unknown_cmd")
