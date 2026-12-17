"""Protocol v2 command dispatch for the running OS (installer/PROTOCOL.md). Pure bytes in, bytes out: no USB here, so
the same code runs under the FunctionFS daemon, the unit tests and a socket test rig."""
import json
import os
import re
import struct
import sys

from saves.errors import SavesError
from themes.errors import ThemesError

from .files import FileService
from .wire import (CAP_FILES, CAP_WIFI, CMD, ERR, HEADER, MAGIC, MODE_RUNNING, REPLY_ERR, REPLY_OK, VERSION, ProtocolError,
                   crc32, decode, encode, error_payload)

try:  # failures of the bridge become crash reports (sysbridge/crashwatch.py); the unit tests may run without it
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sysbridge"))
    import crashwatch
except ImportError:  # pragma: no cover
    crashwatch = None

NET = ("wifi", "usbnet")   # the transports that are WebSockets (usbbridge/wifi.py): HELLO caps bit 2, no install verbs
MAX_CHUNK = 256 * 1024
FAILS = {"IO": "io", "VERIFY": "verify"}   # the codes that are the device's fault; a refused file, a full card or a bad path are answers
UNKNOWN = 0xFFFFFFFFFFFFFFFF
CRASH_CODE = crashwatch.CODE if crashwatch else None   # the one definition (sysbridge/crashwatch.py)


def _json(payload):
    try:
        o = json.loads(payload.decode("utf-8")) if payload else {}
    except (ValueError, UnicodeDecodeError):
        raise ProtocolError(ERR["BAD_REQUEST"], "request is not JSON")
    if not isinstance(o, dict):
        raise ProtocolError(ERR["BAD_REQUEST"], "request must be an object")
    return o


def _jr(o):
    return json.dumps(o, separators=(",", ":")).encode("utf-8")


def _int(o, k, default=None, lo=0):
    v = o.get(k, default)
    if isinstance(v, bool) or not isinstance(v, int) or v < lo:
        raise ProtocolError(ERR["BAD_REQUEST"], "bad field " + k)
    return v


