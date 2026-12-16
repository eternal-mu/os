#!/usr/bin/env python3
"""A small client for the Wi-Fi transport (installer/PROTOCOL.md "Wi-Fi transport"): used by the unit tests and the VM proof, and a
reference for what a browser has to do.

  wificlient.py HOST PORT PASSWORD [list ROOT [PATH] | homes | info]"""
import json
import os
import socket
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "sysbridge"))
import connectwifi  # noqa: E402
from usbbridge import wsframe as W  # noqa: E402
from usbbridge.wire import CAP_WIFI, CMD, REPLY_ERR, REPLY_OK, decode, encode  # noqa: E402


class BridgeError(Exception):
    def __init__(self, code, aux=0, message=""):
        super().__init__("bridge error %d (aux %d): %s" % (code, aux, message))
        self.code, self.aux, self.message = code, aux, message


class WifiClient:
    class HandshakeFailed(Exception):
        def __init__(self, status):
            super().__init__("handshake refused: HTTP %d" % status)
            self.status = status

    def __init__(self, sock):
        self.sock, self.seq, self.parser = sock, 0, W.Parser(1 << 24, require_mask=False)
        self.events = []

    @classmethod
    def connect(cls, host, port, password=None, timeout=10):
        c = cls(socket.create_connection((host, port), timeout=timeout))
        c.handshake(host="%s:%d" % (host, port))
        if password is not None:
            c.login(password)
        return c

    # --- websocket ---
    def handshake(self, host="device", origin=None, path="/bridge"):
        import base64
        key = base64.b64encode(os.urandom(16)).decode()
        req = "GET %s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n" % (path, host, key)
        if origin:
            req += "Origin: %s\r\n" % origin
        self.sock.sendall((req + "\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            d = self.sock.recv(4096)
            if not d:
                raise EOFError("closed during the handshake")
            buf += d
        head, _, rest = buf.partition(b"\r\n\r\n")
        status = int(head.split(b" ", 2)[1])
        if status != 101:
            raise self.HandshakeFailed(status)
        if W.accept_key(key).encode() not in head:
            raise self.HandshakeFailed(0)
        if rest:
            self.events += self.parser.feed(rest)

    def send_raw(self, data):
        self.sock.sendall(data)

    def send_frame(self, opcode, payload=b"", fin=True):
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([(0x80 if fin else 0) | opcode])
        head += bytes([0x80 | n]) if n < 126 else b"\xfe" + struct.pack(">H", n) if n < 65536 else b"\xff" + struct.pack(">Q", n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i & 3] for i, b in enumerate(payload)))

    def recv_event(self):
        while not self.events:
            d = self.sock.recv(65536)
            if not d:
                raise EOFError("connection closed")
            self.events += self.parser.feed(d)
        return self.events.pop(0)

    # --- bridge messages ---
    def request(self, cmd, payload=b"", ok=False):
        """One message round trip -> (reply cmd, payload); with ok=True -> the payload, raising BridgeError for an error reply."""
        self.seq = (self.seq + 1) & 0xFFFF
        self.send_frame(W.OP_BINARY, encode(cmd, self.seq, payload))
        while True:
            ev = self.recv_event()
            if ev[0] == "message":
                break
            if ev[0] == "ping":
                self.send_frame(W.OP_PONG, ev[1])
            elif ev[0] == "close":
                raise EOFError("closed by the device (%s %s)" % (ev[1], ev[2]))
        rc, _seq, p = decode(ev[1])
        if rc == REPLY_ERR:
            code, aux = struct.unpack_from("<II", p)
            raise BridgeError(code, aux, p[8:].decode("utf-8", "replace"))
        return p if ok else (rc, p)

    def call(self, cmd, obj=None, raw=False):
        p = self.request(cmd, json.dumps(obj).encode() if obj is not None else b"", ok=True)
        return p if raw else (json.loads(p) if p else {})

    def hello(self):
        p = self.request(CMD["HELLO"], ok=True)
        v, chunk, target, free, mode, caps = struct.unpack_from("<IIQQII", p)
        out = {"version": v, "max_chunk": chunk, "target_bytes": target, "free": free, "mode": mode, "caps": caps,
               "manage_urls": []}
        if len(p) > 32:   # the JSON after the fixed fields: where Connect is served
            out["manage_urls"] = json.loads(p[32:].decode("utf-8")).get("manage_urls", [])
        return out

    def login(self, password):
        ch = self.call(CMD["AUTH_BEGIN"], {})
        self.call(CMD["AUTH"], {"nonce": ch["nonce"], "proof": connectwifi.client_proof(password, ch["salt"], ch["iterations"], ch["nonce"])})


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    c = WifiClient.connect(argv[0], int(argv[1]), argv[2])
    what = argv[3] if len(argv) > 3 else "info"
    if what == "list":
        out = c.call(CMD["LIST"], {"root": argv[4], "path": argv[5] if len(argv) > 5 else ""})
    elif what == "homes":
        out = c.call(CMD["HOMES"], {})
    else:
        out = c.call(CMD["INFO"], {})
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
