"""sysbridge backends. Fake* run anywhere (tests, host dev); Real* drive the Linux guest."""
import os
import re
import subprocess
import threading
import time

SEC = ("open", "wep", "wpa", "wpa2", "wpa3", "wpa2+wpa3")


def link_level(enabled, linked, signal):
    """3DS wifi_link_level for the shared page: 0 off, 1 poor, 2 good, 3 best."""
    if not enabled or not linked:
        return 0
    return 3 if signal >= 67 else 2 if signal >= 34 else 1


RFKILL_SYS = "/sys/class/rfkill"


class WifiError(Exception):
    def __init__(self, code, message=None):
        super().__init__(code)
        self.message = message  # plain text for the user, sent next to the code (ra.py ERROR_TEXT); None = the applet shows its own wording
        self.code = code  # bad_password | not_found | unsupported | rfkill | timeout | dhcp | failed


class FakeWifi:
    """In-memory wifi. nets: {ssid: {security, signal, psk}}; connect checks psk like a real AP."""

    def __init__(self, nets=None):
        self.nets = nets if nets is not None else {}
        self.enabled = True
        self.profiles = {}   # slot -> {ssid, security, passphrase}
        self.current = None  # ssid
        self.current_slot = 0
        self.lock = threading.Lock()

    def scan(self, rescan=False):
        if not self.enabled:
            return []
        return [{"ssid": s, "bssid": "02:00:00:00:%02x:00" % i, "signal": n["signal"], "security": n["security"]}
                for i, (s, n) in enumerate(sorted(self.nets.items()))]

    def status(self):
        with self.lock:
            cur = self.current if self.enabled else None
            sig = self.nets[cur]["signal"] if cur in self.nets else 0
            return {"enabled": self.enabled, "linked": cur is not None, "ssid": cur, "signal": sig,
                    "slot": self.current_slot if cur else 0, "level": link_level(self.enabled, cur is not None, sig),
                    "ip": "10.0.0.2" if cur else None}

    def slot_set(self, slot, ssid, security, passphrase, hidden=False):
        with self.lock:
            self.profiles[slot] = {"ssid": ssid, "security": security, "passphrase": passphrase}
            if hidden:
                self.profiles[slot]["hidden"] = True

    def slot_get(self, slot):
        p = self.profiles.get(slot)
        return dict(p, configured=True) if p else {"configured": False}

    def connect(self, slot):
        p = self.profiles.get(slot)
        if p is None:
            raise WifiError("not_found")
        if not self.enabled:
            raise WifiError("rfkill")
        net = self.nets.get(p["ssid"])
        if net is None:
            raise WifiError("not_found")
        if net["security"] == "wpa3":
            raise WifiError("unsupported")  # WPA3-only: the 3DS has no way to express it
        if net["security"] != "open" and net.get("psk") != p["passphrase"]:
            raise WifiError("bad_password")
        with self.lock:
            self.current, self.current_slot = p["ssid"], slot

    def disconnect(self):
        with self.lock:
            self.current = None

    def slot_delete(self, slot):
        with self.lock:
            p = self.profiles.pop(slot, None)
            if p and p["ssid"] == self.current:
                self.current = None

    def set_enabled(self, on):
        with self.lock:
            self.enabled = bool(on)
            if not on:
                self.current = None

    def restore(self, settle=0):
        try:
            self.connect(self.current_slot if getattr(self, "current_slot", 0) else 1)
        except WifiError:
            pass


def run(cmd, timeout=60):
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout, p.stderr


def _split_t(line):
    """Split an `nmcli -t` line on unescaped colons."""
    return [f.replace("\\:", ":").replace("\\\\", "\\") for f in re.split(r"(?<!\\):", line)]


def parse_security(flags):
    t = flags.upper().split()
    if not t or t == ["--"]:
        return "open"
    sae, wpa2 = "WPA3" in t or "SAE" in t, "WPA2" in t or "RSN" in t
    if sae:
        return "wpa2+wpa3" if wpa2 else "wpa3"
    if wpa2:
        return "wpa2"
    if "WPA1" in t or "WPA" in t:
        return "wpa"
    return "wep" if "WEP" in t else "wpa2"


