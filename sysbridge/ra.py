"""RetroAchievements account for the 3DS settings applet (docs/retroachievements.md). The DS and DSi applets send ra.* to melonDS, which answers itself; the
3DS applet has no melonDS running, so sysbridge answers: ra.status and ra.logout read and delete $ETERNALOS_RA_DIR/token.json (the file melonDS reads), and
ra.login runs ra_login.py with the user name and password on its stdin only (never argv, environment, disk or a log). The password is dropped right after the
pipe write; the token never goes back to a client."""
import json
import os
import subprocess
import sys

from backends import WifiError

RA_DIR = os.environ.get("ETERNALOS_RA_DIR", "/storage/eternalos/ra")
HELPER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ra_login.py")
MAX_FIELD = 64


class Ra:
    def __init__(self, directory=None, host=None, timeout=30, helper=HELPER):
        self.dir, self.host, self.timeout, self.helper = directory or RA_DIR, host, timeout, helper
        self.token_path = os.path.join(self.dir, "token.json")

    def _user(self):
        try:
            with open(self.token_path) as f:
                d = json.load(f)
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
                raise WifiError("ra_failed") from e
        return {"state": "signed_out"}

    def login(self, user, password):
        for v in (user, password):
            if not isinstance(v, str) or not v or len(v) > MAX_FIELD or "\n" in v or "\r" in v:
                raise ValueError("bad_value")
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
                raise WifiError("ra_unreachable") from None
        except OSError:
            raise WifiError("ra_failed") from None
        finally:
            user = password = None   # dropped right after the pipe write
        try:
            r = json.loads(out.decode().strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise WifiError("ra_failed") from None
        if not (isinstance(r, dict) and r.get("ok") is True):
            err = r.get("error") if isinstance(r, dict) else None
            raise WifiError(err if err in ("bad_credentials", "ra_unreachable") else "ra_failed")
        return {"state": "signed_in", "user": r.get("user"), "text": "Signed in as %s" % r.get("user")}

    def dispatch(self, cmd, req):
        if cmd == "ra.status":
            return self.status()
        if cmd == "ra.logout":
            return self.logout()
        if cmd == "ra.login":
            return self.login(req.get("user"), req.get("password"))
        raise ValueError("unknown_cmd")
