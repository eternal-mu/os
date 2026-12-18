#!/usr/bin/env python3
"""eternalos-connect: Connect over Wi-Fi (docs/connect-wifi.md, installer/PROTOCOL.md "Wi-Fi transport"). One HTTP + WebSocket server, stdlib only,
bound to the Wi-Fi interface's address and nothing else, and only while the `connect.wifi` setting is on. It serves the Connect
manage app's static files and, at /bridge, the same protocol v2 messages as the USB bridge (one WebSocket binary message = one bridge
message) through service.py, after a password login (sysbridge/connectwifi.py).

  wifi.py [--profile /etc/eternalos/device.json] [--ota /etc/eternalos/ota.json] [--state-dir /var/lib/eternalos/connect]
          [--webroot /usr/share/eternalos/connect] [--port N]
Exit 3: the setting is off (state file says so, or is missing); the unit then does nothing."""
import argparse
import ipaddress
import json
import mimetypes
import os
import signal
import socket
import socketserver
import struct
import sys
import threading
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(HERE, "..", "sysbridge"))
import connectwifi  # noqa: E402
from usbbridge import mdns, wsframe as W  # noqa: E402
from usbbridge.wire import CMD, ERR, HEADER, MAGIC, REPLY_ERR, REPLY_OK, ProtocolError, decode, encode, error_payload  # noqa: E402

MAX_HEAD = 16 * 1024
WEBROOT = "/usr/share/eternalos/connect"
STATE_DIR = "/var/lib/eternalos/connect"
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".wasm": "application/wasm", ".txt": "text/plain; charset=utf-8", ".png": "image/png",
         ".webmanifest": "application/manifest+json"}
REASONS = {200: "OK", 400: "Bad Request", 403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed", 426: "Upgrade Required", 431: "Request Header Fields Too Large",
           503: "Service Unavailable"}
PRE_AUTH_MAX = 8 * 1024   # the largest message an unauthenticated peer may send: HELLO and the two AUTH verbs are far smaller (docs/security-review.md SR-01)
MAX_PER_PEER, MAX_TOTAL = 12, 48   # open connections: a browser opens about six at once; more than that from one address is a flood (SR-02)


def _jr(o):
    return json.dumps(o, separators=(",", ":")).encode("utf-8")


class Registry:
    """At most one logged-in session: a new login takes over, and the old session is logged out and loses its open uploads."""
    def __init__(self):
        self.lock, self.current = threading.Lock(), None

    def take(self, session):
        with self.lock:
            old, self.current = self.current, session
        if old is not None and old is not session:
            old.retire()

    def release(self, session):
        with self.lock:
            if self.current is session:
                self.current = None


