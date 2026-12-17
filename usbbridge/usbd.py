#!/usr/bin/env python3
"""eternalos-usbd: the running OS's end of the USB bridge. Brings up the gadget (NCM first, then the vendor interface), writes
the FunctionFS descriptors, and answers installer/PROTOCOL.md requests from a browser (WebUSB) until stopped.

  usbd.py [--profile /etc/eternalos/device.json] [--configfs /sys/kernel/config] [--ota /etc/eternalos/ota.json]

Profile block `usb_bridge`: {model, roots:{name:{path, readonly}}, gadget:{...see gadget.Gadget}}."""
import argparse
import json
import os
import signal
import struct
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from saves.api import from_profile as saves_from_profile  # noqa: E402
from themes.api import from_profile as themes_from_profile  # noqa: E402
from usbbridge import gadget as G  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.artcheck import ART_CHECKS  # noqa: E402
from usbbridge.gamecheck import GAME_CHECKS  # noqa: E402
from music.check import MUSIC_CHECKS  # noqa: E402
from usbbridge.service import MAX_CHUNK, Bridge  # noqa: E402


def load_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def device_info(profile, ota_path="/etc/eternalos/ota.json"):
    """model, OS version, update channel: what the page shows before it moves anything."""
    ub = profile.get("usb_bridge", {})
    info = {"model": ub.get("model") or profile.get("name", "unknown"), "os_version": "unknown", "channel": "unknown"}
    ota = load_json(ota_path, {}) or {}
    rel = load_json(ota.get("release", ""), {}) or {}
    if rel.get("version"):
        info["os_version"] = str(rel["version"])
    if rel.get("build") is not None:
        info["build"] = rel["build"]
    st = load_json(os.path.join(ota.get("state_dir", "/var/lib/eternalos/ota"), "state.json"), {}) or {}
    info["channel"] = st.get("channel") or ota.get("channel_default") or "unknown"
    return info


class GamesSync:
    """After a Connect copy or delete in the `games` root: sync the games index (and the 3DS install) in a background thread. Bursts coalesce:
    a change while a sync runs only sets a flag, and one more sync follows."""
    def __init__(self, library, log=print):
        self.library, self.log = library, log
        self.lock, self.running, self.dirty = threading.Lock(), False, False

    def __call__(self, root, path, kind):
        if root not in ("games", "art"):    # art arriving rebuilds the tiles of games that had none
            return
        with self.lock:
            self.dirty = True
            if self.running:
                return
            self.running = True
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            with self.lock:
                if not self.dirty:
                    self.running = False
                    return
                self.dirty = False
            try:
                r = self.library.sync(settle=0)
                self.log("games sync: " + json.dumps({k: v for k, v in r.items() if v}, sort_keys=True))
            except Exception as e:  # never take the bridge down
                self.log("games sync failed: %r" % (e,))


class MusicSync(GamesSync):
    """The same coalescing hook for the `music` root: copies the library into 3DS and DSi Sound's folders (music/sync.py)."""
    def __init__(self, music, log=print):
        super().__init__(music, log)

    def __call__(self, root, path, kind):
        if root == "music":
            super().__call__("games", path, kind)

    def _run(self):
        while True:
            with self.lock:
                if not self.dirty:
                    self.running = False
                    return
                self.dirty = False
            try:
                self.log("music sync: " + json.dumps(self.library.sync(), sort_keys=True))
            except Exception as e:  # never take the bridge down
                self.log("music sync failed: %r" % (e,))


def chain(*hooks):
    hooks = [h for h in hooks if h]
    return (lambda root, path, kind: [h(root, path, kind) for h in hooks]) if hooks else None


def melonds_running(proc="melonDS"):
    """True while a process named `proc` exists (DSi SD is only written when it isn't)."""
    try:
        for d in os.listdir("/proc"):
            if d.isdigit():
                try:
                    with open("/proc/%s/comm" % d) as f:
                        if f.read().strip() == proc[:15]:
                            return True
                except OSError:
                    pass
    except OSError:
        pass
    return False


def music_from_profile(profile):
    """-> music.sync.Music or None. Profile block `music`: {azahar, dsi_sd, state}; the library is the `music` root."""
    root = profile.get("usb_bridge", {}).get("roots", {}).get("music")
    if not root:
        return None
    from music.sync import Music  # noqa: E402
    m = profile.get("music", {})
    lib = os.path.realpath(root["path"])
    storage = os.path.dirname(lib)
    return Music(lib, m.get("state") or os.path.join(storage, "state"), m.get("azahar") or "/home/kiosk/.local/share/azahar-emu",
                 m.get("dsi_sd") or os.path.join(storage, "dsi-sd"), melonds_running, lambda s: print("eternalos-music: " + s, flush=True))


def storage_from_profile(profile):
    """-> storage.StorageReport. The volume is the card's data volume (profile games.storage, else the parent of the games root, else /storage/eternalos);
    its roots are the bridge roots plus the theme library (profile themes.library_dir)."""
    from usbbridge.storage import StorageReport  # noqa: E402
    roots = {n: r["path"] for n, r in profile.get("usb_bridge", {}).get("roots", {}).items() if n in ("games", "saves", "states", "system", "music", "screenshots", "reports")}
    games = roots.get("games")
    volume = profile.get("games", {}).get("storage") or (os.path.dirname(os.path.realpath(games)) if games else "/storage/eternalos")
    return StorageReport(volume, roots, themes_dir=profile.get("themes", {}).get("library_dir"))


