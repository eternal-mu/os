"""Connect over Wi-Fi, sysbridge side (docs/connect-wifi.md): the `connect.wifi` setting, the per-device password, and the
state file the Wi-Fi server (usbbridge/wifi.py, unit eternalos-connect.service) reads.

Credential: the password is 10 random characters from an unambiguous alphabet. Only a PBKDF2-HMAC-SHA256 key (salt, iterations, key)
is stored, in <state_dir>/connect.json (mode 0600), never the password. The password is kept in memory until it has been shown
once (`connect.password`) or replaced (`connect.password.new` returns it). Generated on the first enable only.

Login (no cleartext password on the wire): the server sends {nonce, salt, iterations}; the client derives
key = PBKDF2(password, salt, iterations) and answers proof = HMAC-SHA256(key, TAG || nonce). A nonce works once and for 30 s;
5 failed proofs lock every login for 60 s (the `Auth` class, shared with the server).

Profile (all optional): "connect": {"port": 8731, "hostname": "eternalos", "dir": ...}; the Wi-Fi interface is the one the Developer
page uses (`dev.wifi.iface`, `wifi.interface`, else wlan0)."""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import subprocess
import threading
import time

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no 0 o 1 l i
PW_LEN = 10
ITERATIONS = 50000
TAG = b"eternalos-connect-wifi-v1"
MAX_FAILS = 5
LOCKOUT_S = 60
NONCE_TTL_S = 30
DEFAULT_PORT = 8731
DEFAULT_NAME = "eternalos"
UNIT = "eternalos-connect.service"


class Locked(Exception):
    def __init__(self, seconds=0):
        super().__init__("locked out for %d s" % seconds)
        self.seconds = seconds


class NoCredential(Exception):
    pass


def new_password():
    return "".join(secrets.choice(ALPHABET) for _ in range(PW_LEN))


def normalize(pw):
    return (pw or "").strip().lower()


