"""Wire framing for the ds-os USB bridge, device side. Spec: installer/PROTOCOL.md (version 2). Mirrors
installer/site/lib/protocol.mjs; tests/unit/test_usbbridge_wire.py pins the two to the same bytes."""
import struct
import zlib

MAGIC = 0x31495344  # "DSI1" little endian
HEADER = 16
VERSION = 2
ALIGN = 512
REPLY_OK = 0x80
REPLY_ERR = 0xFF

CMD = {"HELLO": 1, "BEGIN": 2, "CHUNK": 3, "END_ENTRY": 4, "DONE": 5, "ABORT": 6,
       "INFO": 0x10, "LIST": 0x11, "STAT": 0x12, "GET": 0x13, "PUT_BEGIN": 0x14, "PUT_CHUNK": 0x15, "PUT_END": 0x16,
       "DELETE": 0x17, "FREE": 0x18, "SAVES": 0x19, "HOMES": 0x1A, "MUSIC": 0x1B,
       "CRASHES": 0x1C, "LOGS": 0x1D, "CRASH_SEND": 0x1E, "THEMES": 0x1F,
       "AUTH_BEGIN": 0x20, "AUTH": 0x21,   # the two Wi-Fi-only verbs (installer/PROTOCOL.md, Wi-Fi transport)
       "STORAGE": 0x22, "CLASSIC": 0x23, "ART": 0x24}   # 0x1B is MUSIC (the music branch)
ERR = {"BAD_MAGIC": 1, "BAD_CRC": 2, "BAD_STATE": 3, "TOO_BIG": 4, "IO": 5, "BAD_PATH": 6, "GAP": 7, "VERIFY": 8,
       "UNSUPPORTED": 9, "NOT_FOUND": 10, "EXISTS": 11, "IS_DIR": 12, "BAD_ROOT": 13, "READONLY": 14,
       "NO_SPACE": 15, "BAD_REQUEST": 16, "GAME_REFUSED": 17, "AUTH_REQUIRED": 18, "AUTH_FAILED": 19, "LOCKED_OUT": 20,
       "USB_ONLY": 21}
MODE_INSTALL, MODE_RUNNING = 1, 2
CAP_INSTALL, CAP_FILES, CAP_WIFI = 1, 2, 4


class ProtocolError(Exception):
    def __init__(self, code, message="", aux=0):
        super().__init__(message)
        self.code, self.aux, self.message = code, aux, message


def crc32(data, crc=0):
    return zlib.crc32(data, crc) & 0xFFFFFFFF


def encode(cmd, seq, payload=b""):
    total = HEADER + len(payload)
    pad = b"\0" if total % ALIGN == 0 else b""
    return struct.pack("<IBBHII", MAGIC, cmd, 0, seq & 0xFFFF, len(payload), crc32(payload) if payload else 0) + bytes(payload) + pad


def decode(msg):
    """-> (cmd, seq, payload). Raises ProtocolError(BAD_MAGIC / BAD_CRC) on a damaged message."""
    if len(msg) < HEADER:
        raise ProtocolError(ERR["BAD_MAGIC"], "short message")
    magic, cmd, _flags, seq, length, crc = struct.unpack_from("<IBBHII", msg)
    if magic != MAGIC:
        raise ProtocolError(ERR["BAD_MAGIC"], "bad magic")
    if HEADER + length > len(msg):
        raise ProtocolError(ERR["BAD_MAGIC"], "truncated message")
    payload = bytes(msg[HEADER:HEADER + length])
    if (crc32(payload) if length else 0) != crc:
        raise ProtocolError(ERR["BAD_CRC"], "bad payload crc")
    return cmd, seq, payload


def error_payload(code, message="", aux=0):
    return struct.pack("<II", code, aux) + message.encode("utf-8")[:200]
