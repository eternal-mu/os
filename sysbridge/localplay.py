"""Local wireless between EternalOS devices on the same Wi-Fi (docs/local-play.md): who is nearby and a small session state machine.

A host sends a tiny UDP beacon (port 7065, JSON, no game name, no hardware id: just a random per-boot id, the user's nickname, the system and where the emulator
listens). A joiner lists the beacons it hears, picks one, and asks the emulator to join its own port: melonDS's LAN mode (UDP 7064) for DS/DSi, an Azahar room
(UDP 24872) for the 3DS. The emulator side is the `start(role, system, addr, port) -> bool` / `stop()` pair the caller supplies; this module never touches an
emulator. Nothing listens or sends while the "Local wireless" setting is off, and a session ends when the setting goes off or the Wi-Fi link goes away.
Datagrams are untrusted: size-capped, strictly validated, and the sender's address (not any payload field) is where a join goes."""
import json
import re
import secrets
import select
import socket
import threading
import time

PORT = 7065                      # EternalOS beacons; melonDS LAN uses 7063/7064 and an Azahar room 24872, so this avoids all three
MAGIC, VERSION = "ETERNALOSLP1", 1
BEACON_EVERY, WHO_EVERY, TTL, PROBE_EVERY = 2.0, 10.0, 6.0, 1.0
MAX_DATAGRAM, MAX_NEARBY, MAX_NAME = 512, 32, 10
ID_RE = re.compile(r"[A-Za-z0-9]{1,32}")
SYSTEMS = {"ds": "melonds", "dsi": "melonds", "3ds": "azahar"}          # system -> emulator
SESSION_MODES = {"ds": "ds", "dsi": "dsi", "twilight": "ds", "3ds": "3ds"}   # the stored session.mode -> the system it plays as ("hb" has no local play)
EMU_PORT = {"melonds": 7064, "azahar": 24872}
DEFAULT_SLOTS = 4
LABEL = {"ds": "DS", "dsi": "DSi", "3ds": "3DS"}


def _clean_name(n):
    return "".join(c for c in str(n) if c.isprintable())[:MAX_NAME].strip()


def encode_beacon(id, name, sys, emu, port, slots, free):
    if not (isinstance(id, str) and ID_RE.fullmatch(id)): raise ValueError("id")
    if SYSTEMS.get(sys) != emu: raise ValueError("system")
    if not (isinstance(port, int) and not isinstance(port, bool) and 1 <= port <= 65535): raise ValueError("port")
    if not (isinstance(slots, int) and 2 <= slots <= 16 and isinstance(free, int) and 0 <= free <= slots): raise ValueError("slots")
    return json.dumps({"m": MAGIC, "v": VERSION, "id": id, "name": _clean_name(name), "sys": sys, "emu": emu, "port": port, "slots": slots, "free": free},
                      separators=(",", ":")).encode()


def encode_who(id):
    if not (isinstance(id, str) and ID_RE.fullmatch(id)): raise ValueError("id")
    return json.dumps({"m": MAGIC, "v": VERSION, "who": 1, "id": id}, separators=(",", ":")).encode()


def _int(v): return isinstance(v, int) and not isinstance(v, bool)


def decode(data):
    """-> {"kind": "beacon"|"who", ...} or None for anything that is not a valid datagram of ours."""
    if not isinstance(data, (bytes, bytearray)) or not 2 < len(data) <= MAX_DATAGRAM: return None
    try: d = json.loads(bytes(data).decode("utf-8"))
    except (ValueError, UnicodeDecodeError): return None
    if not isinstance(d, dict) or d.get("m") != MAGIC or d.get("v") != VERSION: return None
    i = d.get("id")
    if not (isinstance(i, str) and ID_RE.fullmatch(i)): return None
    if d.get("who") == 1: return {"kind": "who", "id": i}
    name, sysn, emu, port, slots, free = d.get("name"), d.get("sys"), d.get("emu"), d.get("port"), d.get("slots"), d.get("free")
    if not isinstance(name, str) or SYSTEMS.get(sysn) != emu: return None
    if not (_int(port) and 1 <= port <= 65535 and _int(slots) and 2 <= slots <= 16 and _int(free) and 0 <= free <= slots): return None
    return {"kind": "beacon", "id": i, "name": _clean_name(name), "sys": sysn, "emu": emu, "port": port, "slots": slots, "free": free}


class Nearby:
    def __init__(self, ttl=TTL, cap=MAX_NEARBY):
        self.ttl, self.cap, self.e, self.lock = ttl, cap, {}, threading.Lock()

    def _purge(self, now):
        for k in [k for k, v in self.e.items() if now - v["seen"] > self.ttl]: del self.e[k]

    def update(self, msg, addr, now):
        with self.lock:
            self._purge(now)
            if msg["id"] not in self.e and len(self.e) >= self.cap: return
            self.e[msg["id"]] = {"id": msg["id"], "name": msg["name"], "sys": msg["sys"], "emu": msg["emu"], "port": msg["port"], "slots": msg["slots"],
                                 "free": msg["free"], "addr": addr[0], "seen": now}

    def list(self, now):
        with self.lock:
            self._purge(now)
            return [{k: v for k, v in e.items() if k != "seen"} for e in sorted(self.e.values(), key=lambda e: (e["name"], e["id"]))]

    def get(self, id, now):
        return next((e for e in self.list(now) if e["id"] == id), None)


