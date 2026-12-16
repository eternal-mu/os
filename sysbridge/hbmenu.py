"""The Homebrew Launcher (devkitPro hbmenu) behind the "3DS apps" home, and its verified updater (docs/homebrew.md).

Two copies: the image's (`<factory>/boot.3dsx` + `VERSION`, read-only) and the card's (`<root>/boot.3dsx`, written here) which shadows it.
Our hb:ldr Azahar patch emulates a loader interface, so a new upstream release can break launching: the device never asks upstream what is new.
It follows the signed OTA manifest's `components.hbmenu` entry, which is written only after tests/homebrew/verify-hbmenu.sh passed that release.

Rules (the swap is destructive: it replaces what the home boots):
  * refuse while the 3DS apps home runs; nothing is downloaded, nothing is touched;
  * the bytes must match the manifest's size and sha256 and be a 3DSX, in memory, before one file is written;
  * one atomic `os.replace` puts the new launcher in place; the one it replaces is kept in `previous/` for `rollback`;
  * a crash or an error at any point leaves the old launcher (or none, i.e. the image's) in place, and temp files are swept at the next call;
  * never a downgrade, never through a symlink.
Errors are `HbmenuError.code`s (sysbridge replies with them): home_running, no_update, bad_size, bad_hash, bad_file, network, write_failed,
unsafe, busy, no_previous."""
import hashlib
import json
import os
import re
import threading

try:
    from ota.errors import OtaError
except ImportError:  # run from sysbridge/ on its own
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    from ota.errors import OtaError

MAX_BYTES = 8 * 1024 * 1024
MAGIC = b"3DSX"
NAME = "hbmenu"
_HEX = re.compile(r"^[0-9a-f]{64}$")
_VER = re.compile(r"^v?(\d{1,4})((?:\.\d{1,4}){0,3})$")


class HbmenuError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


def parse_version(v):
    """"v2.4.4" -> (2, 4, 4); None for anything that is not a plain dotted number (so a bad manifest string can never order as newer)."""
    m = _VER.match(v) if isinstance(v, str) else None
    return tuple(int(x) for x in ((m.group(1) + m.group(2)).split("."))) if m else None


def _sha(b): return hashlib.sha256(b).hexdigest()


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read(MAX_BYTES + 1)
    except OSError:
        return None


def _plain(path):
    """A regular file that is not a symlink (a card can hold anything)."""
    return os.path.isfile(path) and not os.path.islink(path)


class EngineSource:
    """The OTA engine as the updater's source: the last verified manifest's hbmenu entry and the bytes behind it (ota/engine.py)."""
    def __init__(self, engine): self.e = engine
    def refresh(self): self.e.check()
    def component(self, name): return self.e.component(name)
    def fetch(self, entry, limit): return self.e.fetch_component(entry, limit)


