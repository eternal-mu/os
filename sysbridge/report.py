"""Bug reports: one tap in the settings app collects a scrubbed bundle and sends it to the hosted `diag-report` function, or queues it
until Wi-Fi is up. The contract (anonymous prepare / upload / finish, report code, limits) is Console Launcher's
docs/dev/problem-reports.md; nothing hosted is EternalOS-specific, the app is named in `app_version` ("eternalos <version>") and the manifest.

Flow: `begin()` when the Report page opens (screenshots of both screens, before the form), `send(category, note, shots)` builds
`<code>.zip` (manifest.json first), tries the upload, and on any network or 5xx failure keeps it in `<dir>/queue/` for `flush()`.

A bundle holds (all text scrubbed on the device, see `scrub`): logs/journal-<unit>.txt (last `tail` lines), logs/<our service and
emulator logs>, device.json (EternalOS version, build, channel, device model, mode), settings.json (key names; numbers and switches
only), note.txt (<= 500 chars), screenshots/top.jpg + bottom.jpg when the user leaves them on. No file listings, game titles, title ids,
Wi-Fi names, IP/MAC addresses or e-mail addresses. The install id is a random UUID in `<dir>/install-id`, never derived from hardware.

`http` is any object with post_json(url, headers, body) -> (status, dict) and put(url, headers, bytes) -> status, raising OSError when
the network is down; tests pass a fake server."""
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
import urllib.request
import uuid
import zipfile

CATEGORIES = ["bug", "display", "controller", "wont_start", "crash", "other"]
AUTO_CATEGORIES = ["crash", "error"]    # the automatic reports (crashes.py); the page never offers them
KINDS = ["user", "crash", "error", "boot"]
MODES = ["3ds", "ds", "dsi", "hb"]
NOTE_MAX = 500
MAX_BYTES = 24 * 1024 * 1024        # the function refuses over 25 MiB
QUEUE_MAX_ITEMS, QUEUE_MAX_BYTES, QUEUE_MAX_AGE = 5, 60 * 1024 * 1024, 30 * 86400
DEFAULT_URL = "https://jewbwfjewwftjospntfy.supabase.co"
_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE = re.compile(r"^KR-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}$")
_QUEUE_FILE = re.compile(r"^(KR-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4})\.(zip|json|txt|zip\.part)$")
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
class UrlHttp:
    """The real transport (urllib). Raises OSError for anything but an HTTP answer."""
    def __init__(self, timeout=30):
        self.timeout = timeout

    def _do(self, req):
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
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


def grim_grab(output, path, run=subprocess.run):
    """One output to a JPEG (grim; half size, quality 60, well under the 25 MiB cap). Returns the bytes or None."""
    argv = ["grim", "-t", "jpeg", "-q", "60", "-s", "0.5"] + (["-o", output] if output else []) + [path]
    try:
        if run(argv, capture_output=True, timeout=15).returncode != 0:
            return None
        with open(path, "rb") as f:
            return f.read()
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


def wifi_names(run=subprocess.run):
    """Saved and visible Wi-Fi network names (nmcli), to be removed from any text."""
    out = set()
    for argv in (["nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"], ["nmcli", "-t", "-f", "SSID", "device", "wifi", "list"]):
        try:
            for ln in run(argv, capture_output=True, text=True, timeout=8).stdout.splitlines():
                n = ln.replace("\\:", "\0").split(":")[0].replace("\0", ":")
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
        return {"url": str(d.get("url") or DEFAULT_URL), "key": str(d.get("key") or "")}
    except (OSError, ValueError):
        return {"url": DEFAULT_URL, "key": ""}


def read_mode(path="/run/eternalos/mode"):
    """"3ds" | "ds" | "dsi": the running mode (written by the mode switch); 3ds when the file is absent."""
    try:
        v = open(path).read().strip().lower()
        if v == "twilight": return "dsi"     # TWiLight Menu++ is DSi mode on melonDS: reports (and their server) know three systems
        return v if v in MODES else "3ds"
    except OSError:
        return "3ds"