def derive_key(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", normalize(password).encode("utf-8"), salt, iterations, 32)


def make_credential(password, salt=None):
    salt = salt or os.urandom(16)
    return {"salt": salt.hex(), "iterations": ITERATIONS, "key": derive_key(password, salt, ITERATIONS).hex()}


def proof(key, nonce):
    return hmac.new(key, TAG + nonce, hashlib.sha256).digest()


def client_proof(password, salt_hex, iterations, nonce_hex):
    """What the browser (or wificlient.py) sends: hex HMAC of the nonce under the key derived from the password."""
    return proof(derive_key(password, bytes.fromhex(salt_hex), iterations), bytes.fromhex(nonce_hex)).hex()


class Auth:
    """Server-wide login state: nonces, failure count and lockout are shared by every connection. `load()` returns the
    credential dict {salt, iterations, key} (hex strings) or None; it is read on every challenge, so a new password applies at once."""
    def __init__(self, load, clock=time.monotonic, rand=os.urandom, max_fails=MAX_FAILS, lockout_s=LOCKOUT_S, ttl_s=NONCE_TTL_S):
        self.load, self.clock, self.rand = load, clock, rand
        self.max_fails, self.lockout_s, self.ttl_s = max_fails, lockout_s, ttl_s
        self.fails, self.locked_until, self.nonces = 0, 0.0, {}
        self.lock = threading.Lock()

    def _check_lock(self):
        now = self.clock()
        if now < self.locked_until:
            raise Locked(int(self.locked_until - now + 0.999))
        if self.locked_until:                       # the lockout ran out: a fresh count
            self.locked_until, self.fails = 0.0, 0

    def locked_for(self):
        with self.lock:
            return max(0, int(self.locked_until - self.clock() + 0.999)) if self.locked_until else 0

    def tries_left(self):
        with self.lock:
            now = self.clock()
            if self.locked_until and now >= self.locked_until:
                return self.max_fails
            return self.max_fails - self.fails

    def challenge(self):
        with self.lock:
            self._check_lock()
            cred = self.load()
            if not cred:
                raise NoCredential()
            now = self.clock()
            self.nonces = {n: t for n, t in self.nonces.items() if t > now}
            while len(self.nonces) >= 16:           # a flood of challenges cannot grow the table
                self.nonces.pop(min(self.nonces, key=self.nonces.get))
            nonce = self.rand(16).hex()
            self.nonces[nonce] = now + self.ttl_s
            return {"nonce": nonce, "salt": cred["salt"], "iterations": cred["iterations"], "alg": "pbkdf2-sha256/hmac-sha256", "tag": TAG.decode()}

    def verify(self, nonce_hex, proof_hex):
        """True for a good proof of a live nonce. False (and a counted failure) for anything else. Raises Locked."""
        with self.lock:
            self._check_lock()
            now = self.clock()
            exp = self.nonces.pop(nonce_hex, None) if isinstance(nonce_hex, str) else None
            ok = False
            cred = self.load()
            if exp is not None and exp > now and cred and isinstance(proof_hex, str):
                try:
                    want = proof(bytes.fromhex(cred["key"]), bytes.fromhex(nonce_hex))
                    ok = hmac.compare_digest(want, bytes.fromhex(proof_hex))
                except ValueError:
                    ok = False
            if ok:
                self.fails = 0
                return True
            self.fails += 1
            if self.fails >= self.max_fails:
                self.locked_until = now + self.lockout_s
            return False


# --- names ---

def avahi_running(run="/run/avahi-daemon/pid"):
    try:
        with open(run) as f:
            pid = int(f.read().strip())
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def choose_name(profile, avahi, hostname):
    """-> (name without .local, whether our own mDNS responder should run). Avahi, when it runs, already announces the system host name."""
    if avahi:
        return hostname, False
    n = ((profile or {}).get("connect") or {}).get("hostname")
    ok = isinstance(n, str) and re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?", n or "")
    return (n if ok else DEFAULT_NAME), True


def wifi_iface(profile):
    p = profile or {}
    return ((p.get("dev") or {}).get("wifi") or {}).get("iface") or (p.get("wifi") or {}).get("interface") or "wlan0"


def usb_iface(profile):
    return (((profile or {}).get("dev") or {}).get("usb") or {}).get("iface") or "usb0"


def iface_network(iface, runner=None):
    """The IPv4 network `iface` is on (ipaddress.IPv4Network, host bits cleared) or None. Decides which peers are on the USB link."""
    if not iface:
        return None
    try:
        out = (runner or (lambda argv: subprocess.run(argv, capture_output=True, text=True, timeout=10).stdout))(["ip", "-4", "-o", "addr", "show", "dev", iface])
        m = re.search(r"\binet (\d+\.\d+\.\d+\.\d+/\d+)", out or "")
        return ipaddress.ip_network(m.group(1), strict=False) if m else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def manage_urls(state, link, addr):
    """The URLs the Connect manage app answers on over `link` ("wifi" or "usb"): the shared .local name first, then that link's own IP.
    Empty when nothing is served on that link right now (setting off, cable out, no address). `state` is connect.json, `addr(iface)` -> ip or None."""
    if not isinstance(state, dict) or not state:
        return []
    if link == "usb":
        on, iface = state.get("usb") is True, state.get("usb_iface") or "usb0"
    else:
        on, iface = state.get("enabled") is True, state.get("iface") or "wlan0"
    ip = addr(iface) if on else None
    if not ip:
        return []
    port = int(state.get("port", DEFAULT_PORT))
    return ["http://%s.local:%d/" % (state.get("name") or DEFAULT_NAME, port), "http://%s:%d/" % (ip, port)]


def manage_fn(state_dir, link, addr):
    """A callable for Bridge(manage_fn=...): reads connect.json each time, so it follows the setting and the addresses."""
    def fn():
        try:
            with open(os.path.join(state_dir, "connect.json")) as f:
                return manage_urls(json.load(f), link, addr)
        except (OSError, ValueError):
            return []
    return fn


class Connect:
    """`state_dir=None` is the in-memory mode (unit tests, hosts without the unit): nothing touches the disk or systemd."""

    def __init__(self, store, profile=None, state_dir=None, run_dir="/run/eternalos-connect", runner=None, addr=None, avahi=None, hostname=None):
        self.store, self.profile = store, profile or {}
        p = self.profile.get("connect") or {}
        self.dir = state_dir if state_dir is not None else p.get("dir")
        self.run_dir, self.port = run_dir, int(p.get("port", DEFAULT_PORT))
        self.iface, self.usb_iface = wifi_iface(self.profile), usb_iface(self.profile)
        self.usb = p.get("usb", True) is not False   # also serve on the USB network (docs/connect-wifi.md); a profile can turn it off
        self.run = runner or self._run
        if addr is None:
            from dev import iface_addr
            addr = iface_addr
        self.addr = addr
        self.avahi = avahi or avahi_running
        self.hostname = hostname
        self.lock = threading.RLock()
        self.cred, self.pending, self.up, self.ok, self.wifi_on = None, None, None, False, None
        if self.dir:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            self.cred = self._read_cred()

    @staticmethod
    def _run(argv, input=None):
        r = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout

    def enabled(self):
        return bool(self.store.get("connect.wifi"))

    # --- credential ---
    def _file(self):
        return os.path.join(self.dir, "connect.json")

    def _read_cred(self):
        try:
            d = json.load(open(self._file()))
            return {k: d[k] for k in ("salt", "iterations", "key")}
        except (OSError, ValueError, KeyError):
            return None

    def _name(self):
        return choose_name(self.profile, self.avahi(), self.hostname or _hostname())

    def _write(self, enabled):
        if not self.dir:
            return
        name, own = self._name()
        doc = {"enabled": enabled, "usb": self.usb, "port": self.port, "name": name, "own_mdns": own, "iface": self.iface, "usb_iface": self.usb_iface}
        if self.cred:
            doc.update(self.cred)
        tmp = self._file() + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f)
        os.replace(tmp, self._file())

    def _generate(self):
        pw = new_password()
        self.cred, self.pending = make_credential(pw), pw
        return pw

    def password(self):
        """The password if it has not been shown yet, else a note (only a hash is kept, so it cannot be shown again)."""
        with self.lock:
            if self.pending:
                pw, self.pending = self.pending, None
                return {"password": pw}
            return {"password": "Not shown again. Use New password."}

    def rotate(self):
        with self.lock:
            pw = self._generate()
            self.pending = None                      # the caller shows it now
            self._write(self.enabled())
            if self.enabled() and self.dir:
                self.run(["systemctl", "restart", UNIT])   # ends every open session
            return {"password": pw}

    # --- unit ---
    def reconcile(self, force=False):
        """Make the unit match the setting. True when something was started, stopped or rewritten."""
        with self.lock:
            wifi = self.enabled()
            want = wifi or self.usb                  # the unit runs for either link
            if wifi and not self.cred:
                self._generate()
            if not self.dir:
                self.up, self.ok, self.wifi_on = want, want, wifi
                return True
            if (want, wifi) == (self.up, self.wifi_on) and self.ok and not force:
                return False
            self._write(wifi)
            os.makedirs(self.run_dir, mode=0o755, exist_ok=True)
            marker = os.path.join(self.run_dir, "enabled")
            if want:
                open(marker, "w").close()
                # the Wi-Fi setting changed while the unit runs for usb0: restart, so Wi-Fi sessions end when it goes off (and the listener is re-read when it comes on)
                rc, _ = self.run(["systemctl", "restart" if self.up and self.wifi_on != wifi else "start", UNIT])
            else:
                try:
                    os.unlink(marker)
                except OSError:
                    pass
                rc, _ = self.run(["systemctl", "stop", UNIT])
            self.ok = rc == 0
            self.up = want if rc == 0 else None      # None: try again at the next poll
            self.wifi_on = wifi if rc == 0 else None
            return True

    def loop(self, every=5):
        while True:
            try:
                self.reconcile()
            except Exception:
                pass
            time.sleep(every)

    # --- reporting ---
    def status(self):
        with self.lock:
            on = self.enabled()
            ip = self.addr(self.iface) if on else None
            name, _ = self._name()
            if not on:
                a_name = a_ip = "Off"
            elif not ip:
                a_name = a_ip = "Not on Wi-Fi"
            else:
                a_name, a_ip = "http://%s.local:%d" % (name, self.port), "http://%s:%d" % (ip, self.port)
            uip = self.addr(self.usb_iface) if self.usb else None
            return {"enabled": on, "running": bool(on and self.ok and self.up), "usb": self.usb, "usb_address": uip,
                    "usb_url": "http://%s:%d" % (uip, self.port) if uip else None, "port": self.port, "name": name + ".local", "address": ip,
                    "address_name": a_name, "address_ip": a_ip,
                    "addresses": a_name + " or " + a_ip if ip and on else a_name}


def _hostname():
    import socket
    return socket.gethostname()
