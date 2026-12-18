#!/usr/bin/env python3
"""RetroAchievements sign-in helper for the 3DS settings applet (docs/retroachievements.md). sysbridge (ra.py) runs it with the user name and the password
on stdin, two lines, and nothing in argv or the environment. It makes the same `login2` request melonDS's rcheevos client makes, writes the token file
melonDS reads ($dir/token.json, mode 0600, atomic) and prints one JSON line: {"ok":true,"user":..} or {"ok":false,"error":"bad_credentials"|"ra_unreachable"|"ra_rate_limited"|"ra_server"}.
The password is never written to disk, a log or the output. Usage: ra_login.py --dir DIR [--host URL] [--timeout SECONDS]"""
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

HOST = "https://retroachievements.org"
USER_AGENT = "EternalOS-sysbridge/%s (Linux)" % os.environ.get("ETERNALOS_VERSION", "0.1.0")
SAFE = re.compile(r"^[A-Za-z0-9_\-.]{1,64}$")   # what a RetroAchievements user name and token look like; anything else is not ours to write into JSON


def login(user, password, host=HOST, timeout=20):
    """-> (user, token); raises PermissionError for a refused sign-in, ConnectionError for anything else."""
    body = urllib.parse.urlencode({"r": "login2", "u": user, "p": password}).encode()
    req = urllib.request.Request(host.rstrip("/") + "/dorequest.php", data=body, method="POST",
                                 headers={"User-Agent": USER_AGENT, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.loads(r.read(65536).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        raise ConnectionError("ra_rate_limited" if e.code == 429 else "ra_server" if e.code >= 500 else "ra_unreachable") from None
    except (urllib.error.URLError, OSError, ValueError):
        raise ConnectionError("ra_unreachable") from None
    if not isinstance(reply, dict):
        raise ConnectionError("ra_unreachable")
    if reply.get("Success") is not True:
        if reply.get("Code") in ("invalid_credentials", "expired_token", "access_denied") or "Invalid" in str(reply.get("Error", "")):
            raise PermissionError("bad_credentials")
        raise ConnectionError("ra_unreachable")
    name, token = reply.get("User"), reply.get("Token")
    if not (isinstance(name, str) and isinstance(token, str) and SAFE.match(name) and SAFE.match(token)):
        raise ConnectionError("ra_unreachable")
    return name, token


def save(directory, user, token):
    """token.json written 0600 from the first byte, through a temp file and a rename: a crash never leaves half a token."""
    created = not os.path.isdir(directory)
    os.makedirs(directory, exist_ok=True)
    up = os.stat(os.path.dirname(os.path.abspath(directory)))   # sysbridge is root; the emulators read and replace this file as the session user, who owns the folder above
    if created:
        try:
            os.chown(directory, up.st_uid, up.st_gid)
        except OSError:
            pass
    path, tmp = os.path.join(directory, "token.json"), os.path.join(directory, "token.json.tmp")
    try:
        os.unlink(tmp)
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        try:
            os.fchown(f.fileno(), up.st_uid, up.st_gid)
        except OSError:
            pass
        f.write(json.dumps({"user": user, "token": token}, separators=(",", ":")) + "\n")
    os.replace(tmp, path)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--timeout", type=float, default=20)
    args = ap.parse_args(argv)
    user, password = sys.stdin.readline().rstrip("\n"), sys.stdin.readline().rstrip("\n")
    if not user or not password:
        print(json.dumps({"ok": False, "error": "bad_credentials"}))
        return 1
    try:
        name, token = login(user, password, args.host, args.timeout)
    except PermissionError as e:   # login() only: a refused sign-in
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1
    except ConnectionError as e:
        print(json.dumps({"ok": False, "error": str(e)}))
        return 1
    except OSError:
        print(json.dumps({"ok": False, "error": "ra_unreachable"}))
        return 1
    try:
        save(args.dir, name, token)
    except OSError:   # an unwritable card or folder: not the network, and the message holds a path
        print(json.dumps({"ok": False, "error": "ra_failed"}))
        return 1
    print(json.dumps({"ok": True, "user": name}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