class Session:
    """One connection's protocol state. Before login only HELLO and the two AUTH verbs are answered."""
    def __init__(self, bridge, auth, lock, registry=None, trusted=False):
        self.bridge, self.auth, self.lock, self.registry = bridge, auth, lock, registry or Registry()
        self.authed, self.trusted = False, trusted
        if trusted:                              # a peer proven to be on the USB link: logged in from the start (docs/connect-wifi.md, "USB link")
            self.registry.take(self)
            self.authed = True

    @staticmethod
    def _err(seq, name, text="", aux=0):
        return encode(REPLY_ERR, seq, error_payload(ERR[name], text, aux))

    def process(self, msg):
        try:
            cmd, seq, payload = decode(msg)
        except ProtocolError:
            with self.lock:
                return self.bridge.process(msg)         # the usual BAD_MAGIC / BAD_CRC reply
        if cmd == CMD["AUTH_BEGIN"]:
            return self._begin(seq)
        if cmd == CMD["AUTH"]:
            return self._login(seq, payload)
        if cmd != CMD["HELLO"] and not self.authed:
            return self._err(seq, "AUTH_REQUIRED", "log in first")
        with self.lock:
            return self.bridge.process(msg)

    def _begin(self, seq):
        if self.authed and self.trusted:
            return encode(CMD["AUTH_BEGIN"] | REPLY_OK, seq, _jr({"authenticated": True, "link": "usb"}))
        try:
            return encode(CMD["AUTH_BEGIN"] | REPLY_OK, seq, _jr(self.auth.challenge()))
        except connectwifi.Locked as e:
            return self._err(seq, "LOCKED_OUT", "too many wrong passwords", e.seconds)
        except connectwifi.NoCredential:
            return self._err(seq, "UNSUPPORTED", "no password set")

    def _login(self, seq, payload):
        if self.authed and self.trusted:
            return encode(CMD["AUTH"] | REPLY_OK, seq, b"")
        try:
            o = json.loads(payload.decode("utf-8")) if payload else None
        except (ValueError, UnicodeDecodeError):
            o = None
        if not isinstance(o, dict) or not isinstance(o.get("nonce"), str) or not isinstance(o.get("proof"), str):
            return self._err(seq, "BAD_REQUEST", "need {nonce, proof}")
        try:
            ok = self.auth.verify(o["nonce"], o["proof"])
        except connectwifi.Locked as e:
            return self._err(seq, "LOCKED_OUT", "too many wrong passwords", e.seconds)
        if not ok:
            left = self.auth.locked_for()
            if left:
                return self._err(seq, "LOCKED_OUT", "too many wrong passwords", left)
            return self._err(seq, "AUTH_FAILED", "wrong password", self.auth.tries_left())
        self.registry.take(self)
        self.authed = True
        return encode(CMD["AUTH"] | REPLY_OK, seq, b"")

    def retire(self):
        """Logged out (taken over, or the connection ended): open uploads are dropped, their staging files stay for resume."""
        if not self.authed:
            return
        self.authed = False
        self.registry.release(self)
        with self.lock:
            self.bridge.disconnect()


class Context:
    def __init__(self, bridge, auth, lock, webroot, registry=None, idle_s=30, max_idle=3, hosts_fn=None, trust_fn=None, max_per_peer=MAX_PER_PEER, max_total=MAX_TOTAL):
        self.bridge, self.auth, self.lock, self.webroot = bridge, auth, lock, webroot
        self.registry, self.idle_s, self.max_idle, self.hosts_fn = registry or Registry(), idle_s, max_idle, hosts_fn
        self.trust_fn = trust_fn   # peer ip -> True when that peer is provably on the USB link (no password); None on the Wi-Fi listener
        self.max_message = bridge.max_chunk + 4096
        self.max_per_peer, self.max_total, self.open, self.open_lock = max_per_peer, max_total, {}, threading.Lock()

    def admit(self, ip):
        """True and counted when this peer may open another connection; `release(ip)` after."""
        with self.open_lock:
            if sum(self.open.values()) >= self.max_total or self.open.get(ip, 0) >= self.max_per_peer:
                return False
            self.open[ip] = self.open.get(ip, 0) + 1
            return True

    def release(self, ip):
        with self.open_lock:
            n = self.open.get(ip, 0) - 1
            if n > 0:
                self.open[ip] = n
            else:
                self.open.pop(ip, None)


# --- HTTP ---

# SR-08: the page is the Connect app and nothing else. Scripts and styles only from this origin (the build has no inline script or style block; Lit sets
# style="..." attributes, hence style-src-attr), pictures also from data:/blob: (screenshots), the WebSocket only back to the device, no plugins,
# no frames, no forms, no <base>. Checked by tests/unit/test_wifi_hardening.py, and in a browser when the page changes.
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; style-src-attr 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; "
       "font-src 'self'; worker-src 'self' blob:; manifest-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def _reply(sock, status, headers=None, body=b"", head_only=False):
    h = {"Content-Length": str(len(body)), "Connection": "close", "X-Content-Type-Options": "nosniff", "Cache-Control": "no-cache",
         "Referrer-Policy": "no-referrer", "X-Frame-Options": "DENY", "Content-Security-Policy": CSP}
    h.update(headers or {})
    out = "HTTP/1.1 %d %s\r\n" % (status, REASONS.get(status, "Status")) + "".join("%s: %s\r\n" % kv for kv in h.items()) + "\r\n"
    try:
        sock.sendall(out.encode("latin-1") + (b"" if head_only else body))
    except OSError:
        pass


