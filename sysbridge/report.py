"""Bug reports: one tap in the settings app collects a scrubbed bundle and sends it to the hosted `diag-report` function (the REP9
chunked protocol: `begin`, signed PUT per part, `finish`), or queues it until Wi-Fi is up. The format is report v2 (`kdreport`
version 2): one manifest line first, stored ZIP entries, sections `logs`, `crash`, `system`, `settings`,
`note`, `moment`; the app and frontend are `eternalos`. Nothing hosted is EternalOS-specific: the function takes `frontend` as free text.

Flow: `begin()` when the Report page opens (screenshots of both screens, before the form), `send(category, note, shots)` builds
`<code>.zip` (manifest.json first), tries the upload, and on any network or 5xx failure keeps it in `<dir>/queue/` for `flush()`.

A bundle holds (text scrubbed on the device, see `scrub`; JSON passed through the guard, see `guard`): logs/journal-<unit>.txt (last `tail`
lines), logs/<our service and emulator logs>, system/system.json (EternalOS version, build, channel, device model, mode), settings/settings.json
(key names; values of switches and numbers only), note.txt (<= 500 chars), moment/top.jpg + bottom.jpg when the user leaves them on, and for
an automatic report crash/summary.txt, crash/backtrace.txt, crash/record.json. No file listings, game titles, title ids, Wi-Fi names,
IP/MAC addresses or e-mail addresses, and no `game` section. The install id is 16 random bytes (standard base64), never derived from hardware.

`http` is any object with post_json(url, headers, body) -> (status, dict) and put(url, headers, bytes) -> status, raising OSError when
the network is down; tests pass a fake server."""
import base64
import hashlib
import io
import json
import os
import re
import secrets
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
import zipfile

import crashwatch
import safeio_path  # noqa: F401  (modes/common on sys.path)
import safeio

