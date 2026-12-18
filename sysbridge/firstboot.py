#!/usr/bin/env python3
"""First boot (docs/firstboot.md): which screen a boot shows, the user's system-files check, the wizard's settings writes, the
install of the user's files and the "this boot is good" rule. No UI here: the fullscreen client (firstboot/) and the settings
app are plain sysbridge clients (`firstboot.*` commands). Nothing in this file names, hashes or ships a Nintendo file: the
checks are on layout, size and container headers only.

User files live in a folder tree ("roots", default /data/eternalos/system, the card's `eternalos/system/`):
  sysdata/aes_keys.txt  firmware/*.cia  [nand/ sdmc/]        3DS mode (required)
  ds/bios7.bin bios9.bin firmware.bin                         DS mode (optional)
  dsi/bios7.bin bios9.bin firmware.bin nand.bin               DSi mode (optional)
CLI (for the session script): `firstboot.py phase|home-app|region-value|prepare|install`."""
import ctypes
import fcntl
import json
import os
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.path.join(_HERE, "..", "modes", "common"), "/opt/eternalos/modes/common"):
    if os.path.isdir(_d) and _d not in sys.path:
        sys.path.append(_d)
import safeio  # noqa: E402
import crashwatch  # noqa: E402  (failures become crash reports: docs/crash-reports.md)
import guestcfg  # noqa: E402  (modes/common/guestcfg.py: the homes' own settings files, docs/native-onboarding.md)
import homes  # noqa: E402  (modes/common/homes.py: the one list of which home needs which files)

STATE_SCHEMA = 1
STORAGE = "/storage/eternalos"  # the exFAT games partition (label ETERNALOS): the folders below are the contract with the Connect site
DEFAULT_ROOTS = [STORAGE + "/system"]  # <root>/3ds, <root>/ds, <root>/dsi
DEFAULT_DEST = "/home/kiosk/.local/share/azahar-emu"
DEFAULT_NAND = DEFAULT_DEST + "/nand"
DEFAULT_STATE = "/var/lib/eternalos/firstboot.json"
INSTALL_MARKER = ".firstboot-installed"
SCRATCH_PREFIX = ".firstboot-tmp-"
TRANSFER_PREFIXES = (".eternalos-install-", ".eternalos-upload-")
MELONDS = "/opt/melonds/melonDS"
ONBOARD_HOMES = ("3ds", "ds", "dsi")  # homes with a native first-run; 3DS apps and TWiLight Menu++ have none
TOOLS = "/opt/eternalos/tools"

# Azahar's SystemLanguage ids (the 3DS config block). `native` is what the wizard shows; `name` is what is stored/sent.
LANGUAGES = [{"id": i, "name": n, "english": e} for i, n, e in [
    (1, "English", "English"), (2, "Français", "French"), (3, "Deutsch", "German"), (5, "Español", "Spanish"), (4, "Italiano", "Italian"),
    (8, "Nederlands", "Dutch"), (9, "Português", "Portuguese"), (10, "Русский", "Russian"), (0, "日本語", "Japanese"), (7, "한국어", "Korean"),
    (6, "简体中文", "Chinese (Simplified)"), (11, "繁體中文", "Chinese (Traditional)")]]

ZONES = [{"zone": z, "city": c, "label": l} for z, c, l in [
    ("America/Chicago", "Chicago", "UTC-6 · Central Time"), ("America/New_York", "New York", "UTC-5 · Eastern Time"),
    ("America/Denver", "Denver", "UTC-7 · Mountain Time"), ("America/Los_Angeles", "Los Angeles", "UTC-8 · Pacific Time"),
    ("America/Sao_Paulo", "São Paulo", "UTC-3 · Brasília"), ("UTC", "UTC", "UTC+0 · Universal"), ("Europe/London", "London", "UTC+0 · Greenwich"),
    ("Europe/Paris", "Paris", "UTC+1 · Central Europe"), ("Europe/Berlin", "Berlin", "UTC+1 · Central Europe"), ("Europe/Athens", "Athens", "UTC+2 · Eastern Europe"),
    ("Europe/Moscow", "Moscow", "UTC+3 · Moscow"), ("Asia/Kolkata", "Mumbai", "UTC+5:30 · India"), ("Asia/Shanghai", "Shanghai", "UTC+8 · China"),
    ("Asia/Tokyo", "Tokyo", "UTC+9 · Japan"), ("Asia/Seoul", "Seoul", "UTC+9 · Korea"), ("Australia/Sydney", "Sydney", "UTC+10 · Eastern Australia"),
    ("Pacific/Auckland", "Auckland", "UTC+12 · New Zealand")]]

# Per region: HOME Menu title id (00040030/<id>), Azahar's region_value (settings.h: 0 JPN 1 USA 2 EUR 3 AUS 4 CHN 5 KOR 6 TWN; EUR HOME serves AUS too),
# and the SystemLanguage ids it can show (azahar-src src/core/hle/service/cfg/cfg.cpp AdjustLanguageInfoBlock `region_languages`, ids from cfg.h SystemLanguage).
# A language outside its region's list is stored but never shown, and a region that differs from the installed HOME crashes Azahar (docs/firstboot.md).
REGIONS = {"jpn": ("00008202", 0, (0,)), "usa": ("00008f02", 1, (1, 2, 5, 9)), "eur": ("00009802", 2, (1, 2, 3, 4, 5, 8, 9, 10)),
           "chn": ("0000a102", 4, (6,)), "kor": ("0000a902", 5, (7,)), "twn": ("0000b102", 6, (11,))}
