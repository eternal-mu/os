"""What the user changes inside a home reaches the host (docs/home-settings.md).

`HomeSync.sync(home)` reads that home's own settings files (the 3DS config savegame, the DS/DSi firmware work copy, the DSi TWLCFG), finds what the
home changed since the last look, and
  - sets the store's user.* keys when the home's write is newer than the key's last set (last write wins; the store keeps a stamp per key),
  - joins a Wi-Fi connection the user saved in the DS or DSi menu (same path as `wifi.join`, which the PSP home will use too).
It runs after a home stops (modes/common/runtime.py), before a home starts, and, for the 3DS and DS/DSi firmware files that are readable while the
emulator runs, from a poll thread. The first look at a home is only a baseline: nothing is applied from it.

Fail safe: a missing, empty or malformed guest file changes nothing (logged, no value in the log). A password is never kept: the baseline holds a
keyed hash (a 0600 key file beside the state file) of each access point, and nothing here logs or returns one. The baseline is saved after the store
write, so a crash in between replays the change (idempotent) instead of losing it."""
import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "modes", "common"))
sys.path.insert(0, "/opt/eternalos/modes/common")
import guestcfg  # noqa: E402
from backends import WifiError  # noqa: E402

HOMES = ("3ds", "ds", "dsi", "psp")     # psp: only in an image built with the PSP home (modes/common/psphome.py); no psp home in modes.json reads as nothing
FIELDS = {"nickname": "user.nickname", "birthday": "user.birthday", "language": "user.language", "colour": "user.colour"}
SECURITIES = ("open", "wep", "wpa", "wpa2")
SLOTS = (1, 2, 3)
_HEX64 = re.compile(r"[0-9a-fA-F]{64}")


def _check_network(ssid, security, passphrase):
    if not isinstance(ssid, str) or not 1 <= len(ssid.encode("utf-8", "replace")) <= 32:
        raise ValueError("bad_value")
    if security not in SECURITIES or not isinstance(passphrase, str):
        raise ValueError("bad_value")
    if security == "open":
        return ""
    if security == "wep":
        ok = 5 <= len(passphrase) <= 26
    else:
        ok = 8 <= len(passphrase) <= 63 or bool(_HEX64.fullmatch(passphrase))
    if not ok or any(ord(c) < 32 or ord(c) == 127 for c in passphrase):
        raise ValueError("bad_value")
    return passphrase


def join_network(wifi, ssid, security, passphrase, hidden=False, connect=True):
    """The one entry for "the user saved this connection in a home" (`wifi.join`; the DS/DSi read-back; the PSP home's network settings later).
    Slot: the one already holding this name, else the first free, else the last (slots are 1..3, NetworkManager profiles eternalos-slotN). A slot that
    already holds exactly this network is not rewritten (a rewrite deletes the profile first). -> {"slot", "linked", "error"?}; bad input raises
    ValueError before anything is touched; a wrong password or no signal is a reported error with the slot kept."""
    passphrase = _check_network(ssid, security, passphrase)
    slot = free = None
    same = False
    for s in SLOTS:
        cur = wifi.slot_get(s)
        if cur.get("configured"):
            if cur.get("ssid") == ssid and slot is None:
                slot, same = s, cur.get("security") == security and cur.get("passphrase", "") == passphrase
        elif free is None:
            free = s
    if slot is None:
        slot = free or SLOTS[-1]
    if not same:
        wifi.slot_set(slot, ssid, security, passphrase, hidden=hidden)
    out = {"slot": slot, "linked": False}
    if connect:
        try:
            wifi.connect(slot)
        except WifiError as e:
            out["error"] = e.code
        st = wifi.status()
        out["linked"] = bool(st.get("linked")) and st.get("ssid") == ssid
    return out