def _read_head(sock):
    buf = b""
    while b"\r\n\r\n" not in buf:
        if len(buf) > MAX_HEAD:
            return 431, None
        try:
            d = sock.recv(4096)
        except OSError:
            return 400, None
        if not d:
            return 400, None
        buf += d
    head = buf.split(b"\r\n\r\n", 1)[0]
    if len(head) > MAX_HEAD:
        return 431, None
    try:
        lines = head.decode("latin-1").split("\r\n")
        method, target, version = lines[0].split(" ")
        headers = {}
        for l in lines[1:]:
            k, v = l.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    except ValueError:
        return 400, None
    if not version.startswith("HTTP/1."):
        return 400, None
    return 200, (method, target, headers)


def _static_path(webroot, target):
    """-> the file to serve or None. No `..`, no backslash, no NUL, no empty components, and no symlink anywhere on the way."""
    path = urllib.parse.unquote(urllib.parse.urlsplit(target).path)
    if not path.startswith("/") or "\x00" in path or "\\" in path:
        return None
    parts = path[1:].split("/")
    if path.endswith("/"):
        parts[-1] = "index.html"
    elif path == "/":
        parts = ["index.html"]
    if any(p in ("", ".", "..") for p in parts):
        return None
    root = os.path.realpath(webroot)
    full = os.path.join(root, *parts)
    if os.path.realpath(full) != full or not os.path.isfile(full):
        return None
    return full


def _host_ok(ctx, headers):
    if ctx.hosts_fn is None:
        return True
    host = headers.get("host", "").lower()
    host = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    return host in {h.lower() for h in ctx.hosts_fn()}


def serve_connection(sock, ctx, peer=("", 0)):
    """One accepted connection: a static file, or the /bridge WebSocket. Always closes the socket."""
    ip = peer[0]
    if not ctx.admit(ip):
        _reply(sock, 503, {"Retry-After": "5"}, b"too many connections\n")
        try:
            sock.close()
        except OSError:
            pass
        return
    try:
        sock.settimeout(10)
        st, req = _read_head(sock)
        if req is None:
            return _reply(sock, st, body=b"bad request\n")
        method, target, headers = req
        if not _host_ok(ctx, headers):
            return _reply(sock, 400, body=b"unknown host name\n")
        path = urllib.parse.urlsplit(target).path
        if path == "/bridge":
            return _bridge(sock, ctx, method, headers, peer)
        if method not in ("GET", "HEAD"):
            return _reply(sock, 405, {"Allow": "GET, HEAD"}, b"method not allowed\n")
        f = _static_path(ctx.webroot, target)
        if f is None:
            return _reply(sock, 404, body=b"not found\n")
        try:
            with open(f, "rb") as fh:
                body = fh.read()
        except OSError:
            return _reply(sock, 404, body=b"not found\n")
        ext = os.path.splitext(f)[1].lower()
        _reply(sock, 200, {"Content-Type": TYPES.get(ext) or mimetypes.guess_type(f)[0] or "application/octet-stream"}, body, head_only=method == "HEAD")
    finally:
        ctx.release(ip)
        try:
            sock.close()
        except OSError:
            pass


def _bridge(sock, ctx, method, headers, peer=("", 0)):
    if method != "GET" or "upgrade" not in headers:
        return _reply(sock, 426, {"Upgrade": "websocket"}, b"WebSocket only\n")
    origin = headers.get("origin")
    if origin is not None and origin.lower() != "http://" + headers.get("host", "").lower():
        return _reply(sock, 403, body=b"cross-site connections are refused\n")   # a page from elsewhere cannot drive the bridge
    try:
        accept = W.check_handshake(headers)
    except W.HandshakeError as e:
        return _reply(sock, e.status, {"Upgrade": "websocket"} if e.status == 426 else None, (e.text + "\n").encode())
    sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Accept: %s\r\n\r\n" % accept).encode())
    session = Session(ctx.bridge, ctx.auth, ctx.lock, ctx.registry, trusted=bool(ctx.trust_fn and ctx.trust_fn(peer[0])))
    try:
        _ws_loop(sock, ctx, session)
    finally:
        session.retire()


