"""WebSocket (RFC 6455) handshake and framing for the Wi-Fi transport, stdlib only. The parser is incremental (`feed` takes whatever
a recv returned), so a read timeout never loses half a frame. Client frames must be masked; only binary data messages are accepted
(a text frame closes the connection with 1003). Control frames may arrive between the fragments of a message."""
import base64
import hashlib
import struct

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


class WSError(Exception):
    """A protocol violation: the connection is closed with this RFC 6455 status code."""
    def __init__(self, code, text=""):
        super().__init__(text)
        self.code, self.text = code, text


class HandshakeError(Exception):
    def __init__(self, status, text=""):
        super().__init__(text)
        self.status, self.text = status, text


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def check_handshake(headers):
    """headers: lower-case name -> value. Returns the Sec-WebSocket-Accept value or raises HandshakeError."""
    if headers.get("upgrade", "").lower() != "websocket" or "upgrade" not in [t.strip().lower() for t in headers.get("connection", "").split(",")]:
        raise HandshakeError(400, "not a WebSocket upgrade")
    if headers.get("sec-websocket-version") != "13":
        raise HandshakeError(426, "version 13 only")
    key = headers.get("sec-websocket-key", "")
    try:
        if len(base64.b64decode(key, validate=True)) != 16:
            raise ValueError
    except ValueError:
        raise HandshakeError(400, "bad Sec-WebSocket-Key")
    return accept_key(key)


def frame(opcode, payload=b"", fin=True):
    """One server frame (never masked)."""
    n = len(payload)
    head = bytes([(0x80 if fin else 0) | opcode])
    if n < 126:
        head += bytes([n])
    elif n < 65536:
        head += b"\x7e" + struct.pack(">H", n)
    else:
        head += b"\x7f" + struct.pack(">Q", n)
    return head + bytes(payload)


def close_payload(code, reason=""):
    return struct.pack(">H", code) + reason.encode("utf-8")[:120]


class Parser:
    def __init__(self, max_message=1 << 20, require_mask=True):
        self.require_mask = require_mask   # the server side requires it; the client side (wificlient.py) reads unmasked server frames
        self.max, self.buf = max_message, bytearray()
        self.msg, self.started = bytearray(), False

    def feed(self, data):
        """-> list of ("message", bytes) | ("ping", bytes) | ("pong", bytes) | ("close", code, reason). Raises WSError."""
        self.buf += data
        out = []
        while True:
            ev = self._one()
            if ev is None:
                return out
            if ev is not False:
                out.append(ev)

    def _one(self):
        b = self.buf
        if len(b) < 2:
            return None
        fin, rsv, op = b[0] & 0x80, b[0] & 0x70, b[0] & 0x0F
        masked, n, pos = b[1] & 0x80, b[1] & 0x7F, 2
        if rsv or op in (3, 4, 5, 6, 7) or op > 10:
            raise WSError(1002, "reserved bits or opcode")
        if self.require_mask and not masked:
            raise WSError(1002, "client frames must be masked")
        ctl = op >= 8
        if ctl and (not fin or n > 125):
            raise WSError(1002, "bad control frame")
        if n == 126:
            if len(b) < 4:
                return None
            n, pos = struct.unpack_from(">H", b, 2)[0], 4
        elif n == 127:
            if len(b) < 10:
                return None
            n, pos = struct.unpack_from(">Q", b, 2)[0], 10
        if not ctl and len(self.msg) + n > self.max:   # judged from the header: nothing of an oversized frame is buffered
            raise WSError(1009, "message too big")
        klen = 4 if masked else 0
        if len(b) < pos + klen + n:
            return None
        key = bytes(b[pos:pos + klen])
        raw = bytes(b[pos + klen:pos + klen + n])
        del b[:pos + klen + n]
        payload = (bytes(c ^ key[i & 3] for i, c in enumerate(raw)) if masked else raw) if n else b""
        if op == OP_PING:
            return ("ping", payload)
        if op == OP_PONG:
            return ("pong", payload)
        if op == OP_CLOSE:
            if len(payload) == 1:
                raise WSError(1002, "bad close payload")
            if not payload:
                return ("close", 1005, "")
            try:
                return ("close", struct.unpack(">H", payload[:2])[0], payload[2:].decode("utf-8"))
            except UnicodeDecodeError:
                raise WSError(1007, "bad close reason")
        if op == OP_TEXT:
            raise WSError(1003, "binary messages only")
        if op == OP_BINARY:
            if self.started:
                raise WSError(1002, "new message inside a fragmented one")
            self.started = True
        elif not self.started:
            raise WSError(1002, "continuation without a message")
        self.msg += payload
        if fin:
            m, self.msg, self.started = bytes(self.msg), bytearray(), False
            return ("message", m)
        return False
