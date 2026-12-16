#!/usr/bin/env python3
"""A fake diag-report gateway for the crash-report VM run (tests/crash-reports-vm.sh). Never the real gateway.
python3 fake_diag_server.py PORT LOGFILE: speaks the REP9 chunked protocol (begin / signed PUT per part / finish) and, when a report is finished,
appends one JSON line to LOGFILE: {"begin": <the begin body>, "manifest": <manifest.json>, "text": <every text entry of the zip, joined>}."""
import hashlib, io, json, sys, zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer

BEGUN, PARTS = {}, {}


class H(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("content-type", "application/json"); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
        a, code = body.get("action"), body.get("code")
        if a == "begin":
            BEGUN[code] = body
            self._send(200, {"code": code, "status": "pending", "expires_in": 7200,
                             "parts": [{"n": p["n"], "path": "pending/a/h/%s/part-%d" % (code, p["n"]), "token": "t"} for p in body["parts"]]})
        elif a == "finish":
            b = BEGUN.get(code)
            data = b"".join(PARTS.get("pending/a/h/%s/part-%d" % (code, p["n"]), b"") for p in (b or {}).get("parts", []))
            if not b or hashlib.sha256(data).hexdigest() != b["sha256"]:
                return self._send(422, {"error": "parts_incomplete", "parts": [1]})
            z = zipfile.ZipFile(io.BytesIO(data))
            text = "\n".join(z.read(n).decode("utf-8", "replace") for n in z.namelist() if n.endswith((".txt", ".json")) and n != "manifest.json")
            with open(sys.argv[2], "a") as f:
                f.write(json.dumps({"begin": b, "manifest": json.loads(z.read("manifest.json")), "text": text}) + "\n")
            self._send(200, {"status": "stored"})
        else:
            self._send(200, {"ok": True})

    def do_PUT(self):
        PARTS[self.path.split("/diag-reports/")[1].split("?")[0]] = self.rfile.read(int(self.headers.get("content-length", 0)))
        self._send(200, {"ok": True})

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", int(sys.argv[1])), H).serve_forever()