HOME_IDS = tuple(r[0] for r in REGIONS.values())  # JPN USA EUR CHN KOR TWN
DEFAULT_REGION = "usa"  # no HOME Menu installed yet (wizard before install): the image's long-standing pin


DS_LANGUAGE = {0: "ja", 1: "en", 2: "fr", 3: "de", 4: "it", 5: "es"}  # the 3DS language ids the DS and DSi can also show -> the `user.language` choices


def region_language_ids(region):
    return list(REGIONS[region][2])


def region_value(region):
    """Azahar's region_value for a region name."""
    return REGIONS[region][1]


def home_region(nand):
    """Region name of the installed HOME Menu (from its title id), or None."""
    app = home_app(nand)
    if app is None:
        return None
    parts = app.split(os.sep)
    tid = parts[-3].lower() if len(parts) >= 3 else ""
    return next((r for r, v in REGIONS.items() if v[0] == tid), None)


TREE = ["system/3ds", "system/ds", "system/dsi", "games/3ds", "games/ds", "games/dsi", "saves", "updates", "screenshots", "reports", "art", "music"]
ZONE_URLS = ["https://ipapi.co/timezone", "https://worldtimeapi.org/api/ip"]
_ZONE_RE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+){0,2}$")
_KEY_LINE = re.compile(r"^[A-Za-z0-9_\-]+\s*=\s*[0-9A-Fa-f]{16,}\s*$")
MIB = 1024 * 1024

# (id, mode, label, required)
# No file is required on its own: setup needs at least one complete home (any of 3DS, DS, DSi).
ITEMS = [("3ds.home", "3ds", "HOME Menu data", False), ("3ds.keys", "3ds", "Console keys", False), ("ds.files", "ds", "DS BIOS and firmware", False),
         ("dsi.files", "dsi", "DSi BIOS and firmware", False), ("dsi.nand", "dsi", "DSi NAND image", False)]
MODES = {"3ds": ["3ds.home", "3ds.keys"], "ds": ["ds.files"], "dsi": ["dsi.files", "dsi.nand"]}
OTHER_HOME, OTHER_ITEM = "other", "other.mlc"   # not in ITEMS: scan() adds it when the Other home is listed (its files are a whole mlc01 folder, checked by homes.missing)


# ---- the card volume ----
def storage_ok(path, need_mount=True):
    """The user-facing volume is usable: an existing, writable directory that (by default) is a mount point. A new card whose
    games partition is not grown or formatted yet is not: nothing may be written to the system partition in its place."""
    if not isinstance(path, str) or not path or not os.path.isdir(path):
        return False
    return os.access(path, os.W_OK) and (not need_mount or os.path.ismount(path))


def ensure_tree(path, need_mount=True):
    """Create the user folders (TREE) on the volume if missing. Never creates the volume's own directory; True when the tree is there."""
    if not storage_ok(path, need_mount):
        return False
    try:
        for d in TREE:
            os.makedirs(os.path.join(path, d), exist_ok=True)
    except OSError:
        return False
    return True


# ---- the files check ----
def _plain(root, rel):
    """Path of a regular file under root, or None. Symlinks (at any level) are never followed: a card can hold anything."""
    if not isinstance(root, str) or not root:
        return None
    p = root
    for part in rel.split("/"):
        p = os.path.join(p, part)
        if os.path.islink(p):
            return None
    return p if os.path.isfile(p) else None


def _size_ok(root, rel, sizes=None, lo=None, hi=None):
    p = _plain(root, rel)
    if p is None:
        return False
    n = os.path.getsize(p)
    return n in sizes if sizes else lo <= n <= hi


def valid_cias(roots):
    """Package files in firmware/: a regular file whose header word is 0x2020 and that is not cut off."""
    out = []
    for r in roots:
        d = os.path.join(r, "3ds", "firmware") if isinstance(r, str) and r else None
        if not d or os.path.islink(d) or not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            p = _plain(r, "3ds/firmware/" + n)
            if p and n.lower().endswith(".cia") and os.path.getsize(p) >= 64 * 1024:
                try:
                    with open(p, "rb") as f:
                        if struct.unpack("<I", f.read(4))[0] == 0x2020:
                            out.append(p)
                except (OSError, struct.error):
                    pass
    return out


def _keys_ok(root):
    p = _plain(root, "3ds/sysdata/aes_keys.txt")
    if p is None or not 64 <= os.path.getsize(p) <= 256 * 1024:
        return False
    try:
        with open(p, errors="replace") as f:
            lines = [l.strip() for l in f.read().splitlines() if l.strip() and not l.strip().startswith("#")]
    except OSError:
        return False
    return len(lines) >= 4 and all(_KEY_LINE.match(l) for l in lines)


def _item_found(item, roots, modes=None):
    if item in ("ds.files", "dsi.files", "dsi.nand"):
        home = item.split(".")[0]
        miss = homes.missing(home, modes or homes.load_modes(), roots)
        return ("nand" not in miss) if item == "dsi.nand" else not [m for m in miss if m != "nand"]
    for r in roots:
        if item == "3ds.keys" and _keys_ok(r):
            return True
    return item == "3ds.home" and bool(valid_cias(roots))


