"""Tiny sysbridge client (docs/sysbridge-api.md): one JSON line out, one back. Never raises on a missing daemon: returns None."""
import json, socket

SOCK = "/run/sysbridge.sock"


def call(cmd, sock=SOCK, timeout=5, **args):
    try:
        s = socket.socket(socket.AF_UNIX); s.settimeout(timeout); s.connect(sock)
        s.sendall((json.dumps(dict(args, id=1, cmd=cmd)) + "\n").encode())
        line = s.makefile().readline(); s.close()
        r = json.loads(line)
        return r if r.get("ok") else {"ok": False, "error": r.get("error")}
    except (OSError, ValueError):
        return None


def settings(sock=SOCK):
    r = call("settings.all", sock)
    res = (r or {}).get("result", {}) if r and r.get("ok") else {}
    v = dict(res.get("values", {}))
    if isinstance(res.get("user_set"), list):
        v["_user_set"] = res["user_set"]   # which user.* values the user set (the rest are defaults a home must not be given)
    return v


def seed_start_home(sock=SOCK):
    """Ask sysbridge to apply the card's start_home once (docs/firstboot.md). Best effort: no daemon, no key, a refusal are all fine."""
    return call("firstboot.seed_start", sock)
