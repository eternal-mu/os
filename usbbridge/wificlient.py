"""STUB (red phase)."""


class BridgeError(Exception):
    def __init__(self, code, aux=0, message=""):
        super().__init__(message)
        self.code, self.aux, self.message = code, aux, message


class WifiClient:
    class HandshakeFailed(Exception):
        status = 0

    def __init__(self, sock):
        self.sock = sock