class LocalPlay:
    """States: off (setting off, computed) | idle | hosting | joining | active. Every refusal is {"ok": False, "error": code} and starts nothing."""

    def __init__(self, enabled, linked, system, start=None, stop=None, ident=None, name=lambda: "EternalOS", clock=time.monotonic, probe=None):
        self.enabled, self.linked, self.system, self.name, self.clock = enabled, linked, system, name, clock
        self._start, self._stop, self.probe, self._last_probe = start, stop, probe, None
        self.ident = ident or secrets.token_hex(4)
        self.near, self.lock = Nearby(), threading.RLock()
        self._state, self._role, self._sys, self._free = "idle", None, None, 0
        self._ended, self._last_beacon, self._last_who = None, None, None

    @classmethod
    def for_bridge(cls, store, wifi, start=None, stop=None, ident=None, probe=None):
        return cls(enabled=lambda: store.get("localplay.enabled") is True, linked=lambda: bool(wifi.status().get("linked")),
                   system=lambda: store.get("session.mode"), start=start, stop=stop, ident=ident, name=lambda: store.get("user.nickname"),
                   probe=probe)

    # --- preflight -------------------------------------------------------------------------------------------------------------------------------
    def _mine(self): return SESSION_MODES.get(self.system())

    def _refusal(self):
        if not self.enabled(): return "disabled"
        if not self.linked(): return "wifi_off"
        if self._mine() is None: return "unsupported_system"
        if self._start is None: return "not_wired"
        if self._state != "idle": return "busy"
        return None

    def _begin(self, role, system, addr, port, state, free):
        try: ok = bool(self._start(role, system, addr, port))
        except Exception: ok = False
        if not ok: return {"ok": False, "error": "start_failed"}
        self._state, self._role, self._sys, self._free, self._ended = state, role, system, free, None
        self._last_beacon, self._last_probe = None, None
        return {"ok": True, "state": state}

    # --- commands --------------------------------------------------------------------------------------------------------------------------------
    def host(self, slots=DEFAULT_SLOTS):
        with self.lock:
            self.tick()
            err = self._refusal()
            if err: return {"ok": False, "error": err}
            sysn = self._mine()
            return self._begin("host", sysn, None, EMU_PORT[SYSTEMS[sysn]], "hosting", slots - 1)

    def join(self, host_id):
        with self.lock:
            self.tick()
            err = self._refusal()
            if err: return {"ok": False, "error": err}
            h = self.near.get(host_id, self.clock())
            if not h: return {"ok": False, "error": "not_found"}
            sysn = self._mine()
            if h["emu"] != SYSTEMS[sysn]: return {"ok": False, "error": "different_system"}
            if h["free"] < 1: return {"ok": False, "error": "full"}
            return self._begin("join", sysn, h["addr"], h["port"], "joining", 0)

    def leave(self):
        with self.lock:
            if self._state != "idle":
                self._end(stop=True, why=None)
            return {"ok": True, "state": self.status()["state"]}

    def mark_connected(self):
        with self.lock:
            if self._state in ("hosting", "joining"): self._state = "active"

    def mark_ended(self):
        """The emulator's session ended by itself: back to idle, nothing to stop."""
        with self.lock:
            if self._state != "idle": self._end(stop=False, why=None)

    def _end(self, stop, why):
        if stop and self._stop:
            try: self._stop()
            except Exception: pass
        self._state, self._role, self._sys, self._free, self._ended = "idle", None, None, 0, why

    def tick(self):
        """Called before every answer and by the service loop: the setting or the Wi-Fi link going away ends a session."""
        with self.lock:
            if self._state == "idle": return
            if not self.enabled(): self._end(stop=True, why="disabled")
            elif not self.linked(): self._end(stop=True, why="wifi_lost")
            else: self._follow_emulator()

    def _follow_emulator(self):
        """Once a second ask the emulator what it really has (`probe() -> {"alive", "players"}`, players counting this device) and follow it: a second
        player makes the session active, the host's beacon counts the free slots, a joiner whose host went (or an emulator that stopped) ends it."""
        if self.probe is None: return
        now = self.clock()
        if self._last_probe is not None and now - self._last_probe < PROBE_EVERY: return
        self._last_probe = now
        try: r = self.probe()
        except Exception: return
        if not isinstance(r, dict): return
        if not r.get("alive"): return self._end(stop=False, why="session_ended")
        n = r.get("players")
        if not _int(n) or n < 0: return
        if n >= 2:
            self._state = "active"
        elif self._state == "active":
            if self._role == "host": self._state = "hosting"
            else: return self._end(stop=True, why="session_ended")
        if self._role == "host": self._free = max(0, DEFAULT_SLOTS - max(n, 1))

    # --- datagrams -------------------------------------------------------------------------------------------------------------------------------
    def _hosting_open(self):
        return self._role == "host" and self._state in ("hosting", "active") and self._free > 0 and self.enabled() and self.linked()

    def _beacon(self):
        return encode_beacon(self.ident, self.name(), self._sys, SYSTEMS[self._sys], EMU_PORT[SYSTEMS[self._sys]], DEFAULT_SLOTS, self._free)

    def beacon_due(self):
        with self.lock:
            self.tick()
            now = self.clock()
            if not self._hosting_open() or (self._last_beacon is not None and now - self._last_beacon < BEACON_EVERY): return None
            self._last_beacon = now
            return self._beacon()

    def who_due(self):
        """A probe so hosts answer at once, while listening and not in a session (every WHO_EVERY seconds)."""
        with self.lock:
            now = self.clock()
            if not (self.enabled() and self.linked() and self._state == "idle") or (self._last_who is not None and now - self._last_who < WHO_EVERY): return None
            self._last_who = now
            return encode_who(self.ident)

    def on_datagram(self, data, addr):
        """-> a datagram to send back to `addr`, or None."""
        with self.lock:
            if not self.enabled(): return None
            m = decode(data)
            if m is None or m["id"] == self.ident: return None
            if m["kind"] == "who":
                return self._beacon() if self._hosting_open() else None
            self.near.update(m, addr, self.clock())
            return None

    # --- views -----------------------------------------------------------------------------------------------------------------------------------
    def nearby(self):
        return self.near.list(self.clock()) if self.enabled() else []

    def status(self):
        with self.lock:
            on, linked = self.enabled(), self.linked()
            near = self.nearby()
            state = "off" if not on else self._state
            if not on: text = "Off"
            elif not linked and state == "idle": text = "Wi-Fi is off"
            elif state == "hosting": text = "Hosting, waiting for players"
            elif state == "joining": text = "Joining"
            elif state == "active": text = "Playing together"
            elif near: text = "Nearby: " + ", ".join("%s (%s)" % (e["name"] or "?", LABEL[e["sys"]]) for e in near[:3])
            else: text = "No one nearby"
            out = {"state": state, "text": text, "nearby": near}
            if self._ended: out["ended"] = self._ended
            return out


