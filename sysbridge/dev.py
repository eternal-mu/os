"""Developer access for sysbridge: an SSH server (dropbear) that is on out of the box, controlled from the settings applet.

Defaults: `dev.ssh.usb` true (listens only on the USB gadget network's address, so it needs the cable), `dev.ssh.wifi` false.
Credentials: no shared password. The first start generates a random per-device root password (kept in <dir>/password, mode 0600,
never in the settings store, a log or a report bundle) and sets it with chpasswd. `dev.password` reveals it, `dev.password.new`
rotates it. Public keys in /storage/.ssh/authorized_keys and <dir>/authorized_keys are accepted too. The host key lives in
<dir>/host_ed25519 (data partition: it survives OTA updates and reboots).

The listener is the systemd unit eternalos-ssh.service (stage/overlay/etc/systemd/system). sysbridge writes its bind list to
/run/eternalos-ssh/env and (re)starts it whenever the wanted addresses change; a poll thread follows DHCP/link changes.
Profile (profiles/*.json), all optional:
  "dev": {"dir": "/var/lib/eternalos/dev", "port": 22, "usb": {"iface": "usb0"}, "wifi": {"iface": "wlan0"}}"""
import os
import re
import secrets
import subprocess
import threading
import time

ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"  # no 0/o/1/l
PW_LEN = 12
KEYS_SRC = ("/storage/.ssh/authorized_keys",)


def iface_addr(iface, runner=None):
    """First IPv4 address of `iface`, or None when the interface or address is missing."""
    if not iface:
        return None
    if runner is None:
        return _ioctl_addr(iface)   # no fork: the loops below ask every few seconds, and `ip` costs ~8 ms of CPU each on the RG DS
    try:
        out = runner(["ip", "-4", "-o", "addr", "show", "dev", iface])
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"\binet (\d+\.\d+\.\d+\.\d+)", out or "")
    return m.group(1) if m else None


def _ioctl_addr(iface):
    """SIOCGIFADDR: the primary IPv4 address, None when the interface or its address is missing."""
    import fcntl
    import socket
    import struct
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            r = fcntl.ioctl(s.fileno(), 0x8915, struct.pack("256s", iface.encode()[:15]))
        return socket.inet_ntoa(r[20:24])
    except (OSError, ValueError):
        return None


def _out(argv):
    return subprocess.run(argv, capture_output=True, text=True, timeout=10).stdout


def new_password():
    return "".join(secrets.choice(ALPHABET) for _ in range(PW_LEN))


