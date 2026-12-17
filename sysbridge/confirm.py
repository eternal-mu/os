"""SR-06: a physical confirmation for the commands that open a way into the device (docs/security-review.md SR-06, docs/sysbridge-api.md).

/run/sysbridge.sock is open to every local process, kiosk (the emulators, a compromised one) included. So the commands that reveal or
replace the SSH password and turn SSH or adb on are not applied when they arrive. sysbridge holds the request as the one pending
confirmation (30 s) and answers `confirm_pending` with a token and the sentence to show. It applies the request only when the person
holds the chord (default L + R) for 2 seconds on the device; B (or Back / Esc) refuses it.

Where the keys come from is the point: never the socket, never a kiosk-owned UI that says "confirmed". buttons.py (root) reads the
physical input devices, skips every virtual one (uinput: group `input` may create those, and kiosk is in that group), and writes
"<code> <value>" lines to /run/sysbridge-input.sock, mode 0600 and checked again with SO_PEERCRED (serve_input). Only key presses made
after the request count: keys already down when it arrives must be let go and pressed again.

The request is applied by sysbridge itself (a closure kept here), and the reply is collected with `confirm.status {token}`: once,
by the one that asked.

Bench: the marker file /run/eternalos-confirm-bypass (root-owned, not group/world writable, not a symlink) turns the confirmation off.
/run is tmpfs, so no image carries it, and `tools/release check` refuses an image that does (ota/publish.py)."""
import os
import secrets
import socketserver
import stat
import struct
import threading
import time

from backends import WifiError

BYPASS_PATH = "/run/eternalos-confirm-bypass"
INPUT_SOCKET = "/run/sysbridge-input.sock"
HOLD_S, TTL_S = 2.0, 30.0
KEEP_S = 120.0    # an answer nobody collected is dropped after this
DEFAULT_CHORD, DEFAULT_CANCEL = ("BTN_TL", "BTN_TR"), ("BTN_SOUTH", "KEY_BACK", "KEY_ESC")   # L + R; B on the 3DS layout, Back, Esc

REMOTE_ACCESS = {"dev.ssh.usb": "Turn on SSH over USB?", "dev.ssh.wifi": "Turn on SSH over Wi-Fi?", "dev.adb.usb": "Turn on USB debugging?"}
PASSWORD = {"dev.password": "Show the SSH password?", "dev.password.new": "Make a new SSH password?"}
# Looked at and left open: ota.* (every manifest is signed; the keys are in the image, no command sets a key or a URL), connect.* (the page
# is behind its own password and has no shell), reports.auto (sends only a scrubbed report), saves/themes/hbmenu (user data, signed updater).


def needs_confirm(req, store):
    """The question to ask (a sentence) when this request needs the person at the device, else None. Turning off never needs it;
    neither does setting what is already on."""
    cmd = req.get("cmd")
    if not isinstance(cmd, str):
        return None
    if cmd in PASSWORD:
        return PASSWORD[cmd]
    if cmd == "settings.set":
        key = req.get("key")
        if isinstance(key, str) and key in REMOTE_ACCESS and req.get("value", True) is not False:
            if req.get("value") is True and store.get(key) is True:
                return None
            return REMOTE_ACCESS[key]
    return None


class Busy(Exception):
    """Another confirmation is already waiting."""


class ConfirmPending(WifiError):
    """The reply to a request that now waits for the chord: error `confirm_pending` plus token, expires_s and the prompt as `message`."""

    def __init__(self, token, expires_s, prompt):
        super().__init__("confirm_pending", prompt)
        self.extra = {"token": token, "expires_s": expires_s}


class Bypass:
    """The bench switch: True only for a regular file at `path`, owned by `uid` (root), writable by nobody else. A file kiosk made is
    owned by kiosk, so it does not count."""

    def __init__(self, path=BYPASS_PATH, uid=0):
        self.path, self.uid = path, uid

    def __call__(self):
        try:
            st = os.lstat(self.path)
        except OSError:
            return False
        return stat.S_ISREG(st.st_mode) and st.st_uid == self.uid and not st.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def _codes(names):
    from buttons import keycode
    return tuple(keycode(n) for n in names)


