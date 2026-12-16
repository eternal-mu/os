"""STUB (red phase)."""
OP_CONT, OP_TEXT, OP_BINARY, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 8, 9, 10


class WSError(Exception):
    def __init__(self, code, text=""):
        super().__init__(text)
        self.code, self.text = code, text


class HandshakeError(Exception):
    def __init__(self, status, text=""):
        super().__init__(text)
        self.status, self.text = status, text


def accept_key(key): return None
def check_handshake(headers): return None
def frame(opcode, payload=b"", fin=True): return None
def close_payload(code, reason=""): return None


class Parser:
    def __init__(self, max_message=1 << 20):
        pass
    def feed(self, data): return None