def _write_json(path, doc):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(doc, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class HomeSync:
    def __init__(self, fb, store, state_path, join=None, log=None, spawn=None, now=time.time, psp_ini=None):
        self.fb, self.store, self.path = fb, store, state_path
        self.psp_ini = psp_ini                              # ppsspp.ini of the PSP home; None = from modes.json (_psp_path)
        self.join = join                                    # join(ssid, security, passphrase): the real one stores a slot and connects
        self.log = log or (lambda m: print(m, file=sys.stderr))
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.now, self._lock, self._state, self._key, self._seen = now, threading.Lock(), None, None, {}

    # ---- state (baselines) ----
    def _load_state(self):
        if self._state is None:
            try:
                with open(self.path) as f:
                    d = json.load(f)
                self._state = d if isinstance(d, dict) and isinstance(d.get("homes"), dict) else {"homes": {}}
            except (OSError, ValueError):
                self._state = {"homes": {}}
        return self._state

    def _save_state(self):
        _write_json(self.path, self._state)

    def _hmac_key(self):
        """A device-local key, so the state file never holds anything a password could be guessed from. New key = old tags mean nothing."""
        if self._key is None:
            kp = self.path + ".key"
            try:
                with open(kp, "rb") as f:
                    k = f.read()
            except OSError:
                k = b""
            if len(k) < 32:
                k = os.urandom(32)
                os.makedirs(os.path.dirname(kp) or ".", exist_ok=True)
                fd = os.open(kp + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                with os.fdopen(fd, "wb") as f:
                    f.write(k)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(kp + ".tmp", kp)
                for h in self._load_state()["homes"].values():
                    h["aps"] = None                          # tags made with the lost key: no access point counts as new this time
            self._key = k
        return self._key

    def _tag(self, ap):
        m = "\0".join((ap["ssid"], ap["security"], ap["passphrase"])).encode("utf-8", "replace")
        return hmac.new(self._hmac_key(), m, hashlib.sha256).hexdigest()[:32]

    # ---- reading a home ----
    def _bytes(self, path):
        with open(path, "rb") as f:
            return f.read()

    # ---- the PSP home (one adapter: its settings are ppsspp.ini, read by psphome.ini_fields; its Wi-Fi goes through the control socket, not here)
    def _psp_path(self):
        import modelib, psphome
        return self.psp_ini or psphome.config_path(modelib.load_modes())

    def _read_psp(self):
        import psphome
        path = self._psp_path()
        cur = {}
        for k in psphome.STORE.values():
            try: cur[k] = self.store.get(k)
            except KeyError: pass                               # a shared key this store does not have yet
        fields = psphome.ini_fields(path, cur)
        if fields is None: return None
        fields = {k: v for k, v in fields.items() if k in cur}      # only keys this store has: the shared date/time rows appear here when the store grows them
        return {"fields": fields, "aps": [], "mtime": os.stat(path).st_mtime}

    def _read(self, home, phase):
        """-> {"fields": {store key: value} or None, "aps": [access points], "mtime": float} or None when nothing could be read."""
        fb = self.fb
        out = {"fields": None, "aps": [], "mtime": 0.0}
        try:
            if home == "psp": return self._read_psp()
            path, _ = fb._guest(home)
            if home == "3ds":
                r = guestcfg.cfg_read(self._bytes(path))
                out["mtime"] = os.stat(path).st_mtime
                out["fields"] = r if r["done"] else None
            elif home == "ds":
                r = guestcfg.fw_read(self._bytes(path))
                out["mtime"] = os.stat(path).st_mtime
                out["fields"], out["aps"] = (r if r["done"] else None), r["wifi"]
            else:
                if os.path.isfile(path):
                    out["aps"] = guestcfg.fw_access_points(self._bytes(path))
                    out["mtime"] = os.stat(path).st_mtime
                nand = os.path.join(fb.storage, "state", "dsi", "nand.bin")
                if phase != "poll" and os.path.isfile(nand):           # TWLCFG lives in the NAND melonDS holds open while it runs
                    r = guestcfg.twl_read(*fb._twl())
                    out["fields"] = r if r["done"] else None
                    out["fields_mtime"] = os.stat(nand).st_mtime
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, guestcfg.FormatError) as e:
            self.log("homesync: %s settings not read (%s)" % (home, type(e).__name__))
            return None
        return out

    @staticmethod
    def _fields(r):
        f = r or {}
        v = {"nickname": f.get("nickname"), "birthday": f.get("birthday"), "language": f.get("language"), "colour": f.get("colour")}
        out = {FIELDS[k]: x for k, x in v.items() if x is not None}
        out.update({k: x for k, x in f.items() if "." in k and x is not None})      # already store keys (the PSP home's: zone, formats)
        return out

    # ---- the sync ----
    def sync(self, home, phase="stop"):
        """phase: "stop" (the home just stopped), "start" (about to start), "poll" (running: no NAND read). -> {"changed": [keys], "wifi": ssid|None, "baseline": bool}"""
        if home not in HOMES:
            raise ValueError("bad_value")
        res = {"changed": [], "wifi": None, "baseline": False}
        with self._lock:
            o = self.fb.onboard_status()
            if o.get("home") == home and o.get("state") in ("pending", "armed"):
                return res                                   # its first run is being read back by firstboot.onboard_sync
            got = self._read(home, phase)
            if got is None:
                return res
            st = self._load_state()["homes"]
            self._hmac_key()                                 # before any baseline is written, so a baseline always has its key
            base = st.get(home)
            read = got["fields"] is not None              # TWLCFG is not read while melonDS runs; an unfinished first run is not a settings file
            fields = self._fields(got["fields"])
            tags = [self._tag(ap) for ap in got["aps"]]
            if base is None:
                st[home] = {"fields": fields if read else None, "aps": tags}
                self._save_state()
                res["baseline"] = True
                return res
            bf, ts = base.get("fields"), got.get("fields_mtime", got["mtime"])
            for key, val in (fields.items() if bf is not None else ()):   # fields never baselined (first read of them) apply nothing
                if bf.get(key) == val or val == self.store.get(key) or ts <= self.store.stamp(key):
                    continue
                try:
                    self.store.set_many({key: val}, ts=ts)
                except ValueError:
                    self.log("homesync: %s value for %s refused" % (home, key))
                    continue
                res["changed"].append(key)
            new = [ap for ap, t in zip(got["aps"], tags) if t not in base["aps"]] if base.get("aps") is not None else []
            st[home] = {"fields": (dict(bf or {}, **fields) if bf is not None else (fields if read else None)) if read or bf is not None else None,
                        "aps": tags}
            self._save_state()                               # after the store write: a crash before here replays the change
            for ap in new:
                res["wifi"] = ap["ssid"]
                self.spawn(lambda ap=ap: self._join(ap))
            return res

    def _join(self, ap):
        try:
            if self.join:
                self.join(ap["ssid"], ap["security"], ap["passphrase"])
        except (WifiError, ValueError, OSError) as e:
            self.log("homesync: connection not joined (%s)" % (getattr(e, "code", None) or type(e).__name__))

    # ---- poll ----
    def _stamp(self, home):
        try:
            return os.stat(self._psp_path() if home == "psp" else self.fb._guest(home)[0]).st_mtime
        except (OSError, ValueError, KeyError, ImportError):
            return None

    def poll(self, home):
        """One poll tick for the running home: a sync only when its file changed since the last tick. -> True when it synced."""
        m = self._stamp(home)
        if m is None or self._seen.get(home) == m:
            self._seen.setdefault(home, m)
            return False
        self._seen[home] = m
        self.sync(home, phase="poll")
        return True


def run_poll(hs, read_mode, sleep=time.sleep, every=5.0, stop=lambda: False):
    """While a home runs, its settings file is checked every few seconds (a stat), so a Wi-Fi connection saved in a menu is joined at once."""
    while not stop():
        try:
            m = read_mode()
            if m in HOMES:
                hs.poll(m)
        except Exception as e:  # noqa: BLE001 (a bad file never ends the thread)
            hs.log("homesync: poll failed (%s)" % type(e).__name__)
        sleep(every)