def scan(roots, modes=None):
    """{ready, items:[{id,mode,label,required,found}], modes:{3ds|ds|dsi|hb:{ok}}, homes:[...]}. `ready`: at least one home is complete.
    Never raises; odd roots count as empty."""
    roots = [r for r in (roots or []) if isinstance(r, str) and r]
    modes = modes or homes.load_modes()
    items = [{"id": i, "mode": m, "label": l, "required": req, "found": _item_found(i, roots, modes)} for i, m, l, req in ITEMS]
    ok = {i["id"]: i["found"] for i in items}
    three = [r for r, i in (("home", "3ds.home"), ("keys", "3ds.keys")) if not ok[i]]
    hs = homes.status(modes, roots, three)
    w = next((h for h in hs if h["id"] == OTHER_HOME), None)     # Connect's Other step: there only where the device offers the home (modes.json `requires`: other-home), never on the RG DS
    if w is not None:
        items.append({"id": OTHER_ITEM, "mode": OTHER_HOME, "label": "Other system files", "required": False, "found": w["enabled"]})
    return {"ready": homes.ready(hs, modes), "items": items, "homes": hs,
            "modes": {h["id"]: {"ok": h["enabled"], "missing": h["missing"]} for h in hs}}


SETUP_FILE = "setup.json"   # <system root>/setup.json: `{"start_home": "<home id>"}`, written by Connect's install flow or by hand (docs/firstboot.md)
SETUP_MAX = 64 * 1024
CARD_WIFI_TRIES = 30   # NetworkManager may not be up when the first boot starts: the card Wi-Fi is tried again (poll, every 10 s) this many times


def _setup_file(roots):
    """(path, object) of the card's setup file: the first root that has a regular, non-symlink `setup.json` holding a JSON object, else (None, {})."""
    for r in roots or []:
        if not isinstance(r, str) or not r:
            continue
        p = os.path.join(r, SETUP_FILE)
        try:
            if os.path.islink(p) or not os.path.isfile(p) or os.path.getsize(p) > SETUP_MAX:
                continue
            with open(p, "rb") as f:
                d = json.loads(f.read(SETUP_MAX + 1).decode("utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            return p, d
    return None, {}


def read_setup(roots):
    """The card's setup file: the first root that has a regular, non-symlink `setup.json` holding a JSON object. {} for anything else
    (missing, unreadable, huge, not an object): a bad file is never fatal and never changes anything."""
    return _setup_file(roots)[1]


def card_language(setup, region):
    """`language` from the setup file: a system-language id (an int, zero is Japanese) the installed HOME's region can show; with no HOME installed
    yet, any id the wizard knows. None for anything else: the home's own first-run asks."""
    v = setup.get("language") if isinstance(setup, dict) else None
    if type(v) is not int:
        return None
    ok = set(region_language_ids(region)) if region in REGIONS else {l["id"] for l in LANGUAGES}
    return v if v in ok else None


def _text_ok(s):
    return isinstance(s, str) and not any(ord(c) < 32 or ord(c) == 127 for c in s)


def card_wifi(setup):
    """`wifi` from the setup file -> {"ssid", "security", "psk", "hidden"}, or None (missing, bad, or already applied and scrubbed).
    No `psk` or an empty one is an open network; a password is 8-63 characters or 64 hex digits (WPA2)."""
    w = setup.get("wifi") if isinstance(setup, dict) else None
    if not isinstance(w, dict) or w.get("applied") is True:
        return None
    ssid, psk = w.get("ssid"), w.get("psk", "")
    if not _text_ok(ssid) or not 1 <= len(ssid.encode("utf-8")) <= 32 or not _text_ok(psk):
        return None
    if psk and not (8 <= len(psk) <= 63 or (len(psk) == 64 and re.fullmatch(r"[0-9A-Fa-f]{64}", psk))):
        return None
    return {"ssid": ssid, "security": "wpa2" if psk else "open", "psk": psk, "hidden": w.get("hidden") is True}


def _scrub_setup(path):
    """Rewrite the setup file without the Wi-Fi password and with `wifi.applied` true: a temp file beside it, fsync, rename, fsync the folder.
    The old file stays whole until the rename; any failure leaves it as it was and raises OSError."""
    with open(path, "rb") as f:
        d = json.loads(f.read(SETUP_MAX + 1).decode("utf-8"))
    w = d.get("wifi") if isinstance(d, dict) else None
    if not isinstance(w, dict):
        raise OSError("no wifi in the setup file")
    d["wifi"] = dict({k: w[k] for k in ("ssid", "hidden") if k in w}, applied=True)
    tmp = os.path.join(os.path.dirname(path), ".setup.json.eternalos-tmp")
    try:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        with os.fdopen(fd, "wb") as f:
            f.write(json.dumps(d).encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except (OSError, ValueError, TypeError):
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise OSError("setup file not rewritten")
    try:
        dfd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


# ---- which screen ----
def phase(done, installed, ready, three_ds=None):
    """ready: some home is complete. three_ds: the 3DS files are complete (None = same as ready): they get installed first.
    A DS/DSi-only card goes straight to "home" (the session starts that home); the 3DS install happens once its files arrive.
    There is no EternalOS setup screen: the start home's own first-run is the onboarding (docs/native-onboarding.md). `done` is kept for callers."""
    if installed:
        return "home"
    if (ready if three_ds is None else three_ds):
        return "install"
    return "home" if ready else "missing"


def home_app(nand):
    """Path of the installed HOME Menu's content, any region (title 00040030/<region id>), or None."""
    if not isinstance(nand, str) or not os.path.isdir(nand):
        return None
    try:
        for idd in sorted(os.listdir(nand)):
            t = os.path.join(nand, idd, "title", "00040030")
            if not os.path.isdir(t):
                continue
            for tid in sorted(os.listdir(t)):
                if tid.lower() not in HOME_IDS:
                    continue
                c = os.path.join(t, tid, "content")
                for n in sorted(os.listdir(c)) if os.path.isdir(c) else []:
                    if n.endswith(".app") and os.path.isfile(os.path.join(c, n)):
                        return os.path.join(c, n)
    except OSError:
        pass
    return None


# ---- zone and language ----
def zone_ok(z, zoneinfo="/usr/share/zoneinfo"):
    return isinstance(z, str) and bool(_ZONE_RE.match(z)) and (z in {q["zone"] for q in ZONES} or os.path.isfile(os.path.join(zoneinfo, z)))


def _readb(path):
    with open(path, "rb") as f:
        return f.read(1 << 20)  # the largest file read here is a 512 KB firmware


def zone_offset(z, now=None):
    """The zone's UTC offset in seconds now, or None."""
    try:
        import datetime
        import zoneinfo
        t = datetime.datetime.fromtimestamp(now if now is not None else time.time(), zoneinfo.ZoneInfo(z))
        return int(t.utcoffset().total_seconds())
    except Exception:  # noqa: BLE001  (no tzdata, a bad name: no offset)
        return None


def zone_from_offset(s):
    """A fixed-offset zone for an entered local time that is `s` seconds from UTC: whole hours, Etc/GMT signs inverted (POSIX). None past +-14 h."""
    if not isinstance(s, int) or isinstance(s, bool):
        return None
    h = int(round(s / 3600))
    if not -12 <= h <= 14:
        return None
    return "UTC" if h == 0 else "Etc/GMT%+d" % -h


def _fetch(url):
    import urllib.request
    return urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "EternalOS"}), timeout=4).read(4096).decode("utf-8", "replace")