class Service:
    """The UDP side: listens and beacons only while the setting is on (re-checked every `poll` seconds); binds failing never kills the loop."""

    def __init__(self, lp, bind=("", PORT), targets=(("255.255.255.255", PORT),), poll=0.25, log=lambda *a: None, idle_poll=None):
        self.lp, self.bind, self.targets, self.poll, self.log = lp, bind, list(targets), poll, log
        self.idle_poll = idle_poll if idle_poll is not None else poll * 4  # while the setting is off: 1 s, not four wakes a second (docs/performance.md 5.5)
        self.sock, self._stop_ev, self.thread = None, threading.Event(), None
        self.listening = False

    def start(self):
        self.thread = threading.Thread(target=self._run, daemon=True, name="localplay")
        self.thread.start()

    def stop(self):
        self._stop_ev.set()
        if self.thread: self.thread.join(2)
        self._close()

    def _close(self):
        if self.sock:
            try: self.sock.close()
            except OSError: pass
        self.sock, self.listening = None, False

    def _open(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind(self.bind)
        except OSError as e:
            s.close(); self.log("localplay: cannot listen:", e)
            return False
        s.setblocking(False)
        self.sock, self.listening = s, True
        return True

    def _send(self, data, to):
        try: self.sock.sendto(data, to)
        except OSError: pass

    def _run(self):
        retry = 0.0
        while not self._stop_ev.is_set():
            try:
                self.lp.tick()
                if not self.lp.enabled():
                    if self.sock: self._close()
                    self._stop_ev.wait(self.idle_poll); continue
                if not self.sock:
                    if time.monotonic() < retry or not self._open():
                        retry = time.monotonic() + 2.0
                        self._stop_ev.wait(self.poll); continue
                for fn in (self.lp.who_due, self.lp.beacon_due):
                    d = fn()
                    if d:
                        for t in self.targets: self._send(d, t)
                r, _, _ = select.select([self.sock], [], [], self.poll)
                for _ in range(16 if r else 0):
                    try: data, addr = self.sock.recvfrom(MAX_DATAGRAM + 1)
                    except (BlockingIOError, OSError): break
                    reply = self.lp.on_datagram(data, addr)
                    if reply: self._send(reply, addr)
            except Exception as e:     # never die on a bad packet or a fault in the hookup
                self.log("localplay:", e)
                self._stop_ev.wait(self.poll)
