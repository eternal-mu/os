"""One set of settings for the handheld and every home, both ways (docs/home-settings.md).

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
import math
import os
import re
import stat
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "modes", "common"))
sys.path.insert(0, "/opt/eternalos/modes/common")
import guestcfg  # noqa: E402
import safeio  # noqa: E402
import othercfg  # noqa: E402
from backends import WifiError  # noqa: E402
from firstboot import zone_ok  # noqa: E402

READ_MAX = 1 << 20          # the homes' settings files are well under this (a DS firmware is 256 KiB)
MTIME_SLACK = 300          # seconds a stamp may be ahead of this clock (SR-22)
HOMES = ("3ds", "ds", "dsi", "psp", "other")     # psp: only a device that lists `psp-home` has the home (modes/common/psphome.py, tools/home_gate.py); no psp home in modes.json reads as nothing; other: its files only exist on a device with `other-home` and the user's own firmware, none = nothing read
OTHER_MLC, OTHER_SETTINGS = "system/other/mlc01", "states/other/config/Other/settings.xml"     # under the storage root (otherhome.mlc_path, otherhome.state_root)
FIELDS = {"nickname": "user.nickname", "birthday": "user.birthday", "language": "user.language", "colour": "user.colour"}
SHARED = dict(FIELDS, zone="time.zone", time_format="time.format", date_format="time.dateformat")   # what `apply` takes (the PSP home and later homes)
LANG_ID = {v: k for k, v in guestcfg.LANG.items()}
EPOCH_MIN, EPOCH_MAX = 946684800, 4102444800                  # 2000-01-01 .. 2100-01-01: a home's clock outside this is nonsense, not a setting
MIN_STEP_S, MAX_STEP_S = 10, 10 * 365 * 86400                  # a change of less than 10 s is noise; more than 10 years is a broken file
HOME_NAME = re.compile(r"[a-z0-9]{1,16}")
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
    def __init__(self, fb, store, state_path, join=None, log=None, spawn=None, now=time.time, psp_ini=None, wifi=None, clock=None, on_apply=None, running=None):
        self.fb, self.store, self.path = fb, store, state_path
        self.psp_ini = psp_ini                              # ppsspp.ini of the PSP home; None = from modes.json (_psp_path)
        self.join = join                                    # join(ssid, security, passphrase): the real one stores a slot and connects
        self.log = log or (lambda m: print(m, file=sys.stderr))
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True).start())
        self.wifi, self.clock = wifi, clock                 # the handheld's saved networks (slot_get/slot_set), its clock (get/set/ntp_on)
        self.on_apply = on_apply                            # on_apply(key, value) after a store key changed from a home (sysbridge's own side effects, e.g. the zone)
        self.running = running or (lambda: None)            # the home that runs now: its files are never written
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

    def note_clock(self, ts=None):
        """EternalOS Settings (or Connect) just set the clock: a home's clock change older than this is not applied."""
        with self._lock:
            self._load_state()["clock_at"] = float(ts if ts is not None else self.now())
            self._save_state()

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
        return safeio.read_bounded(path, READ_MAX)   # kiosk owns these folders: no link, no pipe, no huge file (SR-19)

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
        fields = {k: v for k, v in fields.items() if k in cur}      # only keys this store has
        return {"fields": fields, "aps": [], "mtime": os.stat(path).st_mtime, "offset": None}

    # ---- the Other home (docs/home-settings.md): the account file's name and birthday, Other's console language; no zone, clock or network in either
    def _other_paths(self):
        """-> (account.dat or None, settings.xml or None) of the user's store; a path that is not a regular file is None."""
        st = os.path.join(self.fb.storage, OTHER_SETTINGS)
        st = st if os.path.isfile(st) else None
        act = os.path.join(self.fb.storage, OTHER_MLC, "usr", "save", "system", "act")
        try:
            dirs = [d for d in os.listdir(act) if os.path.isdir(os.path.join(act, d))]
            acct = othercfg.account_id(self._bytes(st) if st else None, dirs)
        except OSError:
            acct = None
        acct = os.path.join(act, acct, "account.dat") if acct else None
        return (acct if acct and os.path.isfile(acct) else None), st

    def _read_other(self):
        acct, st = self._other_paths()
        if acct is None and st is None:
            return None
        fields, mt = {}, []
        try:
            if acct:
                r = othercfg.account_read(self._bytes(acct)); mt.append(os.stat(acct).st_mtime)
                fields.update({"user.nickname": r["nickname"], "user.birthday": r["birthday"]})
            if st:
                fields["user.language"] = othercfg.lang_read(self._bytes(st)); mt.append(os.stat(st).st_mtime)
        except (OSError, ValueError):
            self.log("homesync: other settings not read (unreadable or malformed)")        # one bad file: nothing from either is applied
            return None
        return {"fields": {k: v for k, v in fields.items() if v is not None}, "aps": [], "mtime": max(mt), "offset": None}

    def _read(self, home, phase):
        """-> {"fields": {store key: value} or None, "aps": [access points], "mtime": float, "offset": seconds or None} or None when nothing could be read."""
        fb = self.fb
        out = {"fields": None, "aps": [], "mtime": 0.0, "offset": None}
        try:
            if home == "psp": return self._read_psp()
            if home == "other": return self._read_other()
            path, _ = fb._guest(home)
            if home == "3ds":
                r = guestcfg.cfg_read(self._bytes(path))
                out["mtime"] = os.stat(path).st_mtime
                out["fields"] = r if r["done"] else None
                out["aps"] = r["wifi"] if r["done"] else []
                out["offset"] = r["time_offset_s"] or 0 if r["done"] else None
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
            if home in ("ds", "dsi"):
                out["offset"], out["offset_mtime"] = self._rtc_offset(home)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, guestcfg.FormatError) as e:
            self.log("homesync: %s settings not read (%s)" % (home, type(e).__name__))
            return None
        return out

    def _toml(self, home):
        return os.path.join(self.fb.storage, "run", home, "xdg", "melonDS", "melonDS.toml")

    def _rtc_offset(self, home):
        """melonDS writes the guest's clock change into its config as `[Instance0.RTC] Offset` (seconds from the host clock) when it exits.
        -> (seconds, file mtime); (0, 0) when there is no file; (None, 0) when it cannot be read (nothing is applied)."""
        try:
            path = self._toml(home)
            if not os.path.isfile(path):
                return 0, 0.0
            with open(path, "rb") as f:
                text = f.read(1 << 16).decode("utf-8")
            sec = None
            for line in text.splitlines():
                line = line.strip()
                if line.startswith("["):
                    sec = line
                elif sec == "[Instance0.RTC]" and re.fullmatch(r"Offset\s*=\s*-?\d{1,12}", line):
                    return int(line.split("=")[1]), os.stat(path).st_mtime
            return 0, os.stat(path).st_mtime
        except (OSError, ValueError):
            self.log("homesync: %s clock not read" % home)
            return None, 0.0

    @staticmethod
    def _fields(r):
        f = r or {}
        v = {"nickname": f.get("nickname"), "birthday": f.get("birthday"), "language": f.get("language"), "colour": f.get("colour")}
        out = {FIELDS[k]: x for k, x in v.items() if x is not None}
        out.update({k: x for k, x in f.items() if "." in k and x is not None})      # already store keys (the PSP home's: zone, formats)
        return out

    # ---- applying what a home changed ----
    @staticmethod
    def _valid(key, v):
        if key == "user.nickname":
            return isinstance(v, str) and 1 <= len(v.strip()) <= 10
        if key == "user.birthday":
            m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", v) if isinstance(v, str) else None
            return bool(m) and 1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31
        if key == "time.zone":
            return zone_ok(v)
        return True                                          # the store checks the rest (language list, colour range, format choices)

    def _set(self, home, key, val, ts, touch=False):
        """One key from a home, last write wins by stamp. -> True when the store changed. `touch`: the user chose this value just now, so one equal to the
        EternalOS default still counts (it is stamped, and so "set": a user who picks English in System Settings has set the language)."""
        if not self._valid(key, val) or ts <= self.store.stamp(key) or (val == self.store.get(key) and not (touch and not self.store.stamp(key))):
            return False
        try:
            self.store.set_many({key: val}, ts=ts)
        except (ValueError, KeyError):
            self.log("homesync: %s value for %s refused" % (home, key))
            return False
        if self.on_apply:
            try:
                self.on_apply(key, val)
            except Exception as e:  # noqa: BLE001  (a clock or zone failure never undoes the sync)
                self.log("homesync: %s not applied (%s)" % (key, type(e).__name__))
        return True

    def _set_clock(self, home, epoch, ts):
        """A date or time a home set -> the handheld's clock, the way EternalOS Settings does it (which turns automatic network time off).
        -> {"ntp_off": bool} or None when nothing was set (no clock, a value out of range, or EternalOS Settings set the clock later)."""
        if self.clock is None or isinstance(epoch, bool) or not isinstance(epoch, int) or not EPOCH_MIN <= epoch <= EPOCH_MAX:
            return None
        if ts <= self._load_state().get("clock_at", 0):
            return None
        ntp = bool(self.clock.ntp_on()) if hasattr(self.clock, "ntp_on") else False
        self.clock.set(epoch)
        self.log("homesync: %s set the clock%s" % (home, "; automatic time turned off" if ntp else ""))
        return {"ntp_off": ntp}

    def apply(self, home, values, mtime=None, touch=False):
        """The entry for a home that keeps its settings somewhere sysbridge cannot read (the PSP home): `values` takes nickname, birthday, language,
        colour, zone, time_format ("12h"|"24h"), date_format ("mdy"|"dmy"|"ymd") and epoch (the clock). Last write wins by `mtime` (default now), like
        a read-back. Networks use `wifi.join`. -> {"changed": [store keys], "clock": bool, "ntp_off": bool}; a refused value is dropped alone."""
        if not isinstance(home, str) or not HOME_NAME.fullmatch(home) or not isinstance(values, dict):
            raise ValueError("bad_value")
        ts = float(mtime) if isinstance(mtime, (int, float)) and not isinstance(mtime, bool) else float(self.now())
        if not math.isfinite(ts) or ts > float(self.now()) + MTIME_SLACK:   # a stamp in the future would win every later "last write" until it passes (SR-22)
            raise ValueError("bad_value")
        res = {"changed": [], "clock": False, "ntp_off": False}
        with self._lock:
            for name, key in SHARED.items():
                if name in values and self._set(home, key, values[name], ts, touch):
                    res["changed"].append(key)
            if "epoch" in values:
                c = self._set_clock(home, values["epoch"], ts)
                res["clock"], res["ntp_off"] = c is not None, bool(c and c["ntp_off"])
        return res

    # ---- the sync ----
    def sync(self, home, phase="stop"):
        """phase: "stop" (the home just stopped), "start" (about to start: the handheld's settings are written into it after the read), "poll" (running:
        no NAND read, no clock, no write). -> {"changed": [keys], "wifi": ssid|None, "baseline": bool, "clock": bool, "ntp_off": bool, "wrote": [files]}"""
        if home not in HOMES:
            raise ValueError("bad_value")
        res = {"changed": [], "wifi": None, "baseline": False, "clock": False, "ntp_off": False, "wrote": []}
        with self._lock:
            o = self.fb.onboard_status()
            if o.get("home") == home and o.get("state") in ("pending", "armed"):
                return res                                   # its first run is being read back by firstboot.onboard_sync
            got = self._read(home, phase)
            if got is None:
                if phase == "start":
                    self._push(home, res)
                return res
            stt = self._load_state()
            st = stt["homes"]
            self._hmac_key()                                 # before any baseline is written, so a baseline always has its key
            base = st.get(home)
            read = got["fields"] is not None              # TWLCFG is not read while melonDS runs; an unfinished first run is not a settings file
            fields = self._fields(got["fields"])
            tags = [self._tag(ap) for ap in got["aps"]]
            off = got["offset"] if phase != "poll" else None
            if base is None:
                st[home] = {"fields": fields if read else None, "aps": tags, "off": off or 0}
                self._save_state()
                res["baseline"] = True
                self._offer(got["aps"], res, connect_all=False)   # connections that were in the home before: joined once, not skipped as baseline
                if phase == "start":
                    self._push(home, res)
                return res
            bf, ts = base.get("fields"), got.get("fields_mtime", got["mtime"])
            for key, val in (fields.items() if bf is not None else ()):   # fields never baselined (first read of them) apply nothing
                if bf.get(key) == val:
                    continue
                if self._set(home, key, val, ts, touch=True):          # a change in the home's own file is the user's pick, even one equal to the default
                    res["changed"].append(key)
            new_off = base.get("off", 0)
            if off is not None:                              # a clock change: stop and start only, never while the home runs
                new_off = off
                delta = off - (base.get("off") or 0)
                if MIN_STEP_S <= abs(delta) <= MAX_STEP_S and self.clock is not None:
                    c = self._set_clock(home, self.clock.get() + delta, got.get("offset_mtime", got["mtime"]))
                    if c is not None:
                        res["clock"], res["ntp_off"] = True, c["ntp_off"]
            new = [ap for ap, t in zip(got["aps"], tags) if t not in base["aps"]] if base.get("aps") is not None else []
            st[home] = {"fields": (dict(bf or {}, **fields) if bf is not None else (fields if read else None)) if read or bf is not None else None,
                        "aps": tags, "off": new_off}
            self._save_state()                               # after the store write: a crash before here replays the change
            self._offer(new, res, connect_all=True)
            if phase == "start":
                self._push(home, res)
            return res

    def _offer(self, aps, res, connect_all):
        """Connections saved in a home -> the handheld's slots (stored at once, so what is written to the other homes next already has them), then joined.
        Connections a home already had when first looked at are stored and, if the handheld is not online, one of them is joined."""
        if not connect_all:                                  # a network the handheld already holds keeps its own password: the home's copy is replaced instead
            have = {n["ssid"] for n in self._host_nets()}
            aps = [ap for ap in aps if ap["ssid"] not in have]
        for ap in aps:
            res["wifi"] = ap["ssid"]
            if self.wifi is not None:
                try:
                    join_network(self.wifi, ap["ssid"], ap["security"], ap["passphrase"], connect=False)
                except (WifiError, ValueError, OSError) as e:
                    self.log("homesync: connection not stored (%s)" % (getattr(e, "code", None) or type(e).__name__))
                    continue
            if connect_all or self.wifi is None:
                self.spawn(lambda ap=ap: self._join(ap))
        if not connect_all and aps and self.wifi is not None:
            try:
                linked = bool(self.wifi.status().get("linked"))
            except (WifiError, OSError):
                linked = True
            if not linked:
                self.spawn(lambda ap=aps[-1]: self._join(ap))

    def _join(self, ap):
        try:
            if self.join:
                self.join(ap["ssid"], ap["security"], ap["passphrase"])
            elif self.wifi is not None:
                join_network(self.wifi, ap["ssid"], ap["security"], ap["passphrase"])
        except (WifiError, ValueError, OSError) as e:
            self.log("homesync: connection not joined (%s)" % (getattr(e, "code", None) or type(e).__name__))

    # ---- the handheld's settings into a home, before it starts ----
    def _host_nets(self):
        out = []
        if self.wifi is None:
            return out
        for s in SLOTS:
            try:
                c = self.wifi.slot_get(s)
            except (WifiError, OSError):
                continue
            if c.get("configured") and c.get("ssid") and c.get("security") in SECURITIES:
                out.append({"ssid": c["ssid"], "security": c["security"], "passphrase": c.get("passphrase") or "", "slot": s})
        return out

    def _atomic(self, path, data):
        """Temp file in the same folder, fsync, replace: the file is the old one or the new one, never half. The mode stays; the owner is the session user's (sysbridge runs as root, a file it left root-owned is handed back).
        The temp name is never followed if the emulator user planted a link there (SR-16, modes/common/safeio.py)."""
        safeio.write_atomic(path, data, owner=self.fb.tree_owner(path), chown=self.fb.fchown)

    def _writable(self, home, path, original):
        if self.running() == home:
            self.log("homesync: %s is running, its files are left alone" % home)
            return False
        if os.path.islink(path) or (original and os.path.exists(original) and os.path.realpath(path) == os.path.realpath(original)):
            self.log("homesync: %s settings file is not ours to write" % home)
            return False
        return True

    def _push(self, home, res):
        """The store's name, birthday, language, colour, saved networks and a zeroed clock offset into the home's own files. Only before the home
        starts, only a changed file is written, a file that cannot be read or is not ours is left alone (one log line, no value)."""
        if home == "other":
            return self._push_other(res)
        try:
            path, original = self.fb._guest(home)
            if os.path.isfile(path) and self._writable(home, path, original):
                old = self._bytes(path)
                new = self._push_3ds(old) if home == "3ds" else self._push_fw(home, old)
                if new != old:
                    self._atomic(path, new)
                    res["wrote"].append("%s.%s" % (home, "config" if home == "3ds" else "firmware"))
                    self._rebaseline(home, new)
                    self._seen[home] = os.stat(path).st_mtime
            if home in ("ds", "dsi"):
                self._zero_rtc(home, res)
            b = self._load_state()["homes"].get(home)
            if b is not None and b.get("off"):
                b["off"] = 0
                self._save_state()
        except (OSError, ValueError, guestcfg.FormatError) as e:
            self.log("homesync: %s settings not written (%s)" % (home, type(e).__name__))

    def _push_other(self, res):
        """The store's user-set name, birthday and language into the account file and Other's settings.xml (each only when it would change, each
        independent: a malformed or foreign file is left alone and the other still written). Never creates a file."""
        s, mine = self.store, self.store.user_set()
        acct, st = self._other_paths()
        done = False
        for path, label, make in ((acct, "account", self._other_account), (st, "settings", self._other_settings)):
            try:
                if path is None or not self._writable("other", path, None):
                    continue
                old = self._bytes(path)
                new = make(old, s, mine)
                if new != old:
                    self._atomic(path, new)
                    res["wrote"].append("other." + label); done = True
            except (OSError, ValueError, guestcfg.FormatError) as e:
                self.log("homesync: other %s not written (%s)" % (label, type(e).__name__))
        if done:
            self._rebaseline("other", None)
            self._seen["other"] = self._stamp("other")

    @staticmethod
    def _other_account(old, s, mine):
        new = old
        for kw in ({"nickname": s.get("user.nickname")} if "user.nickname" in mine else None, {"birthday": s.get("user.birthday")} if "user.birthday" in mine else None):
            if kw:
                try: new = othercfg.account_put(new, **kw)
                except ValueError: pass                      # a value the account cannot hold is dropped alone
        return new

    @staticmethod
    def _other_settings(old, s, mine):
        return othercfg.lang_put(old, s.get("user.language")) if "user.language" in mine and s.get("user.language") in othercfg.LANG_ID else old

    def _shared_3ds(self):
        """What the user set, in the 3DS config's own terms: {"nickname": str (at most 10 UTF-16 units), "birthday": (month, day), "lang_id": int}.
        Only user-set values (an EternalOS default is never in it) and only what the 3DS can hold. The one source for the pre-start rewrite
        and the live answer (`live_cfg`), so the two can never disagree."""
        s, mine = self.store, self.store.user_set()
        out = {}
        if "user.nickname" in mine:
            try:
                out["nickname"] = guestcfg._name16(s.get("user.nickname") or "").decode("utf-16-le")
            except ValueError:
                pass
        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", s.get("user.birthday") or "") if "user.birthday" in mine else None
        if m and 1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31:
            out["birthday"] = (int(m[1]), int(m[2]))
        if "user.language" in mine and s.get("user.language") in LANG_ID:
            out["lang_id"] = LANG_ID[s.get("user.language")]
        return out

    def live_cfg(self):
        """`homes.cfg`: what Azahar's CFG service answers live instead of its own config file: {"nickname", "birthday": "M-D", "lang_id"}, only the
        fields the user set (docs/home-settings.md). {} when the user set none, so CFG falls back to the config file."""
        v = self._shared_3ds()
        if "birthday" in v:
            v["birthday"] = "%d-%d" % v["birthday"]
        return v

    def cfg_put(self, req, mtime=None):
        """`homes.cfg_put`: a change the user made in 3DS System Settings, sent as it happens (Azahar's CFG SetConfigInfoBlk4) instead of waiting for the
        config file to be read back. Takes nickname, birthday ("M-D") and lang_id (the 3DS id; one the store has no name for is dropped); the 3DS
        config file is not touched (Azahar saved it itself). Same last-write-wins and validation as `apply`. -> {"changed": [store keys]}"""
        if not isinstance(req, dict):
            raise ValueError("bad_value")
        vals = {}
        if isinstance(req.get("nickname"), str): vals["nickname"] = req["nickname"]
        if isinstance(req.get("birthday"), str): vals["birthday"] = req["birthday"]
        lid = req.get("lang_id")
        if isinstance(lid, int) and not isinstance(lid, bool) and lid in guestcfg.LANG: vals["language"] = guestcfg.LANG[lid]
        return {"changed": self.apply("3ds", vals, mtime=mtime, touch=True)["changed"]}

    def _push_3ds(self, b):
        v = self._shared_3ds()
        for kw in ({"nickname": v.get("nickname")}, {"birthday": v.get("birthday")}, {"lang_id": v.get("lang_id")}):
            if all(x is not None for x in kw.values()):
                try:
                    b = guestcfg.cfg_set_user(b, **kw)
                except ValueError:
                    self.log("homesync: 3ds value not written")
        b = self._push_3ds_nets(b)
        return guestcfg.cfg_set_time_offset(b, 0)

    def _push_3ds_nets(self, b):
        host = self._host_nets()
        known = {n["ssid"] for n in host}
        blocks = guestcfg.cfg_blocks(b)
        cur = []
        for wb in guestcfg.WIFI_BLOCKS:
            blk = blocks.get(wb)
            ap = guestcfg.cfg_wifi(blk) if blk is not None else None
            cur.append(("empty", None) if blk is None or not blk.strip(b"\0") else ("ap", ap) if ap else ("bad", None))
        want = {n["slot"] - 1: n for n in host}
        for i, n in want.items():                            # the handheld's slot N is the 3DS slot N (the Wi-Fi service connects by that number)
            kind, ap = cur[i]
            if kind == "empty" or (kind == "ap" and ap["ssid"] in known and (ap["ssid"], ap["security"], ap["passphrase"]) != (n["ssid"], n["security"], n["passphrase"])):
                b = self._cfg_slot(b, i, n, cur)
        for n in host:                                       # a network not in any slot yet: the first free one
            if not any(k == "ap" and a["ssid"] == n["ssid"] for k, a in cur):
                free = next((i for i, (k, _) in enumerate(cur) if k == "empty"), None)
                if free is not None:
                    b = self._cfg_slot(b, free, n, cur)
                else:
                    self.log("homesync: 3ds has no free connection slot")
        return b

    def _cfg_slot(self, b, i, n, cur):
        try:
            b = guestcfg.cfg_set_wifi(b, i, n["ssid"], n["security"], n["passphrase"])
            cur[i] = ("ap", {"ssid": n["ssid"], "security": n["security"], "passphrase": n["passphrase"]})
        except ValueError:
            self.log("homesync: 3ds connection not written (not storable)")
        return b

    def _push_fw(self, home, fw):
        """DS menu slots 1-3 take open and WEP, the DSi Menu's slots 4-6 WPA and WPA2. A slot is filled when free or when it already holds that
        network; a slot with another connection in it is never overwritten."""
        for n in self._host_nets():
            wpa = n["security"] in ("wpa", "wpa2")
            if wpa and home == "ds":
                continue                                     # the DS menu cannot hold WPA: only the DSi Menu shows it
            kind = "ext" if wpa else "ds"
            states = [guestcfg.fw_slot_state(fw, kind, i) for i in range(3)]
            same = next((i for i, (k, a) in enumerate(states) if k == "ap" and a["ssid"] == n["ssid"]), None)
            free = next((i for i, (k, _) in enumerate(states) if k == "empty"), None)
            i = same if same is not None else free
            if i is None:
                self.log("homesync: %s has no free connection slot" % home)
                continue
            try:
                new = (guestcfg.fw_set_ext_ap if wpa else guestcfg.fw_set_ap)(fw, i, n["ssid"], n["security"], n["passphrase"])
            except ValueError:
                self.log("homesync: %s connection not written (not storable)" % home)
                continue
            before, after = states[i][1], guestcfg.fw_slot_state(new, kind, i)[1]
            if before is None or before != after:            # same network already there (read back the same): the guest's own bytes stay
                fw = new
        return fw

    def _rebaseline(self, home, data):
        """What was just written is the home's new baseline: it is not a change the home made."""
        b = self._load_state()["homes"].get(home)
        if b is None:
            return
        if home == "other":
            r = self._read_other()
            if r is not None and b.get("fields") is not None:
                b["fields"] = dict(b["fields"], **self._fields(r["fields"]))
                self._save_state()
            return
        try:
            if home == "3ds":
                r = guestcfg.cfg_read(data)
                aps = r["wifi"]
                if b.get("fields") is not None and r["done"]:
                    b["fields"] = self._fields(r)
            else:
                aps = guestcfg.fw_access_points(data)
                if home == "ds":
                    r = guestcfg.fw_read(data)
                    if b.get("fields") is not None and r["done"]:
                        b["fields"] = self._fields(r)
            b["aps"] = [self._tag(a) for a in aps]
        except (ValueError, KeyError, guestcfg.FormatError):
            return
        self._save_state()

    def _zero_rtc(self, home, res):
        """melonDS's saved clock offset is applied to the handheld's clock (above) and must not apply again: zero it before the home starts."""
        path = self._toml(home)
        if not os.path.isfile(path) or os.path.islink(path) or self.running() == home:
            return
        try:
            text = self._bytes(path).decode("utf-8")
            out, sec = [], None
            for line in text.split("\n"):
                if line.strip().startswith("["):
                    sec = line.strip()
                if sec == "[Instance0.RTC]" and re.fullmatch(r"\s*Offset\s*=\s*-?\d{1,12}\s*", line) and int(line.split("=")[1]) != 0:
                    line = "Offset = 0"
                out.append(line)
            if "\n".join(out) != text:
                self._atomic(path, "\n".join(out).encode("utf-8"))
                res["wrote"].append("%s.rtc" % home)
        except (OSError, ValueError):
            self.log("homesync: %s clock offset not reset" % home)

    # ---- poll ----
    def _stamp(self, home):
        try:
            if home == "other":
                return max(os.stat(p).st_mtime for p in self._other_paths() if p)
            return os.stat(self._psp_path() if home == "psp" else self.fb._guest(home)[0]).st_mtime
        except (OSError, ValueError, KeyError, ImportError):     # ValueError: max() of no files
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