def detect_zone(fetch=_fetch, urls=None):
    """The time zone for this network's public address (one request, no account, nothing sent but the request itself), or None."""
    for u in urls or ZONE_URLS:
        try:
            body = fetch(u).strip()
            try:
                d = json.loads(body)
                body = str(d.get("timezone", "")) if isinstance(d, dict) else ""
            except ValueError:
                pass
            if zone_ok(body):
                return body
        except Exception:  # noqa: BLE001  (offline, blocked, odd answer: all mean "ask the user")
            continue
    return None


# ---- install ----
def _walk_copy(src, dst):
    """Copy regular files only (no symlinks, no special files); merges into dst."""
    n = 0
    for base, dirs, files in os.walk(src, followlinks=False):
        dirs[:] = [d for d in dirs if not d.casefold().startswith(TRANSFER_PREFIXES) and not os.path.islink(os.path.join(base, d))]
        target_dir = os.path.join(dst, os.path.relpath(base, src))
        os.makedirs(target_dir, exist_ok=True)
        for f in files:
            if f.casefold().startswith(TRANSFER_PREFIXES):
                continue
            p = os.path.join(base, f)
            if os.path.isfile(p) and not os.path.islink(p):
                fd, tmp = tempfile.mkstemp(prefix=".firstboot-copy-", dir=target_dir)
                os.close(fd)
                try:
                    shutil.copyfile(p, tmp)
                    os.replace(tmp, os.path.join(target_dir, f))
                except OSError:
                    os.unlink(tmp)
                    raise
                n += 1
    return n


def _run(cmd, **kw):
    return subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, **kw).returncode


