#!/usr/bin/env python3
"""A fake CL diag-report gateway for the crash-report VM run (tests/crash-reports-vm.sh). Never the real gateway.
python3 fake_diag_server.py PORT LOGFILE: answers prepare / PUT / finish like the real one and appends one JSON line per prepare body to LOGFILE."""
import json, sys
from http.server import BaseHTTPRequestHandler, HTTPServer


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        if body.get("action") == "prepare":
            with open(sys.argv[2], "a") as f:
                f.write(json.dumps(body) + "\n")
            self._send(200, {"code": body.get("code") or "KR-TEST-0000", "path": "fake/%s.zip" % body.get("code"), "token": "t"})
        else:
            self._send(200, {"ok": True})

    def do_PUT(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        self._send(200, {"ok": True})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(sys.argv[1])), H).serve_forever()
