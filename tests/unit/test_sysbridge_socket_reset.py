"""E2E 2026-12-16: a client that resets the connection (Azahar's NetBridge across a suspend, a killed script) made socketserver print a 20-line
traceback into the journal ("Exception occurred during processing of request"). A hung-up client is not an error."""
import os
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
sys.path.insert(0, os.path.join(ROOT, "sysbridge"))
from sysbridge import make_server  # noqa: E402


class Bridge:
    def handle(self, req):
        return {"pong": True}


class ResetClient(unittest.TestCase):
    def test_reset_by_peer_is_quiet(self):
        d = tempfile.mkdtemp()
        path = d + "/s.sock"
        srv = make_server(path, Bridge())
        errors = []
        srv.handle_error = lambda request, client_address: errors.append(sys.exc_info()[1])
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            c = socket.socket(socket.AF_UNIX)
            c.connect(path)
            c.sendall(b'{"cmd":"x","id":1}\n')
            time.sleep(0.2)   # the reply is now in our receive queue, unread: closing with unread data makes the server's next read fail with ECONNRESET
            c.close()
            time.sleep(0.3)
            self.assertEqual(errors, [])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