def _parent_owner(dest):
    p = dest
    while p and not os.path.exists(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    st = os.stat(p)
    return (st.st_uid, st.st_gid)


def _give(dest, owner, chown):
    """sysbridge is root, Azahar is the kiosk user: hand what was written to the owner of dest's nearest existing parent (or `owner`)."""
    owner = owner or _parent_owner(dest)
    for base, dirs, files in os.walk(dest, followlinks=False):
        for n in [""] + dirs + files:
            chown(os.path.join(base, n) if n else base, owner[0], owner[1])


def _install_marked(dest):
    try:
        st = os.stat(os.path.join(dest, INSTALL_MARKER), follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISREG(st.st_mode) and st.st_size == 0


def _sync_install(dirfd):
    # The copy and CIA tools have closed their files. Check writeback on the destination filesystem before marking done.
    if ctypes.CDLL(None, use_errno=True).syncfs(dirfd) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def install(roots, dest, run=_run, tools=TOOLS, progress=None, python="python3", owner=None, chown=os.lchown):
    """Copy the 3DS files and install the firmware packages. The marker commits the install after all writes succeed."""
    P = progress or (lambda pct, label: None)
    if not scan(roots)["modes"]["3ds"]["ok"]:
        return {"state": "failed", "error": "files_missing"}
    roots = [r for r in roots if isinstance(r, str) and r]
    owner = owner or _parent_owner(dest)
    os.makedirs(dest, exist_ok=True)
    dirfd = os.open(dest, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        # Serialize the CLI and sysbridge installers, including scratch cleanup.
        fcntl.flock(dirfd, fcntl.LOCK_EX)
        if _install_marked(dest):
            os.unlink(INSTALL_MARKER, dir_fd=dirfd)
            os.fsync(dirfd)
        with os.scandir(dirfd) as entries:
            for entry in entries:
                if entry.name.startswith(SCRATCH_PREFIX) and entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.name, dir_fd=dirfd)
        return _install_files(roots, dest, dirfd, run, tools, P, python, owner, chown)
    finally:
        os.close(dirfd)


def _install_files(roots, dest, dirfd, run, tools, P, python, owner, chown):
    P(2, "Copying")
    for r in roots:
        for d in ("sysdata", "nand", "sdmc"):
            s = os.path.join(r, "3ds", d)
            if os.path.isdir(s) and not os.path.islink(s):
                _walk_copy(s, os.path.join(dest, d))
    keys, nand = os.path.join(dest, "sysdata", "aes_keys.txt"), os.path.join(dest, "nand")
    if not os.path.isfile(keys):  # keys came from a root that had no sysdata copy path (cannot happen after scan); fail safe
        return {"state": "failed", "error": "files_missing"}
    os.makedirs(nand, exist_ok=True)
    cias, done = valid_cias(roots), []
    with tempfile.TemporaryDirectory(prefix=SCRATCH_PREFIX, dir=dest) as tmp:
        for k, c in enumerate(cias):
            out = os.path.join(tmp, "%03d.cia" % k)
            P(10 + 70 * k // len(cias), "Preparing %d of %d" % (k + 1, len(cias)))
            if run([python, os.path.join(tools, "decrypt_cia.py"), keys, c, out]) != 0:
                return {"state": "failed", "error": "step_failed"}
            done.append(out)
        P(85, "Installing")
        if run([python, os.path.join(tools, "install_cias.py"), nand] + done) != 0:
            return {"state": "failed", "error": "step_failed"}
    _give(dest, owner, chown)
    _sync_install(dirfd)
    marker = os.open(INSTALL_MARKER, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644, dir_fd=dirfd)
    try:
        os.fsync(marker)
        os.fsync(dirfd)
    except OSError:
        os.unlink(INSTALL_MARKER, dir_fd=dirfd)
        raise
    finally:
        os.close(marker)
    P(100, "Done")
    return {"state": "done"}


# ---- state ----
class FirstBoot:
    def __init__(self, state_path, store=None, roots=None, nand=DEFAULT_NAND, on_zone=None, storage=STORAGE, need_mount=True, dest=None):
        self.path, self.store, self.roots, self.nand, self.on_zone = state_path, store, list(roots or DEFAULT_ROOTS), nand, on_zone
        self.storage, self.need_mount = storage, need_mount
        self.dest = dest or (os.path.dirname(os.path.abspath(nand)) if nand else DEFAULT_DEST)
        self.progress, self.result = None, None  # install(): {"pct","label"} while running, then its result, for firstboot.status
        self._lock = threading.Lock()
        # native onboarding (docs/native-onboarding.md): hooks sysbridge fills in (the clock, Wi-Fi) and the DSi NAND tool
        self.on_clock, self.on_wifi, self.nand_cli = None, None, self._nand_cli
        self.melonds, self.log = MELONDS, (lambda m: print(m, file=sys.stderr))
        # root writes into the session user's tree (the homes' work copies): what it creates or replaces there is handed to the tree's owner, never left root's
        self.owner, self.chown, self.fchown = None, os.lchown, os.fchown   # owner: (uid, gid) or None = the owner of the nearest existing folder above the file
        self.wifi_put, self.wifi_drop, self._card_tries = None, None, 0  # sysbridge's Wi-Fi slot 1: wifi_put(ssid, security, psk, hidden) / wifi_drop()

    def _load(self):
        try:
            with open(self.path) as f:
                d = json.load(f)
            if isinstance(d, dict) and d.get("schema") == STATE_SCHEMA:
                return d
        except (OSError, ValueError):
            pass
        return {"schema": STATE_SCHEMA, "done": False, "language_pending": None}  # unreadable or newer: show the wizard, never crash

    def _save(self, d):
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w") as f:
                json.dump(d, f)
            os.replace(tmp, self.path)
        except BaseException:      # a full card: no half file left to eat the space that remains
            try: os.unlink(tmp)
            except OSError: pass
            raise

    def storage_ready(self):
        return storage_ok(self.storage, self.need_mount)

    def prepare(self):
        """First boot: make the card folders the user copies into (a card reader, or Connect)."""
        return ensure_tree(self.storage, self.need_mount)

    def files(self):
        r = scan(self.roots)
        r["storage"] = self.storage_ready()
        if r["storage"]:
            self.prepare()  # the card folders exist whenever the volume does (a card grown after first power-on gets them too)
        return r

    def homes(self):
        """{ready, homes:[{id,label,enabled,missing}]}: `homes.status`. Read from disk every call; never raises."""
        r = scan(self.roots)
        return {"ready": r["ready"], "homes": r["homes"]}

    def card_start_home(self):
        """The home the card's setup file names, when it is an enabled home; else None."""
        v = read_setup(self.roots).get("start_home")
        return v if isinstance(v, str) and any(h["id"] == v and h["enabled"] for h in self.homes()["homes"]) else None

    # ---- card setup: the language and Wi-Fi Connect wrote into setup.json (docs/firstboot.md) ----
    def card_status(self):
        """Which of the card's language and Wi-Fi answers are in place (so the device need not ask for them)."""
        d, setup = self._load(), read_setup(self.roots)
        w = setup.get("wifi")
        return {"language": d.get("card_language") is not None, "wifi": bool(d.get("card_wifi")) or (isinstance(w, dict) and w.get("applied") is True)}

    def card_wifi_pending(self):
        return self.wifi_put is not None and self._card_tries < CARD_WIFI_TRIES and card_wifi(read_setup(self.roots)) is not None

    def apply_card_setup(self):
        with self._lock:
            return self._apply_card_setup()

    def _apply_card_setup(self):
        """Once each: the card's `language` goes where the on-device choice would (the settings key the DS and DSi homes follow, and the 3DS home
        at its next start), and its `wifi` becomes Wi-Fi slot 1 and then leaves the card: the password is rewritten out of setup.json. A missing or
        bad field, or any failure, changes nothing: the home's own first-run asks. Never raises."""
        try:
            path, setup = _setup_file(self.roots)
            d = self._load()
            dirty = False
            lang = card_language(setup, home_region(self.nand))
            if lang is not None and d.get("card_language") != lang:
                if lang in DS_LANGUAGE and self.store is not None:
                    self.store.set("user.language", DS_LANGUAGE[lang])
                d["language_pending"], d["card_language"] = lang, lang
                dirty = True
            w = card_wifi(setup)
            if w is not None and d.get("card_wifi"):          # applied before, and the file came back with its password: take it out again
                try:
                    _scrub_setup(path)
                except OSError:
                    pass
            elif w is not None and path is not None and self.wifi_put is not None and self._card_tries < CARD_WIFI_TRIES:
                self._card_tries += 1
                try:
                    self.wifi_put(w["ssid"], w["security"], w["psk"], w["hidden"])
                except Exception as e:  # noqa: BLE001  (NetworkManager not up yet: tried again; the message may carry the password, so only the type is logged)
                    self.log("firstboot: card Wi-Fi not applied yet (%s)" % type(e).__name__)
                else:
                    try:
                        _scrub_setup(path)
                    except OSError:
                        self._card_tries = CARD_WIFI_TRIES  # a card that cannot be written will not get better: stop, and the home asks
                        self._hook(self.wifi_drop)
                        self.log("firstboot: card Wi-Fi taken back, setup.json could not be rewritten")
                    else:
                        d["card_wifi"] = True
                        dirty = True
            if dirty:
                self._save(d)
        except Exception as e:  # noqa: BLE001  (a bad card never stops a boot)
            self.log("firstboot: card setup skipped (%s)" % type(e).__name__)
        return self.card_status()

    def seed_start_home(self):
        """Once: save the card's `start_home` to `session.mode` (the settings apps' System row), so the first boot goes straight to that home.
        Never applied again after it took effect (the user's own changes and later files never move it); a key naming a home that is still
        off waits until that home is on. `firstboot.seed_start` (eternalos-mode --boot calls it before reading the mode)."""
        if self.store is None:
            return {"applied": False, "mode": None}
        with self._lock:
            self._apply_card_setup()
            d = self._load()
            v = None if d.get("start_home_applied") else self.card_start_home()
            if v is not None:
                self.store.set("session.mode", v)
                d["start_home_applied"] = True
                self._save(d)
            self._onboard_begin()
            return {"applied": v is not None, "mode": self.store.get("session.mode")}

    # ---- native onboarding (docs/native-onboarding.md) ----
    def _onboard_begin(self):
        """First boot, once a home is on: the home this boot starts in runs its own first-run. Recorded once; `reset` starts it over."""
        d = self._load()
        if d.get("onboard"):
            return
        on = [h["id"] for h in self.homes()["homes"] if h["enabled"]]
        mode = self.store.get("session.mode") if self.store is not None else None
        home = mode if mode in on else (on[0] if on else None)
        if home is None:
            return
        # a card that already finished EternalOS' old setup wizard (an existing device, a VM test image marked done) keeps its settings
        d["onboard"] = {"home": home, "state": "pending" if home in ONBOARD_HOMES and not d.get("done") else "none"}
        self._save(d)

    def onboard_status(self):
        o = self._load().get("onboard") or {}
        return {"home": o.get("home"), "state": o.get("state")}

    def _guest(self, home):
        """The work copy a home's onboarding writes, and the user's original it was made from (never written)."""
        if home == "3ds":
            return os.path.join(self.nand, "data", "0" * 32, "sysdata", "00010017", "00000000", "config"), None
        if home in ("ds", "dsi"):
            return os.path.join(self.storage, "state", home, "firmware.bin"), os.path.join(self.roots[0], home, "firmware.bin")
        raise ValueError("bad_value")

    def _nand_cli(self, cmd, d):
        """`melonDS --eternalos-dsi-nand twlcfg-get|twlcfg-put DIR` on the DSi NAND work copy (melonds/eternalos/dsi_launch.cpp). Only while melonDS is stopped."""
        r = subprocess.run([self.melonds, "--eternalos-dsi-nand", cmd, "--nand", os.path.join(self.storage, "state", "dsi", "nand.bin"),
                            "--bios7", os.path.join(self.roots[0], "dsi", "bios7i.bin"), d], capture_output=True, timeout=60)
        return r.returncode == 0

    def _write_work(self, path, data, original):
        if os.path.islink(path) or (original and os.path.exists(original) and os.path.realpath(path) == os.path.realpath(original)):
            raise OSError("the work copy is the user's own file")
        owner = self.tree_owner(path)   # Azahar and melonDS run as the session user: asked before the folders are made, while the tree above still says who that is
        safeio.makedirs_owned(os.path.dirname(path), owner, chown=self.chown)
        new = not os.path.exists(path)
        # a full card leaves no half file; a planted link at the temp name is never followed (SR-16); the file is the session user's, root-owned or not before
        safeio.write_atomic(path, data, mode=0o644 if new else None, owner=owner, chown=self.fchown)

    def tree_owner(self, path):
        """Who a root write at `path` is handed to: `self.owner`, else the owner of the nearest existing folder above it (None when that is root)."""
        return self.owner or safeio.tree_owner(path)

    def _twl(self, write=None):
        import tempfile
        with tempfile.TemporaryDirectory(prefix="eternalos-twl-") as d:
            if not self.nand_cli("twlcfg-get", d):
                raise OSError("twlcfg-get failed")
            names = ("TWLCFG0.dat", "TWLCFG1.dat")
            got = [_readb(os.path.join(d, n)) for n in names]
            if write is None:
                return got
            for n, b in zip(names, got):
                with open(os.path.join(d, n), "wb") as f:
                    f.write(write(b))
            if not self.nand_cli("twlcfg-put", d):
                raise OSError("twlcfg-put failed")

    def onboard_arm(self, home):
        """Before the start home starts: mark its work copy "setup not done" once, so it runs its own first-run. -> {"onboarding": bool}:
        True while that home's onboarding is under way (eternalos-mode then leaves the guest's settings alone: no melonDS override)."""
        if not isinstance(home, str) or not re.fullmatch(r"[a-z0-9]{1,16}", home):
            raise ValueError("bad_value")
        with self._lock:
            d = self._load()
            o = d.get("onboard") or {}
            if o.get("home") != home or o.get("state") not in ("pending", "armed"):
                return {"onboarding": False}
            if o["state"] == "armed":
                return {"onboarding": True}
            try:
                if home == "dsi":
                    self._twl(write=guestcfg.twl_invalidate)
                else:
                    path, orig = self._guest(home)
                    if home == "3ds":
                        data = guestcfg.cfg_mark_setup(_readb(path)) if os.path.isfile(path) else guestcfg.cfg_blank()
                    else:
                        data = guestcfg.fw_mark_unset(_readb(path))
                    self._write_work(path, data, orig)
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                self.log("firstboot: onboarding not armed for %s (%s); the home starts as it is" % (home, e))
                crashwatch.record_error("firstboot", "onboard_arm", home)
                return {"onboarding": False}
            o["state"] = "armed"
            d["onboard"] = o
            self._save(d)
            return {"onboarding": True}

    def _onboard_read(self, home):
        if home == "dsi":
            r = guestcfg.twl_read(*self._twl())
            path, _ = self._guest("dsi")
            try:
                r["wifi"] = guestcfg.fw_access_points(_readb(path))   # the DSi's Internet settings live in its firmware
            except (OSError, ValueError):
                pass
            return r
        path, _ = self._guest(home)
        b = _readb(path)
        return guestcfg.cfg_read(b) if home == "3ds" else guestcfg.fw_read(b)

    def onboard_sync(self, home):
        """After (or during) the start home's first-run: read what it wrote and push it to settings, the clock and Wi-Fi, once.
        -> {"synced": bool}. Not finished yet (setup still required, no valid block): nothing changes, ask again later."""
        with self._lock:
            d = self._load()
            o = d.get("onboard") or {}
            if o.get("home") != home or o.get("state") != "armed":
                return {"synced": False}
            try:
                r = self._onboard_read(home)
            except (OSError, ValueError, subprocess.SubprocessError):
                return {"synced": False}
            if not r["done"]:
                return {"synced": False}
            self._apply_onboarding(r, home, d)
            o["state"] = "done"
            d["onboard"] = o
            self._save(d)
            return {"synced": True, "language": r["language"], "zone": self.store.get("time.zone") if self.store is not None else None}

    def onboard_poll(self):
        """While the 3DS or DS home's first-run is under way: its file can be read while the emulator runs (Azahar's config savegame, melonDS'
        firmware copy are written whole), so the answers sync without waiting for a switch. DSi (inside the NAND) syncs at the stop only.
        -> True once there is nothing left to wait for."""
        self.apply_card_setup()
        wifi_left = self.card_wifi_pending()   # NetworkManager can come up after the first boot started: the card's Wi-Fi is tried again
        o = self.onboard_status()
        if o["state"] != "armed":
            return o["state"] in ("done", "none") and not wifi_left
        if o["home"] in ("3ds", "ds"):
            return self.onboard_sync(o["home"])["synced"] and not wifi_left
        return False

    def _hook(self, fn, *a):
        try:
            if fn:
                fn(*a)
        except Exception as e:  # noqa: BLE001  (a clock or Wi-Fi failure never undoes the sync)
            self.log("firstboot: onboarding hook failed (%s)" % type(e).__name__)

    def _apply_onboarding(self, r, home, d):
        st = self.store
        if st is not None:
            for key, v in (("user.language", r["language"]), ("user.nickname", r["nickname"]), ("user.birthday", r["birthday"])):
                if v:
                    try:
                        st.set(key, v)
                    except (ValueError, KeyError):
                        pass
        if home != "3ds" and r["lang_id"] in DS_LANGUAGE:
            d["language_pending"] = r["lang_id"]  # the 3DS home takes it once at its first start (patch 0005), as the wizard's did
        card = read_setup(self.roots).get("time_zone")
        off = r.get("time_offset_s")
        if zone_ok(card):
            zone = card
            zo = zone_offset(card)
            if zo is not None and isinstance(off, int) and abs(off - zo) > 120:
                self._hook(self.on_clock, int(time.time() + off - zo))  # the user's entered time is the truth; the zone came from Connect
        else:
            zone = zone_from_offset(off)
            zone = zone if zone and zone_ok(zone) else None
        if zone and st is not None:
            st.set("time.zone", zone)
            self._hook(self.on_zone, zone)
        if r["wifi"]:
            w = r["wifi"][0]
            self._hook(self.on_wifi, w["ssid"], w["security"], w["passphrase"])

    def detect(self):
        return detect_zone()

    def region(self):
        return home_region(self.nand) or DEFAULT_REGION

    def languages(self):
        """LANGUAGES the installed HOME's region can show, in the wizard's order."""
        ok = set(region_language_ids(self.region()))
        return [l for l in LANGUAGES if l["id"] in ok]

    def options(self):
        return {"languages": self.languages(), "zones": ZONES, "region": self.region()}

    def status(self):
        d, sc = self._load(), self.files()
        app = home_app(self.nand) if _install_marked(self.dest) else None
        return {"phase": phase(bool(d.get("done")), app is not None, sc["ready"], sc["modes"]["3ds"]["ok"]), "done": bool(d.get("done")), "installed": app is not None,
                "home_app": app, "ready": sc["ready"], "storage": sc["storage"], "language_pending": d.get("language_pending") is not None, "progress": self.progress, "install": self.result}

    def complete(self, language=None, zone=None):
        lang = None
        if language is not None:
            lang = next((l["id"] for l in LANGUAGES if l["name"] == language), None)
            if lang is None:
                raise ValueError("bad_value")
        if zone is not None and not zone_ok(zone):
            raise ValueError("bad_value")
        if zone is not None and self.store is not None:
            self.store.set("time.zone", zone)
            if self.on_zone:
                self.on_zone(zone)
        if lang in DS_LANGUAGE and self.store is not None:
            self.store.set("user.language", DS_LANGUAGE[lang])  # the DS and DSi homes follow the wizard's language (modelib writes it into the guest)
        d = self._load()
        d["done"] = True
        if lang is not None:
            d["language_pending"] = lang
        self._save(d)

    def take_language(self):
        """The wizard's language as a system-language id, once: Azahar applies it to its own config and the value is dropped, so
        the 3DS System Settings value is never overridden later."""
        d = self._load()
        v = d.get("language_pending")
        if v is not None:
            d["language_pending"] = None
            self._save(d)
        return v

    def reset(self):
        self._save({"schema": STATE_SCHEMA, "done": False, "language_pending": None})

    def start_install(self, run=_run):
        """Run install() in the background; poll status()["progress"] / ["install"]. A second call while one runs is a no-op."""
        with self._lock:
            if self.progress is not None:
                return False
            self.progress, self.result = {"pct": 0, "label": ""}, None

        def work():
            try:
                r = install(self.roots, self.dest, run=run,
                            progress=lambda pct, label: setattr(self, "progress", {"pct": pct, "label": label}))
            except Exception as e:  # noqa: BLE001  (a thread that dies silently leaves the wizard on "Setting Up" for ever)
                r = {"state": "failed", "error": "step_failed"}
                crashwatch.record_error("firstboot", "install", "internal", type(e).__name__)
            else:
                if r.get("state") == "failed" and r.get("error") == "step_failed":  # files_missing is the user's to fix, not ours
                    crashwatch.record_error("firstboot", "install", "step_failed")
            self.result, self.progress = r, None
        threading.Thread(target=work, daemon=True).start()
        return True


def run_onboard_poll(f, sleep=time.sleep, every=10.0):
    """sysbridge thread: polls the start home's first-run until it synced (or there is none). Never raises."""
    while True:
        try:
            if f.onboard_poll():
                return
        except Exception:  # noqa: BLE001
            pass
        sleep(every)


class BootHealth:
    """Marks the running slot good once the boot has really worked: HOME drew its first frame, or the setup screen (first boot,
    missing files) did. A boot that misses its window is never marked, so the bootloader's try counter rolls the slot back."""

    def __init__(self, markers, mark_good, timeout=90, now=time.monotonic):
        self.markers, self.mark_good, self.timeout, self.now = list(markers), mark_good, timeout, now
        self.t0, self.state = now(), "wait"

    def step(self):
        if self.state in ("marked", "done"):
            self.state = "done"
            return "done"
        if self.state == "timeout" or self.now() - self.t0 > self.timeout:
            self.state = "timeout"
            return "timeout"
        if not any(os.path.exists(m) for m in self.markers):
            return "wait"
        try:
            self.mark_good()
        except Exception:  # noqa: BLE001  (OTA not configured, engine busy: try again on the next step)
            return "retry"
        self.state = "marked"
        return "marked"


def run_health(h, sleep=time.sleep, every=1.0):
    """Poll a BootHealth until it has marked the boot good or run out of time. Returns "done" or "timeout"."""
    while True:
        r = h.step()
        if r in ("done", "timeout"):
            return r
        if r == "marked":
            continue
        sleep(every)


def load_config(path="/etc/eternalos/firstboot.json"):
    try:
        d = json.load(open(path))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def default(store=None, on_zone=None, config="/etc/eternalos/firstboot.json"):
    c = load_config(config)
    st = c.get("storage") if isinstance(c.get("storage"), dict) else {}
    path = st.get("path", STORAGE)
    return FirstBoot(c.get("state", DEFAULT_STATE), store, c.get("roots") or [path + "/system"], c.get("nand", DEFAULT_NAND), on_zone,
                     storage=path, need_mount=bool(st.get("need_mount", True)), dest=c.get("dest")), c


def main(argv):
    fb, _ = default(config=os.environ.get("ETERNALOS_FIRSTBOOT_CONFIG", "/etc/eternalos/firstboot.json"))
    cmd = argv[1] if len(argv) > 1 else "phase"
    if cmd == "phase":
        print(fb.status()["phase"])
    elif cmd == "prepare":
        return 0 if fb.prepare() else 1
    elif cmd == "region-value":  # what Azahar's region_value must be so it matches the installed HOME Menu
        print(region_value(fb.region()))
    elif cmd == "home-app":
        print(fb.status()["home_app"] or "")
    elif cmd == "install":
        r = install(fb.roots, fb.dest, progress=lambda p, l: print("%d %s" % (p, l), flush=True))
        print(r["state"] + (" " + r["error"] if r.get("error") else ""))
        return 0 if r["state"] == "done" else 1
    else:
        print("usage: firstboot.py phase|home-app|region-value|prepare|install", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