CATEGORIES = ["bug", "display", "controller", "wont_start", "crash", "other"]
AUTO_CATEGORIES = ["crash", "error"]    # the automatic reports (crashes.py); the page never offers them
KINDS = ["user", "crash", "error", "boot"]
MODES = ["3ds", "ds", "dsi", "hb"]
NOTE_MAX = 500
MAX_BYTES = 64 * 1024 * 1024        # the function refuses over 64 MiB (the format's ReportCaps total)
PART_BYTES, MAX_PARTS = 8 * 1024 * 1024, 64
# bytes in the file per section (the format's ReportCaps); logs are cut to their newest end, pictures go whole, the rest never drop (too_big)
CAPS = {"logs": 8 << 20, "crash": 2 << 20, "moment": 2 << 20, "system": 256 << 10, "settings": 256 << 10, "note": 64 << 10}
# the text version of what the user agreed to: 1 = the Report a Problem page (tapping Send), 2 = the crash-report choice (`reports.auto`, first-boot
# question and the Crash reports page). Bump when that text changes; the function stores it with the report.
CONSENT_TEXT_VERSION, CONSENT_TEXT_VERSION_AUTO = 1, 2
WIRE_CATEGORY = {"error": "other"}  # the function's list (the function's CATEGORIES) has no `error`; the rest of ours are in it
QUEUE_MAX_ITEMS, QUEUE_MAX_BYTES, QUEUE_MAX_AGE = 5, 60 * 1024 * 1024, 30 * 86400
DEFAULT_URL = ""   # build config: tools/gen-report-config.py writes /etc/eternalos/report.json; without url and key the client refuses to upload
_ALPHABET = crashwatch.CODE_ALPHABET
CODE = crashwatch.CODE
_QUEUE_FILE = re.compile(r"^(" + crashwatch.CODE_BODY + r")\.(zip|json|txt|zip\.part)$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


# ---- scrubbing -------------------------------------------------------------------------------------------------------------------
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_IPV6 = re.compile(r"(?<![\w:])(?:[0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}(?![\w:])")
_MAC = re.compile(r"\b[0-9a-fA-F]{2}(?:[:-][0-9a-fA-F]{2}){5}\b")
_TITLE_ID = re.compile(r"\b[0-9a-fA-F]{16}\b")
# folders that hold the user's games and the console's system files (Azahar's sdmc/nand, the card's game and ROM folders)
_PROTECTED = re.compile(r"""(?<![\w.])/(?:storage|roms|media|mnt|run/media|home/[^\s/'"]+/\.local/share/(?:azahar-emu|melonDS)|
                            var/lib/eternalos/(?:games|roms)|opt/eternalos/games)(?:/[^\n'"<>|]*)?""", re.X)
_EXT = "3ds|cia|cxi|cci|3dsx|app|tmd|nds|dsi|srl|gba|zip|7z|rar|bin|iso|sav|sav\\.bak|wad"
_FILE = re.compile(r"[^\s'\"/\\]+(?: [^\s'\"/\\]+){0,6}\.(?:%s)\b" % _EXT, re.I)
_TITLE_LINE = re.compile(r"(?i)\b(title(?: name| id)?|game(?: name| id)?|product code|program id|app name)\b(\s*[:=]\s*)\S.*")
_SSID_KV = re.compile(r"(?i)\b(ssid)\b(\s*[:= ]\s*)(?:'[^']*'|\"[^\"]*\"|[^\s,;]+)")
_WIFI_LINE = re.compile(r"(?i)wlan|wifi|wi-fi|wpa|NetworkManager|nm-|supplicant|dhcp|connection")
_QUOTED = re.compile(r"'([^'\n]{1,64})'")
_WIN_PATH = re.compile(r"[A-Za-z]:\\\S*")
_UNIX_PATH = re.compile(r"(?:/[^\s/]+){2,}")
_LONG = re.compile(r"[A-Za-z0-9_\-]{24,}")
# RetroAchievements (docs/retroachievements.md): the token, the password, and the user name in a request line or a JSON field. The exact token value
# is also removed wherever it appears (`deny`, read from the token file).
_RA_FIELD = re.compile(r"""(?i)(["']?\b(?:token|password|passwd|apitoken)\b["']?\s*[:=]\s*["']?)[^\s"'&,;}]+""")
_RA_REQ = re.compile(r"\br=(?:login2|achievementsets|startsession|awardachievement|ping|gameid|patch|unlocks)\b")
_RA_PARAM = re.compile(r"(?<![\w])(?:u|t|p)=[^&\s\"']+")
RA_DIR = os.environ.get("ETERNALOS_RA_DIR", "/storage/eternalos/ra")


def ra_secrets(ra_dir=None):
    """The values a log must never show: the stored RetroAchievements token (and nothing else; the password is never stored)."""
    try:
        with open(os.path.join(ra_dir or RA_DIR, "token.json")) as f:
            tok = json.load(f).get("token")
    except (OSError, ValueError, AttributeError):
        return []
    return [tok] if isinstance(tok, str) and len(tok) >= 4 else []


def _names(text, names, tag):
    for n in sorted({n for n in names or [] if isinstance(n, str) and len(n.strip()) >= 3}, key=len, reverse=True):
        text = re.sub(re.escape(n.strip()), tag, text, flags=re.I)
    return text


def scrub(text, games=(), ssids=(), deny=()):
    """Removes what a log must never carry: the user's games (library names, game and system folders, file names, title ids), Wi-Fi
    names, IP and MAC addresses, e-mail addresses. Our own paths (/var/lib/eternalos, /usr, ...) stay: a developer needs them."""
    if not text:
        return ""
    t = text
    for sec in sorted({x for x in deny or () if isinstance(x, str) and len(x) >= 4}, key=len, reverse=True):
        t = t.replace(sec, "[secret]")
    t = _RA_FIELD.sub(lambda m: m.group(1) + "[secret]", t)
    t = "\n".join(_RA_PARAM.sub("[secret]", ln) if _RA_REQ.search(ln) else ln for ln in t.split("\n"))
    t = _names(t, ssids, "[ssid]")
    t = _SSID_KV.sub(lambda m: m.group(1) + m.group(2) + "[ssid]", t)
    t = "\n".join(_QUOTED.sub("'[ssid]'", ln) if _WIFI_LINE.search(ln) else ln for ln in t.split("\n"))
    t = _names(t, games, "[game]")
    t = _TITLE_LINE.sub(lambda m: m.group(1) + m.group(2) + "[game]", t)
    t = _PROTECTED.sub("[path]", t)
    t = _FILE.sub("[file]", t)
    t = _TITLE_ID.sub("[titleid]", t)
    t = _EMAIL.sub("[email]", t)
    t = _MAC.sub("[mac]", t)
    t = _IPV6.sub("[ip]", t)
    t = _IPV4.sub("[ip]", t)
    return t


def scrub_note(text, games=(), ssids=(), deny=()):
    """A user's note: everything `scrub` removes plus any path, file name and long token, cut to 500 characters."""
    s = (text or "").strip()[:NOTE_MAX * 2]
    s = _WIN_PATH.sub("[path]", scrub(s, games, ssids, deny))
    s = _UNIX_PATH.sub("[path]", s)
    s = _LONG.sub("[token]", s)
    return s.strip()[:NOTE_MAX]


def new_code():
    return "KR-%s-%s" % ("".join(secrets.choice(_ALPHABET) for _ in range(4)), "".join(secrets.choice(_ALPHABET) for _ in range(4)))


def tail_lines(text, n):
    return "\n".join(text.splitlines()[-n:]) + "\n" if text else ""


# ---- the guard (system.json and settings.json) ----------------------------------------------------------------------------------
# The format's ReportGuard: a string of a denylist shape is written as <removed>. Free text goes through `scrub`; these two files are data,
# so what is not plainly a name, a number or a version is dropped.
REMOVED = "<removed>"
_G_PATH = re.compile(r"(^|\s)(/[^\s/]|~/|\\\\[^\s\\])|^[A-Za-z]:[\\/]|\.\./")
_G_URI = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]*://")
_G_MAC = re.compile(r"\b(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}\b")
_G_UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
_G_TOKEN = re.compile(r"[A-Za-z0-9_+/=\-]{32,}")
_G_KEY = re.compile(r"serial|imei|ssid|passw|token|secret|nickname|birthday|bssid|\bmac\b|email|account", re.I)