class Dev:
    """`dev_dir=None` is the in-memory mode (unit tests, hosts without the unit): nothing touches the disk or systemd."""

    def __init__(self, store, profile=None, dev_dir=None, run_dir="/run/eternalos-ssh", runner=None, addr=None, keys_src=KEYS_SRC):
        self.store = store
        p = ((profile or {}).get("dev")) or {}
        self.dir = dev_dir if dev_dir is not None else p.get("dir")
        self.run_dir, self.port, self.keys_src = run_dir, int(p.get("port", 22)), keys_src
        self.ifaces = {"usb": (p.get("usb") or {}).get("iface", "usb0"),
                       "wifi": (p.get("wifi") or {}).get("iface") or ((profile or {}).get("wifi") or {}).get("interface") or "wlan0"}
        self.run = runner or self._run
        self.addr = addr or (lambda iface: iface_addr(iface))
        self.lock = threading.RLock()
        self.bound, self.ok = [], False
        self._pw, self._fp = None, None
        if self.dir:
            os.makedirs(self.dir, mode=0o700, exist_ok=True)
            self._ensure_password()
            self._ensure_hostkey()

    # --- system calls (never given the password on argv or in a log) ---
    @staticmethod
    def _run(argv, input=None):
        r = subprocess.run(argv, input=input, capture_output=True, text=True, timeout=30)
        return r.returncode, r.stdout

    def _real(self):
        return bool(self.dir)

    # --- credentials ---
    def _pwfile(self):
        return os.path.join(self.dir, "password")

    def _ensure_password(self):
        try:
            self._pw = open(self._pwfile()).read().strip() or None
        except OSError:
            self._pw = None
        if not self._pw:
            self._set_password(new_password())
        else:
            self._apply_password()

    def _set_password(self, pw):
        self._pw = pw
        if self.dir:
            tmp = self._pwfile() + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(pw + "\n")
            os.replace(tmp, self._pwfile())
            self._apply_password()

    def _apply_password(self):
        try:
            self.run(["chpasswd"], input="root:%s\n" % self._pw)  # stdin only: never argv
        except (OSError, subprocess.SubprocessError):
            pass

    def password(self):
        with self.lock:
            if self._pw is None:
                self._pw = new_password()
            return self._pw

    def rotate(self):
        with self.lock:
            self._set_password(new_password())
            return self._pw

    # --- host key ---
    def _keyfile(self):
        return os.path.join(self.dir, "host_ed25519")

    def _ensure_hostkey(self):
        if not os.path.exists(self._keyfile()):
            try:
                self.run(["dropbearkey", "-t", "ed25519", "-f", self._keyfile()])
            except (OSError, subprocess.SubprocessError):
                pass

    def fingerprint(self):
        if self._fp or not self.dir:
            return self._fp or "-"
        try:
            rc, out = self.run(["dropbearkey", "-y", "-f", self._keyfile()])
        except (OSError, subprocess.SubprocessError):
            return "-"
        m = re.search(r"Fingerprint:\s*(\S+)", out or "")
        self._fp = m.group(1) if m else None
        return self._fp or "-"

    # --- listener ---
    def wanted(self):
        out = []
        for kind in ("usb", "wifi"):
            if self.store.get("dev.ssh." + kind):
                a = self.addr(self.ifaces[kind])
                if a:
                    out.append((kind, a))
        return out

    def _sync_keys(self):
        d = os.path.join(self.run_dir, "keys")
        os.makedirs(d, mode=0o700, exist_ok=True)
        data = ""
        for src in tuple(self.keys_src) + (os.path.join(self.dir, "authorized_keys"),):
            try:
                data += open(src).read().rstrip("\n") + "\n"
            except OSError:
                pass
        fd = os.open(os.path.join(d, "authorized_keys"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(data)

    def reconcile(self, force=False):
        """Make the listener match the settings and the current addresses. True when something was (re)started or stopped."""
        with self.lock:
            want = self.wanted()
            if want == self.bound and not force:
                return False
            if not self._real():
                self.bound, self.ok = want, bool(want)
                return True
            os.makedirs(self.run_dir, mode=0o755, exist_ok=True)
            if want:
                self._sync_keys()
                with open(os.path.join(self.run_dir, "env"), "w") as f:
                    f.write("ETERNALOS_SSH_BIND=%s\nETERNALOS_SSH_KEY=%s\n" % (" ".join("-p %s:%d" % (a, self.port) for _, a in want), self._keyfile()))
                rc, _ = self.run(["systemctl", "restart", "eternalos-ssh.service"])
            else:
                rc, _ = self.run(["systemctl", "stop", "eternalos-ssh.service"])
            self.ok = rc == 0 and bool(want)
            if rc == 0:
                self.bound = want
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
            bound = dict(self.bound)
            usb, wifi = self.addr(self.ifaces["usb"]), self.addr(self.ifaces["wifi"])
            parts = [a for a in (usb, wifi) if a] or ["-"]  # USB first, then Wi-Fi
            return {"running": self.ok,
                    "usb": {"enabled": bool(self.store.get("dev.ssh.usb")), "address": usb, "listening": "usb" in bound},
                    "wifi": {"enabled": bool(self.store.get("dev.ssh.wifi")), "address": wifi, "listening": "wifi" in bound},
                    "addresses": ", ".join(parts), "port": self.port, "user": "root", "fingerprint": self.fingerprint(),
                    "keys": os.path.exists(os.path.join(self.dir, "authorized_keys")) if self.dir else False}