class Hbmenu:
    def __init__(self, root, factory, source, running=lambda: False):
        """root: `<storage>/eternalos/system/hbmenu` (card copy). factory: the image's hbmenu dir. source: refresh() / component(name) / fetch(entry, limit).
        running: True while the 3DS apps home is the running system."""
        self.root, self.factory, self.source, self.running = root, factory, source, running
        self.lock = threading.Lock()

    # ---- paths ----
    def _cur(self): return os.path.join(self.root, "boot.3dsx")
    def _prev(self): return os.path.join(self.root, "previous", "boot.3dsx")
    def _map(self): return os.path.join(self.root, "versions.json")

    # ---- what is installed ----
    def _versions(self):
        try:
            with open(self._map()) as f:
                d = json.load(f)
            return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _factory_version(self):
        try:
            with open(os.path.join(self.factory, "VERSION")) as f:
                v = f.read().strip()
            return v if parse_version(v) else "unknown"
        except OSError:
            return "unknown"

    def _version_of(self, data):
        return self._versions().get(_sha(data)) or ("unknown" if data is not None else None)

    def _installed(self):
        """(version, source) of what the home boots: the card's copy, else the image's, else nothing."""
        if _plain(self._cur()):
            d = _read(self._cur())
            if d and d[:4] == MAGIC and len(d) <= MAX_BYTES:
                return self._version_of(d), "card"
        fb = os.path.join(self.factory, "boot.3dsx")
        if _plain(fb):
            return self._factory_version(), "image"
        return None, "none"

    def _previous(self):
        d = _read(self._prev()) if _plain(self._prev()) else None
        return self._version_of(d) if d and d[:4] == MAGIC else None

    def _offer(self):
        """The manifest's hbmenu entry if it is well formed, else None."""
        try:
            e = self.source.component(NAME)
        except OtaError:
            return None
        if not isinstance(e, dict):
            return None
        v, size, sha, url = e.get("version"), e.get("size"), e.get("sha256"), e.get("url")
        if parse_version(v) is None or not isinstance(url, str) or not url or not isinstance(sha, str) or not _HEX.match(sha.lower()):
            return None
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
            return None
        return dict(e, sha256=sha.lower())

    def status(self, refresh=False):
        if refresh:
            self._refresh()
        ver, src = self._installed()
        offer = self._offer()
        newer = bool(offer and (parse_version(ver) is None or parse_version(offer["version"]) > parse_version(ver)))
        return {"installed": ver, "source": src, "available": offer["version"] if offer else None, "update": newer,
                "previous": self._previous(), "running": bool(self.running()),
                "summary": "%s, %s ready" % (ver or "none", offer["version"]) if newer else (ver or "none")}

    def _refresh(self):
        try:
            self.source.refresh()
        except OtaError as e:
            raise HbmenuError(e.code)

    # ---- update ----
    def update(self):
        if not self.lock.acquire(blocking=False):
            raise HbmenuError("busy")
        try:
            if self.running():
                raise HbmenuError("home_running")
            self._check_root()
            self._sweep()
            self._refresh()
            offer = self._offer()
            ver, _ = self._installed()
            if not offer or (parse_version(ver) is not None and parse_version(offer["version"]) <= parse_version(ver)):
                raise HbmenuError("no_update")
            if offer["size"] > MAX_BYTES:
                raise HbmenuError("bad_size", "too large")
            try:
                data = self.source.fetch(offer, MAX_BYTES)
            except OtaError as e:
                raise HbmenuError(e.code)
            except OSError as e:
                raise HbmenuError("network", str(e))
            if len(data) != offer["size"]:
                raise HbmenuError("bad_size", f"{len(data)} != {offer['size']}")
            if _sha(data) != offer["sha256"]:
                raise HbmenuError("bad_hash")
            if data[:4] != MAGIC:
                raise HbmenuError("bad_file", "not a 3DSX")
            self._install(data, offer["version"])
            return {"installed": offer["version"]}
        finally:
            self.lock.release()

    def _check_root(self):
        """The card copy lives in one directory we own; a symlink anywhere on it is never followed or written through."""
        for p in (self.root, os.path.dirname(self.root), self._cur(), os.path.dirname(self._prev()), self._prev()):
            if os.path.islink(p):
                raise HbmenuError("unsafe", p)

    def _sweep(self):
        for d in (self.root, os.path.dirname(self._prev())):
            try:
                names = os.listdir(d)
            except OSError:
                continue
            for n in names:
                p = os.path.join(d, n)
                if n.startswith(".") and os.path.isfile(p) and not os.path.islink(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass

    def _write(self, path, data):
        """tmp file next to `path`, fsynced, then os.replace: all or nothing."""
        tmp = os.path.join(os.path.dirname(path), "." + os.path.basename(path) + ".new")
        try:
            with open(tmp, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except OSError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise HbmenuError("write_failed", str(e))

    def _record(self, data, version):
        m = self._versions()
        m[_sha(data)] = version
        self._write(self._map(), json.dumps(m, sort_keys=True).encode())

    def _install(self, data, version):
        try:
            os.makedirs(os.path.dirname(self._prev()), exist_ok=True)
        except OSError as e:
            raise HbmenuError("write_failed", str(e))
        self._check_root()
        self._record(data, version)
        old = _read(self._cur()) if _plain(self._cur()) else None
        if old and old[:4] == MAGIC and len(old) <= MAX_BYTES:
            self._write(self._prev(), old)       # the one being replaced stays for rollback
        elif os.path.lexists(self._cur()):
            raise HbmenuError("unsafe", "boot.3dsx is not a plain file")
        self._write(self._cur(), data)           # the one atomic step

    # ---- rollback ----
    def rollback(self):
        if not self.lock.acquire(blocking=False):
            raise HbmenuError("busy")
        try:
            if self.running():
                raise HbmenuError("home_running")
            self._check_root()
            self._sweep()
            prev = _read(self._prev()) if _plain(self._prev()) else None
            if prev is not None:
                if prev[:4] != MAGIC or len(prev) > MAX_BYTES:
                    raise HbmenuError("bad_file", "previous launcher is damaged")
                self._write(self._cur(), prev)
                try:
                    os.remove(self._prev())
                except OSError:
                    pass
            elif _plain(self._cur()) and _plain(os.path.join(self.factory, "boot.3dsx")):
                os.remove(self._cur())           # back to the image's copy: the only delete here, and only this one fixed path
            else:
                raise HbmenuError("no_previous")
            ver, _ = self._installed()
            return {"installed": ver}
        finally:
            self.lock.release()