def guard_value(s):
    """A string of a denylist shape (path, URI, e-mail, MAC, IP address, UUID, long token) -> "<removed>"; anything else unchanged."""
    if not isinstance(s, str):
        return s
    for rx in (_G_PATH, _G_URI, _EMAIL, _G_MAC, _IPV4, _G_UUID, _G_TOKEN):
        if rx.search(s):
            return REMOVED
    return s


def guard(obj, key=""):
    """The JSON value with every denylist string removed, and every value under a key that names a secret (serial, ssid, token...)."""
    if isinstance(obj, dict):
        return {(REMOVED if guard_value(k) != k else k): guard(v, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [guard(v, key) for v in obj]
    if _G_KEY.search(str(key)) and obj not in (None, True, False):
        return REMOVED
    return guard_value(obj)


def guard_findings(obj, path=""):
    """Paths in `obj` that the guard would still change (empty when the value is clean): what every producer's test scans."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += guard_findings(v, (path + "." if path else "") + str(k)) + ([path + "." + str(k)] if guard_value(k) != k else [])
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += guard_findings(v, "%s[%d]" % (path, i))
    elif guard(obj, path.rsplit(".", 1)[-1].split("[")[0]) != obj:
        out.append(path)
    return out


def _cut_tail(data, limit):
    """The newest `limit` bytes of a text file, starting at a line start when there is one."""
    if len(data) <= limit:
        return data
    cut = data[len(data) - limit:] if limit > 0 else b""
    nl = cut.find(b"\n")
    return cut[nl + 1:] if 0 <= nl < len(cut) - 1 else cut


# ---- the queue (destructive: only well-formed report files in the queue dir, never anything else) -----------------------------------
def prune_queue(qdir, now, max_items=QUEUE_MAX_ITEMS, max_bytes=QUEUE_MAX_BYTES, max_age=QUEUE_MAX_AGE):
    """Deletes queued reports that are too old, beyond the newest `max_items` or over `max_bytes` total, dead `.part` files and orphan
    `.json` files. Only regular files named `KR-XXXX-XXXX.(zip|json|zip.part)` directly inside `qdir` are ever removed; an empty or missing
    directory or path is a no-op. Returns the removed paths."""
    if not qdir or not os.path.isdir(qdir):
        return []
    files = {}
    for name in os.listdir(qdir):
        m = _QUEUE_FILE.match(name)
        p = os.path.join(qdir, name)
        if m and os.path.isfile(p) and not os.path.islink(p):
            files.setdefault(m.group(1), {})[m.group(2)] = p
    doomed = []
    live = []
    for code, parts in files.items():
        doomed += [p for k, p in parts.items() if k == "zip.part"]
        if "zip" not in parts:
            doomed += [p for k, p in parts.items() if k in ("json", "txt")]
            continue
        st = os.stat(parts["zip"])
        if now - st.st_mtime > max_age:
            doomed += [p for k, p in parts.items() if k != "zip.part"]
        else:
            live.append((st.st_mtime, st.st_size, code))
    live.sort(reverse=True)
    total = 0
    for i, (_, size, code) in enumerate(live):
        total += size
        if i >= max_items or total > max_bytes:
            doomed += [p for k, p in files[code].items() if k != "zip.part"]
    removed = []
    for p in sorted(set(doomed)):
        try:
            os.unlink(p)
            removed.append(p)
        except OSError:
            pass
    return removed


# ---- transport -------------------------------------------------------------------------------------------------------------------
def check_base(url, allow_http=False):
    """The base URL without a trailing slash, or None when it is not https (or http to this machine, the local stack; any http when `allow_http`,
    which only a test image's report.json sets)."""
    try:
        s = urllib.parse.urlsplit(url.strip())
        host = (s.hostname or "").lower()
    except ValueError:
        return None
    if not host or not (s.scheme == "https" or (s.scheme == "http" and (allow_http or host in ("localhost", "127.0.0.1", "::1")))):
        return None
    return url.strip().rstrip("/")


def valid_install_id(v):
    """16 bytes in standard padded base64 (24 characters): what the function takes in `x-install-id`."""
    try:
        return bool(re.match(r"^[A-Za-z0-9+/]{22}==$", v)) and len(base64.b64decode(v)) == 16 and base64.b64encode(base64.b64decode(v)).decode() == v
    except (ValueError, TypeError):
        return False


def plan_parts(data, part=PART_BYTES, max_parts=MAX_PARTS):
    """[{n, offset, bytes, sha256, trim}]: the file cut into byte ranges of at most `part`. `trim` is always false: the hosted 30-day trim may
    delete only parts made wholly of logs, and an EternalOS report is a few hundred KB, so nothing is flagged and nothing is trimmed by mistake."""
    if not data:
        raise ValueError("empty")
    out = [{"n": i // part + 1, "offset": i, "bytes": len(data[i:i + part]), "sha256": hashlib.sha256(data[i:i + part]).hexdigest(), "trim": False}
           for i in range(0, len(data), part)]
    if len(out) > max_parts:
        raise ValueError("too_big")
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class UrlHttp:
    """The real transport (urllib). Raises OSError for anything but an HTTP answer. Redirects are not followed."""
    def __init__(self, timeout=30):
        self.timeout = timeout
        self.opener = urllib.request.build_opener(_NoRedirect)

    def _do(self, req):
        try:
            with self.opener.open(req, timeout=self.timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
        except (urllib.error.URLError, TimeoutError, ValueError) as e:
            raise OSError(str(e))

    def post_json(self, url, headers, body):
        st, raw = self._do(urllib.request.Request(url, json.dumps(body).encode(), dict(headers, **{"content-type": "application/json"}), method="POST"))
        try:
            return st, json.loads(raw or b"{}")
        except ValueError:
            return st, {}

    def put(self, url, headers, data):
        return self._do(urllib.request.Request(url, data, dict(headers), method="PUT"))[0]


def grim_grab(output, path, run=subprocess.run, user="kiosk", runtime_base="/run/user/"):
    """One output to a JPEG (grim; half size, quality 60, well under the 25 MiB cap). Returns the bytes or None. grim runs as the kiosk user in its Wayland
    session (as root it had no compositor to talk to) and writes to stdout, so the root-owned reports dir never needs to be writable by it. `path` is unused."""
    from hw import as_kiosk
    argv = ["grim", "-t", "jpeg", "-q", "60", "-s", "0.5"] + (["-o", output] if output else []) + ["-"]
    try:
        r = run(as_kiosk(argv, run, user, runtime_base), capture_output=True, timeout=15)
        return r.stdout if r.returncode == 0 and r.stdout else None
    except (OSError, subprocess.SubprocessError):
        return None


def load_screens(devices_dir, profile):
    """[(label, output)] from devices/<id>.screens.toml ([top].output, [bottom].output); [] when absent (one full capture is taken)."""
    try:
        import tomllib
    except ImportError:
        return []
    for ident in (profile.get("device"), profile.get("id"), profile.get("name")):
        if not ident:
            continue
        try:
            with open(os.path.join(devices_dir, "%s.screens.toml" % str(ident).lower().replace(" ", "-")), "rb") as f:
                d = tomllib.load(f)
            return [(k, d[k]["output"]) for k in ("top", "bottom") if isinstance(d.get(k), dict) and d[k].get("output")]
        except (OSError, ValueError):
            continue
    return []


def games_names(dirs, limit=3000):
    """Titles the user's library shows: file and folder names (without extension) under the game folders, to be removed from any text."""
    out = set()
    for d in dirs:
        for root, subs, fs in os.walk(d):
            for n in fs + subs:
                out.add(os.path.splitext(n)[0])
            if len(out) > limit:
                return sorted(out)
    return sorted(out)


def _nmcli_first_field(line):
    """The first field of a `nmcli -t` line: fields end at an unescaped `:`, and `\\:` and `\\\\` stand for a colon and a backslash in the name itself."""
    out, i = [], 0
    while i < len(line):
        c = line[i]
        if c == "\\" and i + 1 < len(line):
            out.append(line[i + 1])
            i += 2
        elif c == ":":
            break
        else:
            out.append(c)
            i += 1
    return "".join(out)


def wifi_names(run=subprocess.run):
    """Saved and visible Wi-Fi network names (nmcli), to be removed from any text."""
    out = set()
    for argv in (["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], ["nmcli", "-t", "-f", "SSID", "device", "wifi", "list"]):
        try:
            for ln in run(argv, capture_output=True, text=True, timeout=8).stdout.splitlines():
                n = _nmcli_first_field(ln)
                if n:
                    out.add(n)
        except (OSError, subprocess.SubprocessError):
            pass
    return sorted(out)


def read_config(path="/etc/eternalos/report.json"):
    """{"url", "key"} of the hosted project (public values; the key is the project's anon key)."""
    try:
        with open(path) as f:
            d = json.load(f)
        return {"url": str(d.get("url") or DEFAULT_URL), "key": str(d.get("key") or ""), "allow_http": d.get("allow_http") is True}
    except (OSError, ValueError):
        return {"url": DEFAULT_URL, "key": "", "allow_http": False}


def read_mode(path="/run/eternalos/mode"):
    """"3ds" | "ds" | "dsi": the running mode (written by the mode switch); 3ds when the file is absent."""
    try:
        v = safeio.read_bounded(path, 64).decode("utf-8", "replace").strip().lower()   # /run/eternalos is the session user's: no link, no pipe, no huge file (SR-19)
        if v == "twilight": return "dsi"     # TWiLight Menu++ is DSi mode on melonDS: reports (and their server) know three systems
        return v if v in MODES else "3ds"
    except OSError:
        return "3ds"


# ---- the reporter ----------------------------------------------------------------------------------------------------------------
class Reports:
    def __init__(self, store, profile, release, dir, units=(), files=(), journal=None, grab=None, outputs=(), http=None, now=time.time,
                 names=None, ssids=None, deny=None, channel=None, mode=None, url=DEFAULT_URL, key="", tail=500, max_bytes=MAX_BYTES, allow_http=False):
        self.store, self.profile, self.release, self.dir = store, profile or {}, release or {}, dir
        self.units, self.files = list(units), list(files)
        self.journal = journal or (lambda u, n: "")
        self.grab, self.outputs = grab or (lambda o, p: None), list(outputs)
        self.http, self.now = http or UrlHttp(), now
        self.names, self.ssids = names or (lambda: []), ssids or (lambda: [])
        self.deny = deny or ra_secrets
        self.channel, self.mode = channel or (lambda: ""), mode or (lambda: "3ds")
        self.url, self.key, self.tail, self.max_bytes = url.rstrip("/"), key, tail, max_bytes
        self.allow_http = allow_http
        self.category, self.screenshots = "bug", True
        self.caps = dict(CAPS)
        self.lock = threading.Lock()
        self.shots = {}

    # -- state
    def queue_dir(self):
        return os.path.join(self.dir, "queue")

    def install_id(self):
        """16 random bytes in standard base64, kept in <dir>/install-id (mode 0600). An id an older image made (a UUID) becomes the same bytes in this format."""
        p = os.path.join(self.dir, "install-id")
        try:
            with open(p) as f:
                v = f.read().strip()
        except OSError:
            v = ""
        if valid_install_id(v):
            return v
        new = base64.b64encode(uuid.UUID(v).bytes).decode() if _UUID.match(v) else base64.b64encode(secrets.token_bytes(16)).decode()
        os.makedirs(self.dir, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(new)
        os.chmod(p, 0o600)
        return new

    def status(self):
        q = self.queue_dir()
        n = len({m.group(1) for f in (os.listdir(q) if os.path.isdir(q) else []) for m in [_QUEUE_FILE.match(f)] if m and m.group(2) == "zip"})
        return {"category": self.category, "screenshots": self.screenshots, "queued": n, "queued_text": "%d" % n if n else "None"}

    # -- screenshots, taken when the Report page opens
    def begin(self):
        """Captures both screens now (before the form is up). Returns {"shots": n}."""
        d = os.path.join(self.dir, "shots")
        os.makedirs(d, exist_ok=True)
        self.clear_shots()
        got = {}
        for label, output in (self.outputs or [("screen", None)]):
            data = self.grab(output, os.path.join(d, label + ".tmp"))
            try:
                os.unlink(os.path.join(d, label + ".tmp"))
            except OSError:
                pass
            if data:
                got[label] = data
        for label, data in got.items():
            with open(os.path.join(d, label + ".jpg"), "wb") as f:
                f.write(data)
        self.shots = got
        return {"shots": len(got)}

    def clear_shots(self):
        d = os.path.join(self.dir, "shots")
        for label in list(self.shots) + ["top", "bottom", "screen"]:
            for ext in (".jpg", ".tmp"):
                try:
                    os.unlink(os.path.join(d, label + ext))
                except OSError:
                    pass
        self.shots = {}

    # -- the bundle
    def _read_tail(self, path, n=None):
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 2_000_000))
                return tail_lines(f.read().decode("utf-8", "replace"), n or self.tail)
        except OSError:
            return None

    def scrubber(self):
        """text -> scrubbed text with the current game names, Wi-Fi names and secrets (what crashes.py runs its log lines through)."""
        games, ssids, deny = self.names(), self.ssids(), self.deny()
        return lambda s: scrub(s, games, ssids, deny)

    def build(self, category, note, shots=True, mode=None, auto=None):
        """(zip bytes, meta). The picture section is left out when `shots` is false, none were taken, or it is over its cap or the report's.
        `auto` (crashes.py) makes it an automatic report: {kind: crash|error|boot, signature, count, summary, backtrace?, logs: {name: scrubbed text},
        record: {...}}; its text is already scrubbed, it has no pictures and no note, and the manifest (`crash`) and the upload (`note` auto:<kind>) say so."""
        if category not in CATEGORIES and not (auto and category in AUTO_CATEGORIES):
            raise ValueError("bad_category")
        category = WIRE_CATEGORY.get(category, category)
        games, ssids, deny = self.names(), self.ssids(), self.deny()
        sc = lambda s: scrub(s, games, ssids, deny)  # noqa: E731
        code = new_code()
        caps = dict(CAPS, **self.caps)
        logs = {}
        if auto:
            shots = False
            for n, t in sorted((auto.get("logs") or {}).items()):
                logs["logs/" + n] = sc(t).encode()
        else:
            for u in self.units:
                logs["logs/journal-%s.txt" % u] = sc(tail_lines(self.journal(u, self.tail), self.tail)).encode()
            for src, arc in self.files:
                t = self._read_tail(src)
                if t is not None:
                    logs["logs/" + arc] = sc(t).encode()
        mode = mode if mode in MODES else self.mode()
        dev = {"version": str(self.release.get("version", "dev")), "build": self.release.get("build", 0), "channel": self.channel() or "",
               "model": str(self.profile.get("name") or ""), "mode": mode}
        system = guard({"schema": "system.v1", "eternalos": dev})
        # settings: key names of the settings schema, values of switches and numbers only; nothing that is about the person (user.*)
        names = sorted(k for k in self.store.values if not k.startswith("user."))
        vals = {k: self.store.values[k] for k in names if isinstance(self.store.values[k], (bool, int))}
        settings = guard({"schema": "settings.v1", "eternalos": vals, "keys": names})
        clean = scrub_note(note, games, ssids, deny)
        sections = {"logs": logs, "system": {"system/system.json": json.dumps(system, indent=1).encode()},
                    "settings": {"settings/settings.json": json.dumps(settings, indent=1).encode()}, "note": {"note.txt": clean.encode()} if clean else {}}
        omitted = []
        extra = {"kind": "user", "source": "device", "auto": False, "signature": "", "count": 1}
        crash = None
        if auto:
            extra = {"kind": auto["kind"], "source": "device", "auto": True, "signature": str(auto["signature"])[:160], "count": int(auto.get("count", 1))}
            files = {"crash/summary.txt": sc(auto.get("summary", "")).encode()}
            if auto.get("backtrace"):
                files["crash/backtrace.txt"] = sc(auto["backtrace"]).encode()
            if auto.get("record"):
                files["crash/record.json"] = json.dumps(auto["record"], indent=1).encode()
            sections["crash"] = files
            rec = auto.get("record") or {}
            crash = {"kind": extra["kind"], "process": str(rec.get("process") or ""), "signal": str(rec.get("signal") or ""),
                     "signature": extra["signature"], "count": extra["count"]}
        pics = {"moment/%s.jpg" % k: v for k, v in sorted(self.shots.items())} if shots else {}
        if not auto and not shots:
            omitted.append({"name": "moment", "reason": "user_off"})
        elif not auto and not pics:
            omitted.append({"name": "moment", "reason": "unsupported"})
        elif pics and sum(map(len, pics.values())) > caps["moment"]:
            pics = {}
            omitted.append({"name": "moment", "reason": "too_big"})
        sections["moment"] = pics
        for s in ("system", "settings", "note"):
            if sum(map(len, sections[s].values())) > caps[s]:
                raise ValueError("too_big")       # these never drop: a report without them says nothing
        if "crash" in sections and sum(map(len, sections["crash"].values())) > caps["crash"]:
            raise ValueError("too_big")
        self._fit_logs(sections, caps["logs"], omitted)
        order = ("logs", "crash", "system", "settings", "note", "moment")
        data = self._zip(code, category, dev, sections, order, omitted, extra, crash)
        if len(data) > self.max_bytes and sections["moment"]:
            sections["moment"] = {}
            omitted.append({"name": "moment", "reason": "too_big"})
            data = self._zip(code, category, dev, sections, order, omitted, extra, crash)
        limit = max((len(b) for b in sections["logs"].values()), default=0)
        while len(data) > self.max_bytes and sections["logs"]:
            limit //= 2                                  # the oldest lines go first, the newest end stays
            sections["logs"] = {n: _cut_tail(b, limit) for n, b in sections["logs"].items() if limit > 0}
            if not any(o["name"] == "logs" for o in omitted):
                omitted.append({"name": "logs", "reason": "too_big"})
            data = self._zip(code, category, dev, sections, order, omitted, extra, crash)
        if len(data) > self.max_bytes:
            raise ValueError("too_big")
        present = [s for s in order if sections.get(s)]
        return data, {"code": code, "category": category, "sections": present, "note": "", "mode": mode,
                      "app_version": "eternalos " + dev["version"], "device_model": dev["model"], "build_type": dev["channel"],
                      "consent_version": CONSENT_TEXT_VERSION_AUTO if auto else CONSENT_TEXT_VERSION, **extra}

    @staticmethod
    def _fit_logs(sections, cap, omitted):
        """Logs over their cap are cut to the newest end of each file (an equal share each)."""
        logs = sections["logs"]
        if logs and sum(map(len, logs.values())) > cap:
            share = cap // len(logs)
            sections["logs"] = {n: _cut_tail(b, share) for n, b in logs.items()}
            omitted.append({"name": "logs", "reason": "too_big"})

    def _zip(self, code, category, dev, sections, order, omitted, extra=None, crash=None):
        """The stored ZIP: manifest.json first (one line, the format's key order), then every entry of every section, each with size and CRC in its header."""
        rows = []
        for s in order:
            files = sections.get(s)
            if not files:
                continue
            sha = hashlib.sha256()
            for n, b in files.items():
                sha.update(n.encode())
                sha.update(b)
            size = sum(map(len, files.values()))
            rows.append({"name": s, "entries": list(files), "bytes": size, "stored": size, "sha256": sha.hexdigest(), "codec": "none", "on": True})
        manifest = {"format": "kdreport", "version": 2, "code": code, "created": int(self.now() * 1000), "category": category,
                    "app": {"name": "eternalos", "version": dev["version"], "build": str(dev["build"]), "flavour": dev["channel"], "debug": False},
                    "frontend": {"id": "eternalos", "version": dev["version"]}, "device": {"model": dev["model"], "mode": dev["mode"]},
                    "sections": rows, "omitted": list(omitted),
                    "repro": {"ready": False, "mode": "none", "reasons": ["states_missing", "session_missing", "repro_missing"], "firstFrame": 0, "markFrame": 0}}
        if crash:
            manifest["crash"] = crash
        manifest["redaction"] = {"salted": False, "rules": "eternalos-1"}
        manifest["consent"] = {"sections": [r["name"] for r in rows], "textVersion": CONSENT_TEXT_VERSION_AUTO if (extra or {}).get("auto") else CONSENT_TEXT_VERSION,
                               "upload": True}
        buf = io.BytesIO()
        stamp = time.gmtime(max(self.now(), 315532800))[:6]
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
            for n, b in [("manifest.json", json.dumps(manifest, separators=(",", ":")).encode())] + [(n, b) for r in rows for n, b in sections[r["name"]].items()]:
                z.writestr(zipfile.ZipInfo(n, stamp), b, zipfile.ZIP_STORED)
        return buf.getvalue()

    # -- upload
    def _headers(self, call=True):
        """The generic client headers: the product and version as User-Agent, the anon key, and (for a call, not a signed PUT) the install id."""
        v = re.sub(r"[^\w.+\-]", "", str(self.release.get("version", "dev"))) or "dev"
        h = {"user-agent": "eternalos-reporter/" + v}
        if self.key:
            h["apikey"] = self.key
            if call:
                h["authorization"] = "Bearer " + self.key
        if call:
            h["x-install-id"] = self.install_id()
        return h

    def _call(self, base, action, body):
        return self.http.post_json(base + "/functions/v1/diag-report", self._headers(), dict({"action": action}, **body))

    def upload(self, data, meta):
        """begin -> PUT each part -> finish. Returns the stored code. Raises OSError (try again later) or Refused (never will work)."""
        if not self.url or (not self.key and not self.allow_http):    # no endpoint configured (a test image sets allow_http and an empty key)
            raise Refused("not_configured")
        base = check_base(self.url, self.allow_http)
        if not base:
            raise Refused("bad_url")
        try:
            plan = plan_parts(data)
        except ValueError:
            raise Refused("too_big")
        body = {"code": meta["code"], "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
                "category": WIRE_CATEGORY.get(meta["category"], meta["category"]), "sections": list(meta["sections"]),
                "app": {"version": meta["app_version"].split(" ", 1)[-1], "build_type": meta["build_type"], "frontend": "eternalos", "core": "",
                        "device_model": meta["device_model"], "state_core": "", "repro_ready": False},
                "parts": [{k: p[k] for k in ("n", "bytes", "sha256", "trim")} for p in plan],
                "consent": {"textVersion": int(meta.get("consent_version", CONSENT_TEXT_VERSION))}}
        if meta.get("auto"):
            body["note"] = "auto:%s" % meta.get("kind", "crash")
        st, r = self._call(base, "begin", body)
        if st == 409 and (r or {}).get("error") == "pending_exists":      # one open upload per caller: an earlier one of ours that was never finished goes
            other = (r or {}).get("code")
            if other != meta["code"] and isinstance(other, str) and CODE.match(other):
                self._call(base, "delete", {"code": other})
                st, r = self._call(base, "begin", body)
        self._check(st, r)
        code = r.get("code") if isinstance(r.get("code"), str) and CODE.match(r["code"]) else meta["code"]
        targets = {p.get("n"): p for p in (r.get("parts") or []) if isinstance(p, dict)}
        have = set()
        for rounds in range(4):
            for n, tg in sorted(targets.items(), key=lambda kv: kv[0]):
                if n in have or not isinstance(n, int) or not 1 <= n <= len(plan):
                    continue
                path, token = str(tg.get("path", "")), str(tg.get("token", ""))
                if not path or not re.match(r"^[A-Za-z0-9_./\-]+$", path) or ".." in path or not token:
                    raise OSError("begin: bad reply")
                pl = plan[n - 1]
                st = self.http.put("%s/storage/v1/object/upload/sign/diag-reports/%s?token=%s" % (base, path, urllib.parse.quote(token, safe=".-*_")),
                                   dict(self._headers(False), **{"content-type": "application/octet-stream"}), data[pl["offset"]:pl["offset"] + pl["bytes"]])
                if st < 200 or st > 299:
                    raise OSError("upload %d" % st)
                have.add(n)
            st, r = self._call(base, "finish", {"code": code})
            if st == 200 and (r or {}).get("status") == "stored":
                return code
            if st != 422 or rounds == 3:
                self._check(st, r)
                raise OSError("finish: %d" % st)
            have -= {x for x in (r or {}).get("parts", []) if isinstance(x, int)}   # a part whose hash did not match was removed: send it again
            st, r = self._call(base, "status", {"code": code})
            self._check(st, r)
            if r.get("status") == "stored":
                return code
            targets = {p.get("n"): p for p in (r.get("upload") or []) if isinstance(p, dict)}
        raise OSError("finish: parts")

    @staticmethod
    def _check(st, r):
        """2xx passes. Busy, over today's limit, a burst, a late upload (5xx, 408, 413, 422, 429): the queue tries again. Anything else is refused for good."""
        if 200 <= st < 300:
            return
        if st >= 500 or st in (408, 413, 422, 429):
            raise OSError("%d %s" % (st, (r or {}).get("error", "")))
        raise Refused((r or {}).get("error", "http_%d" % st))

    def send(self, category, note, shots=True, mode=None):
        """Builds, sends or queues. {"state": "sent"|"queued"|"refused", "code", "message"}."""
        with self.lock:
            data, meta = self.build(category, note, shots, mode)
            self.clear_shots()
            return self.deliver(data, meta)

    def deliver(self, data, meta):
        """Uploads a built report, or queues it when the network is down. Caller holds the lock for a user report; crashes.py calls it bare."""
        try:
            code = self.upload(data, meta)
            return {"state": "sent", "code": code, "message": "Sent. Your report code is %s" % code}
        except Refused as e:
            return {"state": "refused", "code": meta["code"], "message": "The report was not accepted (%s)." % e}
        except OSError:
            self._enqueue(meta, data)
            return {"state": "queued", "code": meta["code"], "message": "Saved. It will be sent when Wi-Fi is on.\nCode %s" % meta["code"]}

    def _enqueue(self, meta, data):
        q = self.queue_dir()
        os.makedirs(q, exist_ok=True)
        base = os.path.join(q, meta["code"])
        with open(base + ".zip.part", "wb") as f:
            f.write(data)
        with open(base + ".json", "w") as f:
            json.dump(meta, f)
        os.replace(base + ".zip.part", base + ".zip")
        prune_queue(q, self.now())

    def flush(self):
        """Tries every queued report once, oldest first. Returns how many were sent (or refused for good, which also drops them)."""
        q = self.queue_dir()
        with self.lock:
            prune_queue(q, self.now())
            if not os.path.isdir(q):
                return 0
            done = 0
            for name in sorted(os.listdir(q), key=lambda n: os.path.getmtime(os.path.join(q, n))):
                m = _QUEUE_FILE.match(name)
                if not (m and m.group(2) == "zip"):
                    continue
                base = os.path.join(q, m.group(1))
                try:
                    data, meta = open(base + ".zip", "rb").read(), json.load(open(base + ".json"))
                except (OSError, ValueError):
                    self._drop(base)
                    continue
                try:
                    self.upload(data, meta)
                except Refused:
                    pass
                except OSError:
                    break  # offline or busy: the rest wait too
                self._drop(base)
                done += 1
            return done

    @staticmethod
    def _drop(base):
        for ext in (".zip", ".json"):
            try:
                os.unlink(base + ext)
            except OSError:
                pass

    def loop(self, every=120):
        while True:
            try:
                if self.status()["queued"]:
                    self.flush()
            except Exception:
                pass
            time.sleep(every)


class Refused(Exception):
    pass