class Confirm:
    def __init__(self, chord=DEFAULT_CHORD, cancel=DEFAULT_CANCEL, label="L + R", cancel_label="B", hold_s=HOLD_S, ttl_s=TTL_S,
                 now=time.monotonic, bypass=lambda: False):
        self.chord, self.cancel = _codes(chord), frozenset(_codes(cancel))
        self.label, self.cancel_label, self.hold_s, self.ttl_s = label, cancel_label, hold_s, ttl_s
        self.now, self.bypass = now, bypass
        self.lock = threading.RLock()
        self.p = None        # the pending request
        self.done = {}       # token -> (finished_at, outcome)
        self.down, self.hold_since = set(), None

    # --- the request side (socket threads) ---
    def request(self, req, apply_fn, what):
        """Hold `apply_fn` until the chord. Returns {token, expires_s, prompt}, or None when the bench bypass is on (the caller applies it
        at once). Raises Busy when one is already waiting."""
        if self.bypass():
            return None
        with self.lock:
            self._tick()
            if self.p is not None:
                raise Busy()
            token = secrets.token_hex(8)
            prompt = "%s Hold %s for %d seconds to confirm, press %s to cancel." % (what, self.label, self.hold_s, self.cancel_label)
            self.p = {"token": token, "apply": apply_fn, "prompt": prompt, "cmd": str(req.get("cmd")), "until": self.now() + self.ttl_s}
            self.down, self.hold_since = set(), None   # only keys pressed from now on count
            return {"token": token, "expires_s": int(self.ttl_s), "prompt": prompt}

    def status(self, token=None):
        """No token: whether something waits and what to show (never a result). With the asker's token: the outcome, handed out once."""
        with self.lock:
            self._tick()
            if token is not None and token in self.done:
                out = self.done.pop(token)[1]
                return dict(out)
            if self.p is None:
                return {"state": "idle"}
            hold = 0.0
            if self.hold_since is not None:
                hold = min(1.0, (self.now() - self.hold_since) / self.hold_s)
            return {"state": "pending", "prompt": self.p["prompt"], "left_s": max(0, int(self.p["until"] - self.now() + 0.999)),
                    "hold": round(hold, 2), "mine": token is not None and token == self.p["token"]}

    # --- the key side (the input socket's thread, a timer) ---
    def key(self, code, value):
        if value not in (0, 1):    # 2 is key repeat
            return
        with self.lock:
            if self.p is None:
                return
            if value == 1:
                if code in self.cancel:
                    self._finish({"state": "refused", "reason": "cancelled"})
                    return
                self.down.add(code)
            else:
                self.down.discard(code)
            self._tick()

    def poll(self):
        with self.lock:
            self._tick()

    def _tick(self):
        p = self.p
        for t in [t for t, (at, _) in self.done.items() if self.now() - at > KEEP_S]:
            del self.done[t]
        if p is None:
            return
        t = self.now()
        if t >= p["until"]:
            self._finish({"state": "refused", "reason": "timeout"})
            return
        if all(c in self.down for c in self.chord):
            if self.hold_since is None:
                self.hold_since = t
            if t - self.hold_since >= self.hold_s:
                self._apply()
        else:
            self.hold_since = None

    def _apply(self):
        p = self.p
        try:
            out = dict(p["apply"]() or {})
            out["state"] = "applied"
        except WifiError as e:
            out = {"state": "failed", "error": e.code}
        except ValueError as e:
            out = {"state": "failed", "error": str(e) if str(e) in ("bad_request", "bad_value", "unknown_cmd") else "bad_request"}
        except Exception:
            out = {"state": "failed", "error": "internal"}
        self._finish(out)

    def _finish(self, out):
        p, self.p = self.p, None
        self.down, self.hold_since = set(), None
        self.done[p["token"]] = (self.now(), out)


def from_profile(profile, bypass=None, now=time.monotonic):
    """Chord, cancel keys and their labels from the device profile's optional "confirm" block (key names or numbers), else L + R and B."""
    c = (profile or {}).get("confirm") or {}
    return Confirm(chord=c.get("chord", DEFAULT_CHORD), cancel=c.get("cancel", DEFAULT_CANCEL), label=c.get("label", "L + R"),
                   cancel_label=c.get("cancel_label", "B"), now=now, bypass=bypass if bypass is not None else Bypass())


# --- the input socket (root only) ---
EVT = struct.Struct("iII")


def serve_input(path, cf, uid=0):
    """Listen on `path` (mode 0600) for "<code> <value>" lines from the button daemon and hand them to cf.key. A peer that is not `uid`
    (SO_PEERCRED) is dropped before it is read. Returns the server (already serving on a thread)."""
    import socket

    class H(socketserver.StreamRequestHandler):
        def handle(self):
            try:
                _pid, peer, _gid = struct.unpack("iII", self.connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, EVT.size))
            except OSError:
                return
            if peer != uid:
                return
            for line in self.rfile:
                parts = line.split()
                if len(parts) != 2 or not all(p.lstrip(b"-").isdigit() for p in parts):
                    continue
                code, value = int(parts[0]), int(parts[1])
                if 0 <= code <= 0x2ff and value in (0, 1, 2):
                    cf.key(code, value)

    class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
        daemon_threads = True
    if os.path.exists(path):
        os.unlink(path)
    old = os.umask(0o177)
    try:
        srv = S(path, H)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def tick_loop(cf, every=0.2):
    while True:
        cf.poll()
        time.sleep(every)