# ---- the reporter ----------------------------------------------------------------------------------------------------------------
class Reports:
    def __init__(self, store, profile, release, dir, units=(), files=(), journal=None, grab=None, outputs=(), http=None, now=time.time,
                 names=None, ssids=None, deny=None, channel=None, mode=None, url=DEFAULT_URL, key="", tail=500, max_bytes=MAX_BYTES):
        self.store, self.profile, self.release, self.dir = store, profile or {}, release or {}, dir
        self.units, self.files = list(units), list(files)
        self.journal = journal or (lambda u, n: "")
        self.grab, self.outputs = grab or (lambda o, p: None), list(outputs)
        self.http, self.now = http or UrlHttp(), now
        self.names, self.ssids = names or (lambda: []), ssids or (lambda: [])
        self.deny = deny or ra_secrets
        self.channel, self.mode = channel or (lambda: ""), mode or (lambda: "3ds")
        self.url, self.key, self.tail, self.max_bytes = url.rstrip("/"), key, tail, max_bytes
        self.category, self.screenshots = "bug", True
        self.lock = threading.Lock()
        self.shots = {}

    # -- state
    def queue_dir(self):
        return os.path.join(self.dir, "queue")

    def install_id(self):
        p = os.path.join(self.dir, "install-id")
        try:
            v = open(p).read().strip()
            if _UUID.match(v):
                return v
        except OSError:
            pass
        os.makedirs(self.dir, exist_ok=True)
        v = str(uuid.uuid4())
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(v)
        os.chmod(p, 0o600)
        return v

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
        """(zip bytes, meta). Screenshots are left out when `shots` is false, none were taken, or the bundle would pass the size cap.
        `auto` (crashes.py) makes it an automatic report: {kind: crash|error|boot, signature, count, summary, backtrace?, logs: {name: scrubbed text},
        record: {...}}; its text is already scrubbed, it has no screenshots and no note, and the manifest, `device.json` and the upload say so."""
        if category not in CATEGORIES and not (auto and category in AUTO_CATEGORIES):
            raise ValueError("bad_category")
        games, ssids, deny = self.names(), self.ssids(), self.deny()
        sc = lambda s: scrub(s, games, ssids, deny)  # noqa: E731
        code = new_code()
        entries = {}  # section -> {name: bytes}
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
        entries["logs"] = logs
        dev = {"name": "eternalos", "version": str(self.release.get("version", "dev")), "build": self.release.get("build", 0),
               "channel": self.channel() or "", "model": str(self.profile.get("name") or ""), "mode": mode if mode in MODES else self.mode()}
        entries["device"] = {"device.json": json.dumps(dev, indent=1).encode()}
        vals = {k: v for k, v in self.store.values.items() if isinstance(v, (bool, int))}
        entries["settings"] = {"settings.json": json.dumps({"keys": sorted(self.store.values), "values": vals}, indent=1).encode()}
        clean = scrub_note(note, games, ssids, deny)
        entries["note"] = {"note.txt": clean.encode()} if clean else {}
        extra = {"kind": "user", "source": "device", "auto": False, "signature": "", "count": 1}
        if auto:
            extra = {"kind": auto["kind"], "source": "device", "auto": True, "signature": str(auto["signature"])[:160], "count": int(auto.get("count", 1))}
            crash = {"crash/summary.txt": sc(auto.get("summary", "")).encode()}
            if auto.get("backtrace"):
                crash["crash/backtrace.txt"] = sc(auto["backtrace"]).encode()
            if auto.get("record"):
                crash["crash/record.json"] = json.dumps(auto["record"], indent=1).encode()
            entries["crash"] = crash
        pics = {"screenshots/%s.jpg" % k: v for k, v in sorted(self.shots.items())} if shots else {}
        entries["screenshots"] = pics
        data = self._zip(code, category, dev, entries, extra)
        if len(data) > self.max_bytes and pics:
            entries["screenshots"] = {}
            data = self._zip(code, category, dev, entries, extra)
        sections = [s for s, files in entries.items() if files]
        return data, {"code": code, "category": category, "sections": sections, "note": clean, "mode": dev["mode"],
                      "app_version": "eternalos " + dev["version"], "device_model": dev["model"], "build_type": dev["channel"], **extra}

    def _zip(self, code, category, dev, entries, extra=None):
        kept = {s: f for s, f in entries.items() if f}
        manifest = {"format": "kdreport", "version": 1, "code": code, "created": int(self.now() * 1000), "category": category,
                    "app": {"name": "eternalos", "version": dev["version"], "build": str(dev["build"]), "channel": dev["channel"]},
                    "device": {"model": dev["model"], "mode": dev["mode"]},
                    "sections": [{"id": s, "files": [{"name": n, "bytes": len(b), "sha256": hashlib.sha256(b).hexdigest()} for n, b in f.items()]}
                                 for s, f in kept.items()],
                    "redaction": {"rules": "v1"}, "consent": {"sections": list(kept)}}
        if extra:
            manifest.update({k: extra[k] for k in ("kind", "source", "auto", "signature", "count")})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("manifest.json", json.dumps(manifest))
            for f in kept.values():
                for n, b in f.items():
                    z.writestr(n, b)
        return buf.getvalue()

    # -- upload
    def _headers(self):
        return {"apikey": self.key} if self.key else {}

    def upload(self, data, meta):
        """prepare -> PUT -> finish. Returns the stored code. Raises OSError (try again later) or Refused (never will work)."""
        install = self.install_id()
        st, r = self.http.post_json(self.url + "/functions/v1/diag-report", self._headers(), {
            "action": "prepare", "install_id": install, "category": meta["category"], "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(), "app_version": meta["app_version"], "device_model": meta["device_model"],
            "build_type": meta["build_type"], "note": meta["note"], "sections": meta["sections"], "code": meta["code"],
            "kind": meta.get("kind", "user"), "source": meta.get("source", "device"), "auto": bool(meta.get("auto", False)),
            "signature": meta.get("signature", ""), "count": int(meta.get("count", 1))})
        self._check(st, r)
        code, path, token = r.get("code"), r.get("path"), r.get("token")
        if not (code and path and token):
            raise OSError("prepare: bad reply")
        h = dict(self._headers(), **{"x-upsert": "true", "content-type": "application/zip"})
        st = self.http.put("%s/storage/v1/object/upload/sign/diag-reports/%s?token=%s" % (self.url, path, token), h, data)
        if st < 200 or st > 299:
            raise OSError("upload %d" % st)
        st, r = self.http.post_json(self.url + "/functions/v1/diag-report", self._headers(), {"action": "finish", "install_id": install, "code": code})
        self._check(st, r)
        return code

    @staticmethod
    def _check(st, r):
        if 200 <= st < 300:
            return
        if st >= 500 or st in (408, 422, 429):   # busy, over today's limit, a late upload: the queue tries again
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