class Bridge:
    def __init__(self, files: FileService, info_fn, max_chunk=MAX_CHUNK, saves=None, homes_fn=None, crash_fn=None, music=None, transport="usb", manage_fn=None, themes=None, storage=None, classic_fn=None, art_fn=None):
        self.files, self.info_fn, self.max_chunk, self.saves, self.homes_fn, self.music = files, info_fn, max_chunk, saves, homes_fn, music
        self.manage_fn = manage_fn
        self.transport = transport  # "usb" (the FunctionFS daemon) or "wifi" (usbbridge/wifi.py): HELLO caps and INFO say which; install verbs are refused on Wi-Fi
        self.art_fn = art_fn  # callable(offset, limit, include_all) -> dict: games with the art slots they lack (games/library.py art_status), None = not offered
        self.classic_fn = classic_fn  # callable() -> dict: sysbridge's classic.bios (usbd.py), None = not offered
        self.storage = storage  # storage.StorageReport or None (STORAGE, read-only sizes)
        self.themes = themes  # themes.api.ThemesApi or None (docs/themes.md)
        self.crash_fn = crash_fn  # callable(sysbridge cmd) -> dict: crashes.list / logs.bundle over sysbridge's socket (usbd.py), None = not offered

    def manage_urls(self):
        """Where this device serves the Connect manage app (usbbridge/wifi.py), for the link this bridge answers on; [] when nowhere."""
        try:
            return list(self.manage_fn()) if self.manage_fn else []
        except Exception:  # a status read must never break HELLO
            return []

    def hello(self):
        """32 fixed bytes, then (when the device serves the manage app on this link) a JSON object {"manage_urls": [...]}: old clients read only the first 32."""
        free = UNKNOWN
        fixed = struct.pack("<IIQQII", VERSION, self.max_chunk, 0, free, MODE_RUNNING, CAP_FILES | (CAP_WIFI if self.transport in NET else 0))
        urls = self.manage_urls()
        return fixed + _jr({"manage_urls": urls}) if urls else fixed

    def handle(self, cmd, p):
        f = self.files
        if cmd == CMD["HELLO"]:
            return self.hello()
        if cmd == CMD["INFO"]:
            info = dict(self.info_fn())
            info.update(proto=VERSION, transport=self.transport, manage_urls=self.manage_urls(), max_chunk=self.max_chunk, saves=self.saves is not None, music=self.music is not None, storage=self.storage is not None, classic=self.classic_fn is not None, art=self.art_fn is not None, themes=self.themes is not None,
                        roots=[{"name": n, "readonly": r["readonly"]} for n, r in f.roots.items()])
            return _jr(info)
        if cmd == CMD["LIST"]:
            o = _json(p)
            return _jr(f.list(o.get("root"), o.get("path", ""), _int(o, "offset", 0), _int(o, "limit", 128, 1)))
        if cmd == CMD["STAT"]:
            o = _json(p)
            return _jr(f.stat(o.get("root"), o.get("path", "")))
        if cmd == CMD["FREE"]:
            return _jr(f.free(_json(p).get("root")))
        if cmd == CMD["GET"]:
            o = _json(p)
            data, size = f.read(o.get("root"), o.get("path"), _int(o, "offset", 0), min(_int(o, "length", self.max_chunk), self.max_chunk))
            return struct.pack("<Q", size) + data
        if cmd == CMD["DELETE"]:
            o = _json(p)
            f.delete(o.get("root"), o.get("path"))
            return b""
        if cmd == CMD["PUT_BEGIN"]:
            o = _json(p)
            h, c = f.put_begin(o.get("root"), o.get("path"), _int(o, "size"), _int(o, "crc"), o.get("overwrite") is True,
                               resume=o.get("resume") is True)
            return struct.pack("<IQ", h, c)
        if cmd == CMD["PUT_CHUNK"]:
            if len(p) < 12 or len(p) - 12 > self.max_chunk:
                raise ProtocolError(ERR["BAD_REQUEST"], "bad chunk")
            h, off = struct.unpack_from("<IQ", p)
            return struct.pack("<Q", f.put_chunk(h, off, p[12:]))
        if cmd == CMD["PUT_END"]:
            if len(p) != 4:
                raise ProtocolError(ERR["BAD_REQUEST"], "bad request")
            return struct.pack("<Q", f.put_end(struct.unpack("<I", p)[0])["size"])
        if cmd == CMD["SAVES"]:
            return self.saves_cmd(p)
        if cmd == CMD["HOMES"]:  # read-only; recomputed on every request, so a home whose files just arrived is already on
            if self.homes_fn is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no homes on this device")
            return _jr(self.homes_fn())
        if cmd == CMD["MUSIC"]:
            if self.music is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no music library on this device")
            if _json(p).get("cmd") != "music.status":
                raise ProtocolError(ERR["BAD_REQUEST"], "not a music command")
            return _jr(self.music.status())
        if cmd == CMD["CLASSIC"]:  # read-only: which older consoles need a BIOS file and whether it is on the card (file names and counts only)
            if self.classic_fn is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no older-console games on this device")
            _json(p)   # an empty request or an object; anything else is BAD_REQUEST
            try:
                return _jr(self.classic_fn())
            except (OSError, ValueError):
                raise ProtocolError(ERR["IO"], "classic status unavailable")
        if cmd == CMD["ART"]:  # read-only: which games lack which art slot (ids, system, title); the art itself goes in with PUT into the `art` root
            if self.art_fn is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no art root on this device")
            o = _json(p) if p else {}
            limit, every = _int(o, "limit", 200, 1), o.get("all", False)
            if limit > 500 or not isinstance(every, bool):
                raise ProtocolError(ERR["BAD_REQUEST"], "bad field limit or all")
            try:
                return _jr(self.art_fn(offset=_int(o, "offset", 0), limit=limit, include_all=every))
            except (OSError, ValueError):
                raise ProtocolError(ERR["IO"], "games index unavailable")
        if cmd == CMD["STORAGE"]:  # read-only: sizes by category, never file contents (usbbridge/storage.py)
            if self.storage is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no storage report on this device")
            o = _json(p) if p else {}
            top = _int(o, "top", 10, 1)
            if top > 20:
                raise ProtocolError(ERR["BAD_REQUEST"], "bad field top")
            return _jr(self.storage.report(top))
        if cmd == CMD["THEMES"]:
            return self.themes_cmd(p)
        if cmd in (CMD["CRASHES"], CMD["LOGS"]):  # read-only; LOGS is only ever sent by Connect after the user said yes
            if self.crash_fn is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no crash reports on this device")
            try:
                return _jr(self.crash_fn("crashes.list" if cmd == CMD["CRASHES"] else "logs.bundle"))
            except (OSError, ValueError):
                raise ProtocolError(ERR["IO"], "crash reports unavailable")
        if cmd == CMD["CRASH_SEND"]:  # the one write verb of the crash records: the applet's Send for a named record (docs/crash-reports.md)
            if self.crash_fn is None:
                raise ProtocolError(ERR["UNSUPPORTED"], "no crash reports on this device")
            o = _json(p)
            code, logs = o.get("id"), o.get("include_logs")
            if not (isinstance(code, str) and CRASH_CODE and CRASH_CODE.match(code)) or not isinstance(logs, bool):
                raise ProtocolError(ERR["BAD_REQUEST"], "need {id: report code, include_logs: bool}")
            try:
                return _jr(self.crash_fn("crashes.send_one", {"code": code, "include_logs": logs}))
            except ValueError as e:
                raise ProtocolError(ERR["NOT_FOUND"] if str(e) == "not_found" else ERR["BAD_REQUEST"] if str(e) == "bad_value" else ERR["IO"], "crash send failed")
            except OSError:
                raise ProtocolError(ERR["IO"], "crash reports unavailable")
        if cmd in (CMD["BEGIN"], CMD["CHUNK"], CMD["END_ENTRY"], CMD["DONE"], CMD["ABORT"]):
            if self.transport in NET:
                raise ProtocolError(ERR["USB_ONLY"], "installing is only done over the USB cable")
            raise ProtocolError(ERR["UNSUPPORTED"], "install commands are only served by the installer loader")
        raise ProtocolError(ERR["UNSUPPORTED"], "unknown command")

    SAVES_ERR = {"no_space": "NO_SPACE", "not_found": "NOT_FOUND", "bad_request": "BAD_REQUEST", "bad_archive": "BAD_REQUEST",
                 "damaged": "VERIFY", "busy": "BAD_STATE"}

    def saves_cmd(self, p):
        """{cmd: "saves.export" | "saves.import" | "saves.list" | "saves.restore" | "saves.backup", ...args}: saves/api.py. Export and
        import move the zip through the `transfer` root with the ordinary GET / PUT verbs."""
        if self.saves is None:
            raise ProtocolError(ERR["UNSUPPORTED"], "no saves service on this device")
        o = _json(p)
        cmd = o.get("cmd")
        if not isinstance(cmd, str) or not cmd.startswith("saves."):
            raise ProtocolError(ERR["BAD_REQUEST"], "not a saves command")
        try:
            return _jr(self.saves.handle(cmd, o))
        except SavesError as e:
            raise ProtocolError(ERR[self.SAVES_ERR.get(e.code, "IO")], "%s: %s" % (e.code, e.detail))

    THEMES_ERR = {"not_found": "NOT_FOUND", "bad_request": "BAD_REQUEST", "bad_package": "BAD_REQUEST", "library_full": "BAD_REQUEST",
                  "no_space": "NO_SPACE", "busy": "BAD_STATE", "no_home": "BAD_STATE", "no_theme_extdata": "BAD_STATE"}

    def themes_cmd(self, p):
        """{cmd: "themes.list" | "themes.install" | "themes.activate" | "themes.reset" | "themes.remove" | "themes.preview", ...args}: themes/api.py.
        Packages go to the `transfer` root with the ordinary PUT verbs first."""
        if self.themes is None:
            raise ProtocolError(ERR["UNSUPPORTED"], "no themes on this device")
        o = _json(p)
        cmd = o.get("cmd")
        if not isinstance(cmd, str) or not cmd.startswith("themes."):
            raise ProtocolError(ERR["BAD_REQUEST"], "not a themes command")
        try:
            return _jr(self.themes.handle(cmd, o))
        except ThemesError as e:
            raise ProtocolError(ERR[self.THEMES_ERR.get(e.code, "IO")], str(e)[:200])

    def process(self, msg):
        """One request transfer -> one reply transfer (always: errors are replies too)."""
        seq = struct.unpack_from("<H", msg, 6)[0] if len(msg) >= HEADER and struct.unpack_from("<I", msg)[0] == MAGIC else 0
        try:
            cmd, seq, payload = decode(msg)
            return encode(cmd | REPLY_OK, seq, self.handle(cmd, payload))
        except ProtocolError as e:
            self._note(seq, e.code)
            return encode(REPLY_ERR, seq, error_payload(e.code, e.message, e.aux))
        except OSError as e:
            self._note(seq, ERR["IO"])
            return encode(REPLY_ERR, seq, error_payload(ERR["IO"], e.strerror or "i/o error"))

    def _note(self, seq, code):
        """A write error or a failed verify on the bridge is reported (docs/crash-reports.md); everything else the host did wrong is not."""
        name = {v: k for k, v in ERR.items()}.get(code)
        if crashwatch is not None and name in FAILS and not os.environ.get("ETERNALOS_NO_CRASH_EVENTS"):
            crashwatch.record_error("usbd", "bridge", FAILS[name])

    def disconnect(self):
        self.files.abandon_all()