def _ws_loop(sock, ctx, session):
    parser, idle = W.Parser(ctx.max_message), 0
    sock.settimeout(ctx.idle_s)

    def send(op, payload=b""):
        sock.sendall(W.frame(op, payload))

    try:
        while True:
            try:
                data = sock.recv(65536)
            except socket.timeout:
                idle += 1
                if idle >= ctx.max_idle:
                    return send(W.OP_CLOSE, W.close_payload(1001, "idle"))
                send(W.OP_PING)
                continue
            if not data:
                return
            idle = 0
            parser.max = ctx.max_message if session.authed else min(PRE_AUTH_MAX, ctx.max_message)
            try:
                events = parser.feed(data)
            except W.WSError as e:
                return send(W.OP_CLOSE, W.close_payload(e.code, e.text))
            for ev in events:
                if ev[0] == "message":
                    send(W.OP_BINARY, session.process(ev[1]))
                elif ev[0] == "ping":
                    send(W.OP_PONG, ev[1])
                elif ev[0] == "close":
                    return send(W.OP_CLOSE, W.close_payload(ev[1] if 1000 <= ev[1] < 5000 else 1000))
    except OSError:
        return


# --- listener ---

class _Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, ctx, device=None, bind_device=None):
        self.ctx, self.conns, self.conn_lock = ctx, set(), threading.Lock()
        self.device, self.bind_device, self.device_bound = device, bind_device or _bind_device, False
        super().__init__(addr, _Handler)

    def server_bind(self):
        if self.device:   # only packets that arrive on this interface reach the socket: a Wi-Fi host cannot talk to the USB listener by routing to its address
            try:
                self.bind_device(self.socket, self.device)
                self.device_bound = True
            except OSError:
                self.device_bound = False
        super().server_bind()

    def drop_all(self):
        with self.conn_lock:
            conns = list(self.conns)
        for c in conns:
            try:
                c.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


def _bind_device(sock, device):
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode() + b"\0")


class _Handler(socketserver.BaseRequestHandler):
    def handle(self):
        with self.server.conn_lock:
            self.server.conns.add(self.request)
        try:
            serve_connection(self.request, self.server.ctx, self.client_address)
        finally:
            with self.server.conn_lock:
                self.server.conns.discard(self.request)


class Listener:
    """Keeps one listening socket matching (setting on, Wi-Fi address). Never 0.0.0.0, never another interface."""
    def __init__(self, ctx, enabled_fn, addr_fn, port=0, bind=None, log=lambda m: None, device=None, bind_device=None):
        self.ctx, self.enabled_fn, self.addr_fn, self.port, self.log = ctx, enabled_fn, addr_fn, port, log
        self.device, self.bind_device = device, bind_device
        self.server, self.thread, self.bound = None, None, None

    @property
    def device_bound(self):
        return bool(self.server and self.server.device_bound)

    def reconcile(self):
        """True when the listener changed."""
        want = self.addr_fn() if self.enabled_fn() else None
        if want == self.bound:
            return False
        self.close()
        if want:
            try:
                self.server = _Server((want, self.port), self.ctx, self.device, self.bind_device)
            except OSError as e:
                self.log("cannot listen on %s:%s: %s" % (want, self.port, e))
                return True
            self.bound = want
            self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.2}, daemon=True)
            self.thread.start()
            self.log("listening on %s:%d%s" % (want, self.server.server_address[1], " (bound to " + self.device + ")" if self.device_bound else ""))
        return True

    def close(self):
        srv, self.server, self.bound = self.server, None, None
        if srv is not None:
            srv.shutdown()
            srv.server_close()
            srv.drop_all()


def link_trust(listener_fn, network_fn):
    """trust_fn for the USB-network listener. A peer is trusted only when the socket is bound to the usb0 device (so the packet came in on that
    interface) AND its address is inside the network usb0 is configured with. Anything else must log in with the password."""
    def trusted(ip):
        try:
            net = network_fn()
            return bool(net) and bool(listener_fn().device_bound) and ipaddress.ip_address(ip) in net
        except ValueError:
            return False
    return trusted


