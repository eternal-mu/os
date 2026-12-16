"""Problem reports, software licences and version information for Settings."""
import json
import os
import subprocess
import tarfile
import time


# short notices; the full texts ship with each package under /usr/share/doc
LICENCES = [
    {"name": "Azahar", "licence": "GPL-2.0-or-later", "note": "3DS emulator, with EternalOS patches (source offered)"},
    {"name": "Linux kernel", "licence": "GPL-2.0-only"},
    {"name": "Debian userland", "licence": "various, see /usr/share/doc/*/copyright"},
    {"name": "NetworkManager", "licence": "GPL-2.0-or-later"},
    {"name": "cage / sway / wlroots", "licence": "MIT"},
    {"name": "Python", "licence": "PSF-2.0"},
    {"name": "melonDS", "licence": "GPL-3.0-only", "note": "DS and DSi emulator, with EternalOS patches (source offered)"},
    {"name": "rcheevos", "licence": "MIT", "note": "RetroAchievements client library, built into the DS and DSi emulator"},
    {"name": "BlocksDS, libnds", "licence": "zlib and others", "note": "used by the DS and DSi settings applets"},
    {"name": "Lucide icons", "licence": "ISC and MIT"},
    {"name": "Inter and Outfit", "licence": "OFL-1.1"},
    {"name": "libctru, citro2d, citro3d", "licence": "zlib", "note": "used by the settings app"},
    {"name": "EternalOS (sysbridge, OTA, settings app)", "licence": "see the project's LICENSE"},
]


MELONDS_LOG = "/storage/eternalos/log/melonds.log"  # where eternalos-mode redirects melonDS's output (modes/common/runtime.py)


def report_files(home):
    """(path, name in the bundle) for the report: the 3DS emulator's logs under `home`, and melonDS's."""
    return [(home + "/log/azahar_log.txt", "azahar_log.txt"), (home + "/log/azahar_log.txt.old", "azahar_log.old.txt"),
            (MELONDS_LOG, "melonds_log.txt")]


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