class NMWifi:
    """NetworkManager via nmcli (a D-Bus client). `runner` is injectable for tests."""

    STATUS_TTL = 3.0   # wifi.status is asked every second by the emulator; each uncached answer costs 2-4 forks (nmcli ~78 ms CPU each on the RG DS)

    def __init__(self, runner=run, ifname=None, clock=time.monotonic, rfkill_dir=None, net_dir="/sys/class/net"):
        self.run, self.ifname, self.last_slot, self.sleep, self.clock = runner, ifname, 0, time.sleep, clock
        self.rfkill_dir, self.net_dir = rfkill_dir, net_dir   # rfkill_dir=RFKILL_SYS: read the block state from sysfs instead of forking `rfkill` (None: the command, tests)
        self._st, self._st_at = None, None   # the last status() answer and when it was taken

    def _changed(self):
        """Anything that changes the radio or the link drops the cached status."""
        self._st = None

    def _nm(self, *args, timeout=60):
        return self.run(["nmcli", *args], timeout)

    def _if(self):
        if self.ifname:
            return self.ifname
        _, out, _ = self._nm("-t", "-f", "DEVICE,TYPE", "device")
        for line in out.splitlines():
            d = _split_t(line)
            if len(d) == 2 and d[1] == "wifi":
                self.ifname = d[0]   # found once: the interface does not move, and every scan/status used to fork nmcli for it again
                return d[0]
        raise WifiError("failed")

    def link_up(self):
        """Associated: the interface's operstate is `up` (a sysfs read, no fork). False until the interface has been looked up, and when it cannot be read."""
        if not self.ifname:
            return False
        try:
            with open("%s/%s/operstate" % (self.net_dir, self.ifname)) as f:
                return f.read().strip() == "up"
        except OSError:
            return False

    def _rfkill_target(self):
        """rfkill id of this interface's own radio (so a multi-radio box only blocks ours), else the whole 'wifi' class."""
        import glob
        try:
            hits = glob.glob("%s/%s/phy80211/rfkill*" % (self.net_dir, self._if()))
            return hits[0].rsplit("rfkill", 1)[1] if hits else "wifi"
        except WifiError:
            return "wifi"

    def _rfkill_sysfs(self, t):
        """[(soft, hard)] of the wlan radios (`t`: one rfkill id, or "wifi" for all) from /sys/class/rfkill/rfkillN/{type,soft,hard}; None when sysfs is not in use or absent."""
        d = self.rfkill_dir
        if not d or not os.path.isdir(d):
            return None
        names = ["rfkill" + t] if t != "wifi" else sorted(n for n in os.listdir(d) if n.startswith("rfkill"))
        rows = []
        for n in names:
            try:
                vals = [open(os.path.join(d, n, k)).read().strip() for k in ("type", "soft", "hard")]
            except OSError:
                continue
            if vals[0] == "wlan":
                rows.append((vals[1] == "1", vals[2] == "1"))
        return rows

    def _blocked(self):
        t = self._rfkill_target()
        rows = self._rfkill_sysfs(t)
        if rows is not None:
            return bool(rows) and all(soft or hard for soft, hard in rows)
        _, out, _ = self.run(["rfkill", "-n", "-o", "ID,TYPE,SOFT,HARD"] if t != "wifi" else ["rfkill", "-n", "-o", "TYPE,SOFT,HARD"], 10)
        rows = [l.split() for l in out.splitlines() if l.strip()]
        if t != "wifi":
            rows = [r[1:] for r in rows if r[0] == t]
        rows = [r for r in rows if r[0] == "wlan"]
        return bool(rows) and all(r[1] == "blocked" or r[2] == "blocked" for r in rows)

    def scan(self, rescan=False):
        if self._blocked():
            return []
        rc, out, _ = self._nm("-t", "-f", "SSID,BSSID,SIGNAL,SECURITY", "device", "wifi", "list",
                              "ifname", self._if(), "--rescan", "yes" if rescan else "no")
        best = {}
        for line in out.splitlines():
            f = _split_t(line)
            if len(f) < 4 or not f[0]:
                continue
            n = {"ssid": f[0], "bssid": f[1], "signal": int(f[2] or 0), "security": parse_security(f[3])}
            if n["ssid"] not in best or n["signal"] > best[n["ssid"]]["signal"]:
                best[n["ssid"]] = n
        return sorted(best.values(), key=lambda n: -n["signal"])

    def status(self):
        if self._st is not None and self.clock() - self._st_at < self.STATUS_TTL:
            return dict(self._st)
        st = self._status()
        self._st, self._st_at = st, self.clock()
        return dict(st)

    def _status(self):
        enabled = not self._blocked()
        if not enabled:
            return {"enabled": False, "linked": False, "ssid": None, "signal": 0, "slot": 0, "level": 0, "ip": None}
        ifn = self._if()
        _, out, _ = self._nm("-t", "-f", "GENERAL.STATE,GENERAL.CONNECTION,IP4.ADDRESS", "device", "show", ifn)
        kv = dict(l.split(":", 1) for l in out.splitlines() if ":" in l)
        linked = kv.get("GENERAL.STATE", "").startswith("100") and bool(kv.get("IP4.ADDRESS[1]"))
        ssid, sig = None, 0
        if linked:
            _, out, _ = self._nm("-t", "-f", "ACTIVE,SSID,SIGNAL", "device", "wifi", "list", "ifname", ifn)
            for line in out.splitlines():
                f = _split_t(line)
                if f[0] == "yes":
                    ssid, sig = f[1], int(f[2] or 0)
        m = re.fullmatch(r"eternalos-slot(\d)", kv.get("GENERAL.CONNECTION", ""))
        return {"enabled": True, "linked": linked, "ssid": ssid, "signal": sig, "slot": int(m.group(1)) if m and linked else 0,
                "level": link_level(True, linked, sig), "ip": kv.get("IP4.ADDRESS[1]", "").split("/")[0] or None}

    def slot_set(self, slot, ssid, security, passphrase, hidden=False):
        if security == "wpa3":
            raise WifiError("unsupported")  # 3DS settings only knows open/WEP/WPA/WPA2
        self._changed()
        con = "eternalos-slot%d" % slot
        self._nm("connection", "delete", con)
        add = ["connection", "add", "type", "wifi", "ifname", self._if(), "con-name", con, "ssid", ssid,
               "connection.autoconnect", "yes", "connection.autoconnect-priority", str(10 - slot), "ipv6.method", "disabled"]
        if hidden:
            add += ["802-11-wireless.hidden", "yes"]   # a network that does not broadcast its name (Connect's "hidden" box)
        if security != "open":
            add += ["wifi-sec.key-mgmt", "none" if security == "wep" else "wpa-psk",
                    "wifi-sec.psk" if security != "wep" else "wifi-sec.wep-key0", passphrase]
        if self._nm(*add)[0]:
            raise WifiError("failed")

    def slot_get(self, slot):
        rc, out, _ = self._nm("-s", "-t", "-f", "802-11-wireless.ssid,802-11-wireless-security.key-mgmt,802-11-wireless-security.psk,"
                              "802-11-wireless-security.wep-key0", "connection", "show", "eternalos-slot%d" % slot)
        if rc:
            return {"configured": False}
        kv = dict(l.split(":", 1) for l in out.splitlines() if ":" in l)
        km = kv.get("802-11-wireless-security.key-mgmt", "")
        sec = "open" if km in ("", "--") else "wep" if km == "none" else "wpa2"
        pw = kv.get("802-11-wireless-security.psk", "") or kv.get("802-11-wireless-security.wep-key0", "")
        return {"configured": True, "ssid": kv.get("802-11-wireless.ssid", ""), "security": sec,
                "passphrase": "" if pw == "--" else pw}

    def connect(self, slot):
        self._changed()
        if self._blocked():
            raise WifiError("rfkill")
        con = "eternalos-slot%d" % slot
        if not self.slot_get(slot)["configured"]:
            raise WifiError("not_found")
        rc, out, err = self._nm("-w", "25", "connection", "up", con, timeout=40)
        if rc == 0:
            self.last_slot = slot
            self._changed()
            return
        self._changed()
        txt = (out + err).lower()
        code = ("bad_password" if "secrets were required" in txt or "supplicant" in txt
                else "not_found" if "no network with ssid" in txt or "not available" in txt
                else "dhcp" if "ip configuration" in txt
                else "timeout" if "timeout" in txt or "timed out" in txt else "failed")
        self._nm("connection", "down", con)
        raise WifiError(code)

    def disconnect(self):
        self._changed()
        self._nm("device", "disconnect", self._if())

    def slot_delete(self, slot):
        self._changed()
        self._nm("connection", "delete", "eternalos-slot%d" % slot)

    def set_enabled(self, on):
        self._changed()
        self.run(["rfkill", "unblock" if on else "block", self._rfkill_target()], 10)
        if on:
            self._nm("radio", "wifi", "on")

    def restore(self, settle=4):
        """After the radio comes back: NM's own autoconnect runs before the first scan and gives up ('ssid-not-found'),
        so rescan and rejoin the last used slot (else the first saved one) ourselves. Errors are ignored: best effort."""
        self._nm("device", "wifi", "rescan", "ifname", self._if())
        self.sleep(settle)
        for slot in ([self.last_slot] if self.last_slot else []) + [1, 2, 3]:
            try:
                return self.connect(slot)
            except WifiError as e:
                if e.code != "not_found":
                    return