# --- daemon ---

def read_state(state_dir):
    try:
        with open(os.path.join(state_dir, "connect.json")) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", default="/etc/eternalos/device.json")
    ap.add_argument("--ota", default="/etc/eternalos/ota.json")
    ap.add_argument("--state-dir", default=STATE_DIR)
    ap.add_argument("--webroot", default=WEBROOT)
    ap.add_argument("--port", type=int)
    a = ap.parse_args(argv)
    log = lambda m: print("eternalos-connect: " + m, flush=True)

    def on(key):
        return read_state(a.state_dir).get(key) is True

    st = read_state(a.state_dir)
    if not (st.get("enabled") is True or st.get("usb") is True):
        log("Connect over Wi-Fi is off and the USB network is not served: not starting")
        return 3
    from usbbridge import usbd
    profile = usbd.load_json(a.profile, {}) or {}
    from dev import iface_addr
    wifi_if, usb_if = connectwifi.wifi_iface(profile), connectwifi.usb_iface(profile)
    wifi_ip, usb_ip = (lambda: iface_addr(wifi_if)), (lambda: iface_addr(usb_if))
    name = lambda: read_state(a.state_dir).get("name") or connectwifi.DEFAULT_NAME

    def cred():
        s = read_state(a.state_dir)
        return {k: s[k] for k in ("salt", "iterations", "key")} if all(k in s for k in ("salt", "iterations", "key")) else None

    import copy
    base = usbd.make_bridge(profile, a.ota, transport="wifi")
    lock, auth, registry = threading.Lock(), connectwifi.Auth(cred), Registry()

    def bridge_for(transport, link, ip):   # one file service and one upload table behind both links
        b = copy.copy(base)
        b.transport, b.manage_fn = transport, connectwifi.manage_fn(a.state_dir, link, lambda _i: ip())
        return b

    def hosts(ip):
        return lambda: {x for x in (ip(), name() + ".local", name()) if x}

    port = a.port or int(st.get("port", connectwifi.DEFAULT_PORT))
    wctx = Context(bridge_for("wifi", "wifi", wifi_ip), auth, lock, a.webroot, registry, hosts_fn=hosts(wifi_ip))
    uctx = Context(bridge_for("usbnet", "usb", usb_ip), auth, lock, a.webroot, registry, hosts_fn=hosts(usb_ip))
    wl = Listener(wctx, lambda: on("enabled"), wifi_ip, port=port, log=log)
    ul = Listener(uctx, lambda: on("usb"), usb_ip, port=port, log=log, device=usb_if)
    uctx.trust_fn = link_trust(lambda: ul, lambda: connectwifi.iface_network(usb_if))
    stop = threading.Event()
    for sg in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sg, lambda *_: stop.set())
    if st.get("own_mdns"):   # one responder per link, each answering with that link's address
        threading.Thread(target=_mdns_loop, args=(name, wifi_ip, lambda: on("enabled"), stop, log), daemon=True).start()
        threading.Thread(target=_mdns_loop, args=(name, usb_ip, lambda: on("usb"), stop, log), daemon=True).start()
    while not stop.is_set():
        wl.reconcile()
        ul.reconcile()
        if not (on("enabled") or on("usb")):
            break
        stop.wait(3)
    wl.close()
    ul.close()
    return 0


def _mdns_loop(name, ip, active, stop, log):
    sock, joined = None, None
    while not stop.is_set():
        cur = ip() if active() else None
        if cur != joined:
            if sock:
                sock.close()
                sock = None
            joined = cur
            if cur:
                try:
                    sock = mdns.open_socket(cur)
                    log("answering %s.local on %s" % (name(), cur))
                except OSError as e:
                    log("mDNS unavailable: %s" % e)
                    joined = None
                    stop.wait(10)
                    continue
        if sock:
            mdns.Responder(sock, name(), ip).serve_once()
        else:
            stop.wait(3)


if __name__ == "__main__":
    sys.exit(main())
