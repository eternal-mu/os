"""Commands for the settings app's pages that are not plain stored settings: RetroAchievements sign-in, the problem report
bundle, About. Backends are injectable so tests touch no real system."""
import json
import os
import secrets
import subprocess
import tarfile
import time

from backends import WifiError

# short notices; the full texts ship with each package under /usr/share/doc
LICENCES = [
    {"name": "Azahar", "licence": "GPL-2.0-or-later", "note": "3DS emulator, with ds-os patches (source offered)"},
    {"name": "Linux kernel", "licence": "GPL-2.0-only"},
    {"name": "Debian userland", "licence": "various, see /usr/share/doc/*/copyright"},
    {"name": "NetworkManager", "licence": "GPL-2.0-or-later"},
    {"name": "cage / sway / wlroots", "licence": "MIT"},
    {"name": "Python", "licence": "PSF-2.0"},
    {"name": "Lucide icons", "licence": "ISC and MIT"},
    {"name": "Inter and Outfit", "licence": "OFL-1.1"},
    {"name": "libctru, citro2d, citro3d", "licence": "zlib", "note": "used by the settings app"},
    {"name": "ds-os (sysbridge, OTA, settings app)", "licence": "see the project's LICENSE"},
]


class RA:
    """RetroAchievements sign-in. Keeps only {user, token} in a 0600 file next to the settings; the password goes to the backend
    once and is never stored or logged. `backend` is the part that talks to retroachievements.org: Azahar has no RA hooks yet, so the
    default StubRA hands out a local token and says so (backend 'stub')."""

    def __init__(self, path=None, backend=None):
        self.path, self.backend = path, backend or StubRA()

    def _load(self):
        try:
            return json.load(open(self.path)) if self.path else getattr(self, "_mem", {})
        except (OSError, ValueError):
            return {}

    def _save(self, doc):
        if not self.path:
            self._mem = doc
            return
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(doc, f)
        os.replace(tmp, self.path)

    def status(self):
        d = self._load()
        return {"signed_in": bool(d.get("token")), "user": d.get("user", ""), "backend": self.backend.name}

    def login(self, user, password):
        if not isinstance(user, str) or not isinstance(password, str) or not 0 < len(user) < 64 or not 0 < len(password) < 256:
            raise WifiError("bad_value")
        token = self.backend.login(user, password)  # password leaves our hands here
        self._save({"user": user, "token": token})
        return self.status()

    def logout(self):
        self._save({})
        return self.status()

    def token(self):
        """For the emulator side only (never sent over the socket)."""
        return self._load().get("token", "")


class StubRA:
    name = "stub"

    def login(self, user, password):
        return "stub-" + secrets.token_hex(16)


def collect_report(out_dir, files, now=None, extra=None):
    """Tar the given log files (path -> arcname) into out_dir. Only paths in `files` go in: callers list logs, never user data.
    Missing files are skipped. Returns {path, bytes, files}."""
    os.makedirs(out_dir, exist_ok=True)
    name = "eternalos-report-%s.tar.gz" % time.strftime("%Y%m%d-%H%M%S", time.gmtime((now or time.time)()))
    path = os.path.join(out_dir, name)
    added = []
    with tarfile.open(path, "w:gz") as t:
        for src, arc in files:
            if os.path.isfile(src):
                t.add(src, arcname=arc)
                added.append(arc)
        for arc, text in (extra or {}).items():
            import io
            b = text.encode()
            ti = tarfile.TarInfo(arc)
            ti.size = len(b)
            ti.mtime = int(time.time())
            t.addfile(ti, io.BytesIO(b))
            added.append(arc)
    os.chmod(path, 0o644)
    return {"path": path, "bytes": os.path.getsize(path), "files": added}


def journal(unit, run=subprocess.run, lines=2000):
    try:
        return run(["journalctl", "-u", unit, "-n", str(lines), "--no-pager"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def read_version(path="/etc/eternalos/ota.json"):
    try:
        return json.load(open(path)).get("release", {})
    except (OSError, ValueError):
        return {}
