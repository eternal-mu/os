"""Local wireless: the two emulator hookups behind localplay.LocalPlay's `start(role, system, addr, port) -> bool` / `stop()` / `probe()` (docs/local-play.md).

  MelondsLink  melonDS (DS, DSi): one line on the emulator's control socket ($ETERNALOS_CTL, melonds/eternalos/ctl.h): `lan host NAME N`, `lan join ADDR NAME`,
               `lan leave`, `lan status`. The emulator answers one JSON line; the call is synchronous, so a False is a real refusal.
  AzaharLink   Azahar (3DS): the emulator is a client of sysbridge (`app.poll` every 0.5 s, docs/sleep.md), so the request is posted on the same EmuLink
               as `room_host` / `room_join` / `room_leave` and the emulator acks it; its polls carry `room: {mode, members}` back.
Nothing here opens a port: the emulators do, and only while a session is on. An address is dotted IPv4 only, a name is cut to [A-Za-z0-9_-]{1,10}."""
import json
import os
import re
import socket
import time

DEFAULT_CTL = "/run/eternalos/melonds.sock"
IPV4 = re.compile(r"(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\Z")
SYSTEMS_MELONDS, SYSTEMS_AZAHAR = ("ds", "dsi", "twilight"), ("3ds",)


def clean_name(n, fallback="EternalOS"):
    """The user's nickname as one token for the control line and the room: spaces become _, anything else outside [A-Za-z0-9_-] makes it the fallback."""
    if not isinstance(n, str): return fallback
    n = n.strip().replace(" ", "_")[:10]
    return n if n and re.fullmatch(r"[A-Za-z0-9_-]+", n) else fallback


def valid_addr(a): return isinstance(a, str) and bool(IPV4.match(a))
def valid_port(p): return isinstance(p, int) and not isinstance(p, bool) and 1 <= p <= 65535


class MelondsLink:
    def __init__(self, path=None, nickname=lambda: "EternalOS", slots=4, timeout=3.0):
        self.path = path or (lambda: os.environ.get("ETERNALOS_CTL") or DEFAULT_CTL)
        self.nickname, self.slots, self.timeout = nickname, slots, timeout

    def call(self, line):
        """One line out, one JSON object back; None when the emulator is not there or answers rubbish."""
        try:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                s.settimeout(self.timeout)
                s.connect(self.path())
                s.sendall(line.encode() + b"\n")
                buf = b""
                while not buf.endswith(b"\n") and len(buf) < 4096:
                    d = s.recv(1024)
                    if not d: break
                    buf += d
            finally:
                s.close()
            r = json.loads(buf.decode())
            return r if isinstance(r, dict) else None
        except (OSError, ValueError):
            return None

    def start(self, role, addr, port):
        name = clean_name(self.nickname())
        if role == "host": line = "lan host %s %d" % (name, self.slots)
        elif role == "join" and valid_addr(addr): line = "lan join %s %s" % (addr, name)
        else: return False
        r = self.call(line)
        return bool(r and r.get("ok") is True)

    def stop(self):
        self.call("lan leave")

    def probe(self):
        r = self.call("lan status")
        lan = r.get("lan") if r else None
        if not isinstance(lan, dict) or not isinstance(lan.get("players"), int): return None
        return {"alive": lan.get("mode") in ("host", "client"), "players": lan["players"]}


class AzaharLink:
    def __init__(self, emu, nickname=lambda: "EternalOS", slots=4, timeout=6.0):
        self.emu, self.nickname, self.slots, self.timeout = emu, nickname, slots, timeout
        self._acked = None

    def _ask(self, op, **kw):
        r = self.emu.request(op, self.timeout, if_idle=True, **kw)
        if r and r.get("ok"): self._acked = self.emu.now()
        return bool(r and r.get("ok"))

    def start(self, role, addr, port):
        if not valid_port(port): return False
        nick = clean_name(self.nickname())
        if role == "host": return self._ask("room_host", port=port, nick=nick, max=self.slots, password="")
        if role == "join" and valid_addr(addr): return self._ask("room_join", addr=addr, port=port, nick=nick, password="")
        return False

    def stop(self):
        self._ask("room_leave")

    def probe(self):
        """The room the emulator reported in its newest poll; None while that poll is older than our ack (it cannot know the new room yet)."""
        e = self.emu
        with e.cv:
            last, info = e.last_poll, dict(e.info)
        if last is None or self._acked is None or last <= self._acked: return None
        room = info.get("room")
        if not isinstance(room, dict) or not isinstance(room.get("members"), int): return None
        return {"alive": room.get("mode") in ("host", "member"), "players": room["members"]}


class Wiring:
    """What LocalPlay is given: start/stop/probe that pick the emulator by system. `stop` and `probe` follow the system the session started on."""
    def __init__(self, system, melonds, azahar):
        self.system, self.melonds, self.azahar, self._cur = system, melonds, azahar, None

    def _link(self, sysn):
        return self.melonds if sysn in SYSTEMS_MELONDS else self.azahar if sysn in SYSTEMS_AZAHAR else None

    def start(self, role, system, addr, port):
        link = self._link(system)
        if link is None or not link.start(role, addr, port): return False
        self._cur = link
        return True

    def stop(self):
        link, self._cur = self._cur, None
        if link: link.stop()

    def probe(self):
        return self._cur.probe() if self._cur else None


def build(system, nickname, emu, melonds_path=None, slots=4):
    return Wiring(system, MelondsLink(path=melonds_path, nickname=nickname, slots=slots), AzaharLink(emu, nickname=nickname, slots=slots))


def localplay_for(store, wifi, emu, melonds_path=None):
    """The LocalPlay sysbridge.main() hands the Bridge: wired to both emulators, nickname and system from the settings store."""
    import localplay
    w = build(system=lambda: store.get("session.mode"), nickname=lambda: store.get("user.nickname"), emu=emu, melonds_path=melonds_path)
    return localplay.LocalPlay.for_bridge(store, wifi, start=w.start, stop=w.stop, probe=w.probe)
