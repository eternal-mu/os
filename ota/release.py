"""Release building and a local range-capable test server. Used by tools/ota-make-release and the tests.
The signing seed comes from a key file the caller names, or the public TEST key; the real key never lives in this repo."""
import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import socketserver
import threading
import time

from . import ed25519
from .errors import OtaError
from .testkey import TEST_SEED


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _blob(src, out_dir, ext, url_prefix=None):
    sha = sha256_file(src)
    os.makedirs(os.path.join(out_dir, "blobs"), exist_ok=True)
    rel = f"blobs/{sha}.{ext}"
    dst = os.path.join(out_dir, rel)
    if not os.path.exists(dst):
        shutil.copyfile(src, dst)
    return {"url": (url_prefix + rel) if url_prefix else rel, "size": os.path.getsize(src), "sha256": sha}


EXPIRES_DAYS = 90  # a quiet channel needs a re-publish (same release, fresh manifest) inside this window


def build_release(out, channel, version, build, system, boots, seed=TEST_SEED, min_build=0, notes="", released="", url_prefix=None, components=None, expires=None):
    """boots: {device: (path, kind, rev)}. Writes <out>/<channel>/{manifest.json,manifest.json.sig,blobs/}; returns the manifest.
    url_prefix: blob urls become url_prefix + 'blobs/<sha256>.<ext>' (absolute, e.g. a release host) instead of relative paths."""
    d = os.path.join(out, channel)
    os.makedirs(d, exist_ok=True)
    if os.path.getsize(system) == 0:
        raise OtaError("empty_image", system)
    m = {"format": 1, "channel": channel, "version": version, "build": build, "released": released, "min_build": min_build,
         "notes": notes, "system": dict(_blob(system, d, "img", url_prefix), kind="raw"), "boot": {}}
    for dev, (path, kind, rev) in boots.items():
        if os.path.getsize(path) == 0:
            raise OtaError("empty_image", path)
        m["boot"][dev] = dict(_blob(path, d, "boot", url_prefix), kind=kind, rev=rev)
    if expires is None:  # signed freshness limit (SR-13): the device refuses this manifest after it; re-publish before then
        expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + EXPIRES_DAYS * 86400))
    if expires:          # "" builds the old format without the key (tests)
        m["expires"] = expires
    if components:
        m["components"] = components  # {name: {version, url, size, sha256}}: side files such as the Homebrew Launcher (tests/homebrew/verify-hbmenu.sh prints the entry)
    raw = json.dumps(m, indent=1, sort_keys=True).encode()
    with open(os.path.join(d, "manifest.json"), "wb") as f:
        f.write(raw)
    with open(os.path.join(d, "manifest.json.sig"), "w") as f:
        f.write(base64.b64encode(ed25519.sign(seed, raw)).decode() + "\n")
    return m


class RangeHandler(http.server.SimpleHTTPRequestHandler):
    """Static files with single-range support (what a real static host does). `drop_after`, if set on the server, cuts
    the first body of a blob after that many bytes (tests: an interrupted download)."""

    def log_message(self, *a):
        pass

    def send_head(self):
        m = re.match(r"/r(\d+)(/.*)$", self.path)
        if m:  # stands in for GitHub: /rN/<path> redirects N times (absolute Location, like the CDN hand-off), /r0/<path> serves <path>
            self.server.hits.append((self.path, self.headers.get("Range")))
            if int(m.group(1)) > 0:
                self.send_response(302)
                self.send_header("Location", f"http://{self.headers['Host']}/r{int(m.group(1)) - 1}{m.group(2)}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            self.path = m.group(2)
        path = self.translate_path(self.path)
        rng = self.headers.get("Range")
        if not rng or not os.path.isfile(path):
            return super().send_head()
        m = re.match(r"bytes=(\d+)-(\d*)$", rng)
        size = os.path.getsize(path)
        if not m or int(m.group(1)) >= size:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None
        a = int(m.group(1))
        b = min(int(m.group(2)) if m.group(2) else size - 1, size - 1)
        f = open(path, "rb")
        f.seek(a)
        self.send_response(206)
        self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.send_header("Content-Length", str(b - a + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        self._left = b - a + 1
        return f

    def copyfile(self, src, dst):
        left = getattr(self, "_left", None)
        drop = getattr(self.server, "drop_after", None)
        self.server.requests.append((self.path, self.headers.get("Range")))
        if drop is not None and "/blobs/" in self.path and not getattr(self.server, "dropped", False) and not self.headers.get("Range"):
            self.server.dropped = True
            dst.write(src.read(drop))
            dst.flush()
            self.close_connection = True
            return
        while left is None or left > 0:
            b = src.read(min(65536, left) if left is not None else 65536)
            if not b:
                break
            dst.write(b)
            if left is not None:
                left -= len(b)


class _Srv(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass  # a client dropping mid-body is the point of some tests


def serve(root, port=0, drop_after=None):
    """Start in a thread. Returns (server, base_url); server.requests lists (path, Range) of every body served; hits also lists the /rN/ redirect hops."""
    h = lambda *a, **k: RangeHandler(*a, directory=root, **k)  # noqa: E731
    srv = _Srv(("127.0.0.1", port), h)
    srv.requests, srv.hits, srv.drop_after = [], [], drop_after
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}/"