def make_bridge(profile, ota_path="/etc/eternalos/ota.json", transport="usb", manage_fn=None):
    roots = profile.get("usb_bridge", {}).get("roots", {})
    hook, art_fn = None, None
    if "games" in roots:
        from games.library import Library  # noqa: E402  (the card's storage is the parent of its games root: /storage/eternalos/games -> /storage/eternalos)
        g = profile.get("games", {})
        lib = Library(g.get("storage") or os.path.dirname(os.path.realpath(roots["games"]["path"])),
                      g.get("azahar") or "/home/kiosk/.local/share/azahar-emu", art_dir=roots.get("art", {}).get("path"))
        hook = GamesSync(lib, lambda m: print("eternalos-usbd: " + m, flush=True))
        art_fn = lib.art_status if "art" in roots else None
    music = music_from_profile(profile)
    hook = chain(hook, MusicSync(music, lambda m: print("eternalos-usbd: " + m, flush=True)) if music else None)
    saves = saves_from_profile(profile, lambda: device_info(profile, ota_path)["os_version"])
    return Bridge(FileService(roots, checks=dict(GAME_CHECKS, **MUSIC_CHECKS, **ART_CHECKS), on_change=hook), lambda: device_info(profile, ota_path), MAX_CHUNK, saves=saves,
                  homes_fn=homes_from_profile(roots), crash_fn=sysbridge_call, classic_fn=lambda: sysbridge_call("classic.bios"), music=music, transport=transport, manage_fn=manage_fn, themes=themes_from_profile(profile), storage=storage_from_profile(profile), art_fn=art_fn)


def sysbridge_call(cmd, args=None, path="/run/sysbridge.sock", timeout=15):
    """One request to sysbridge (crashes.list, logs.bundle read-only; crashes.send_one{code, include_logs}): the bridge never builds or scrubs a report
    itself. Raises OSError / ValueError."""
    import socket
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.settimeout(timeout)
        c.connect(path)
        c.sendall((json.dumps(dict(args or {}, id=1, cmd=cmd)) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            d = c.recv(65536)
            if not d:
                break
            buf += d
    r = json.loads(buf)
    if not r.get("ok"):
        raise ValueError(r.get("error", "failed"))
    return r["result"]


def homes_from_profile(roots):
    """HOMES: {ready, homes:[...]} from the `system` root (the same scan sysbridge's homes.status runs); None without that root."""
    if "system" not in roots:
        return None
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sysbridge"))
    import firstboot  # noqa: E402
    path = roots["system"]["path"]

    def fn():
        r = firstboot.scan([path])
        return {"ready": r["ready"], "homes": r["homes"]}
    return fn


def serve(read, write, bridge, lock, stop):
    """read() -> one request transfer (b'' / OSError = host gone), write(bytes) = one reply transfer."""
    while not stop.is_set():
        try:
            msg = read()
        except OSError:
            with lock:
                bridge.disconnect()
            stop.wait(0.2)
            continue
        if not msg:
            continue
        with lock:
            reply = bridge.process(msg)
        try:
            write(reply)
        except OSError:
            with lock:
                bridge.disconnect()


def ep0_events(ep0, bridge, lock, stop, log=lambda m: None):
    """Reads FunctionFS events: a host that left (DISABLE/UNBIND) drops the open uploads (their staging files stay for resume);
    vendor/standard requests aimed at the function are not served, so they are stalled."""
    while not stop.is_set():
        try:
            raw = os.read(ep0, 12)
        except OSError:
            return
        if len(raw) < 12:
            return
        typ, setup = G.parse_event(raw)
        if typ in (G.EV_DISABLE, G.EV_UNBIND):
            with lock:
                bridge.disconnect()
            log("host left")
        elif typ == G.EV_ENABLE:
            log("host configured the interface")
        elif typ == G.EV_SETUP:
            try:
                if setup[0] & 0x80:
                    os.write(ep0, b"")
                else:
                    os.read(ep0, 0)
            except OSError:
                pass


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="/etc/eternalos/device.json")
    ap.add_argument("--configfs", default="/sys/kernel/config")
    ap.add_argument("--ota", default="/etc/eternalos/ota.json")
    a = ap.parse_args(argv)
    profile = load_json(a.profile, {}) or {}
    cfg = profile.get("usb_bridge", {}).get("gadget", {})
    log = lambda m: print("eternalos-usbd: " + m, flush=True)
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sysbridge"))
    import connectwifi  # noqa: E402
    from dev import iface_addr  # noqa: E402
    manage = connectwifi.manage_fn((profile.get("connect") or {}).get("dir") or "/var/lib/eternalos/connect", "usb", iface_addr)   # HELLO tells the page where Connect is served over the cable's network
    bridge, lock, stop = make_bridge(profile, a.ota, manage_fn=manage), threading.Lock(), threading.Event()
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: stop.set())
    gad = G.Gadget(cfg, G.Configfs(a.configfs))
    gad.build()
    try:
        G.mount_ffs(gad.ffs_dir)
        ep0 = os.open(os.path.join(gad.ffs_dir, "ep0"), os.O_RDWR | os.O_CLOEXEC)
        os.write(ep0, G.ffs_descriptors())
        os.write(ep0, G.ffs_strings())
        threading.Thread(target=ep0_events, args=(ep0, bridge, lock, stop, log), daemon=True).start()
        ep_out = os.open(os.path.join(gad.ffs_dir, "ep1"), os.O_RDONLY | os.O_CLOEXEC)
        ep_in = os.open(os.path.join(gad.ffs_dir, "ep2"), os.O_WRONLY | os.O_CLOEXEC)
        log("gadget up on %s" % gad.bind())
        cap = MAX_CHUNK + 4096
        threading.Thread(target=serve, args=(lambda: os.read(ep_out, cap), lambda b: os.write(ep_in, b), bridge, lock, stop),
                         daemon=True).start()
        print("ready", flush=True)
        stop.wait()
    finally:
        gad.teardown()
        try:
            os.system("umount %s" % gad.ffs_dir)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
