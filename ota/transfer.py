"""Fetching (HTTP with Range resume) and the write sinks. Nothing here decides policy; the engine does."""
import hashlib
import os
import re
import shutil
import ssl
import tarfile
import urllib.error
import urllib.parse
import urllib.request

from .errors import OtaError

CHUNK = 256 * 1024


class Response:
    """status: 200 (body starts at 0) or 206 (body starts at `start`); `read(n)` returns b'' at the end."""

    def __init__(self, status, start, read, close):
        self.status, self.start, self.read, self.close = status, start, read, close


MAX_REDIRECTS = 5
# OpenSSL X509_V_ERR_CERT_{NOT_YET_VALID,HAS_EXPIRED}.
CERT_DATE_ERRORS = (9, 10)


def check_scheme(url, allow_http):
    """HTTPS only. Plain http is for the local test server and needs `allow_http` (ota.json, never set on a device)."""
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme != "https" and not (scheme == "http" and allow_http):
        raise OtaError("insecure_url", f"{scheme or 'no'} scheme")


class RedirectPolicy(urllib.request.HTTPRedirectHandler):
    """Follow at most MAX_REDIRECTS redirects, every hop HTTPS (GitHub's releases/download 302s to a CDN host). The target host is
    not restricted: the signed manifest's sha256 is what the bytes must match. urllib carries the Range header over each hop."""
    max_redirections = MAX_REDIRECTS

    def __init__(self, allow_http=False):
        self.allow_http = allow_http

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_scheme(newurl, self.allow_http)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpFetcher:
    """Takes absolute URLs. Resuming means calling open() again with the original URL: any redirect is followed afresh
    (the CDN URL a redirect points at is short-lived, so it is never remembered)."""

    def __init__(self, allow_http=False, timeout=30):
        self.allow_http, self.timeout = allow_http, timeout
        self.opener = urllib.request.build_opener(RedirectPolicy(allow_http))

    def get(self, url, limit):
        r = self.open(url, 0)
        try:
            out = bytearray()
            while True:
                b = r.read(CHUNK)
                if not b:
                    return bytes(out)
                out += b
                if len(out) > limit:
                    raise OtaError("bad_manifest", "too large")
        finally:
            r.close()

    def open(self, url, offset):
        check_scheme(url, self.allow_http)
        req = urllib.request.Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
        try:
            resp = self.opener.open(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            if e.code == 416:
                return Response(416, offset, lambda n: b"", lambda: None)
            if 300 <= e.code < 400:
                raise OtaError("network", f"too many redirects (HTTP {e.code})")
            raise OtaError("network", f"HTTP {e.code}", http=e.code)
        except (urllib.error.URLError, OSError) as e:
            reason = e.reason if isinstance(e, urllib.error.URLError) else e
            if isinstance(reason, ssl.SSLCertVerificationError) and getattr(reason, "verify_code", None) in CERT_DATE_ERRORS:
                raise OtaError("clock", str(reason)) from e
            raise OtaError("network", str(e))
        start = 0
        if resp.status == 206:
            m = re.match(r"bytes (\d+)-", resp.headers.get("Content-Range", ""))
            start = int(m.group(1)) if m else -1
        elif resp.status != 200:
            raise OtaError("network", f"HTTP {resp.status}")

        def read(n):
            try:
                return resp.read(n)
            except OSError as e:  # includes http.client.IncompleteRead's parents and socket errors
                raise OtaError("network", str(e))
        return Response(resp.status, start, read, resp.close)


class FileSink:
    """Random-access writer over a block device or file. Never truncates or creates a block device."""

    def __init__(self, path, create=False):
        self.path = path
        flags = os.O_RDWR | getattr(os, "O_CLOEXEC", 0) | (os.O_CREAT if create else 0)
        try:
            self.fd = os.open(path, flags, 0o600)
        except OSError as e:
            raise OtaError("slot_unavailable", f"{path}: {e.strerror}")

    def capacity(self):
        return os.lseek(self.fd, 0, os.SEEK_END)

    def write_at(self, off, data):
        mv = memoryview(data)
        while mv:
            n = os.pwrite(self.fd, mv, off)
            mv, off = mv[n:], off + n

    def read_at(self, off, n):
        return os.pread(self.fd, n, off)

    def truncate(self, n):
        if os.path.isfile(self.path):
            os.ftruncate(self.fd, n)

    def sync(self):
        os.fsync(self.fd)

    def close(self):
        os.close(self.fd)


def hash_sink(sink, size):
    h, off = hashlib.sha256(), 0
    while off < size:
        b = sink.read_at(off, min(CHUNK, size - off))
        if not b:
            break
        h.update(b)
        off += len(b)
    return h.hexdigest(), off


def stream_into(resp, sink, offset, size, on_chunk):
    """Write the body at offset and require it to end at size. Report the last offset even when the body ends early."""
    off = offset
    while off < size:
        b = resp.read(min(CHUNK, size - off))
        if not b:
            sink.sync()
            on_chunk(off)
            raise OtaError("network", "connection ended early")
        sink.write_at(off, b)
        off += len(b)
        on_chunk(off)
    if resp.read(1):
        raise OtaError("bad_blob", "response exceeds the signed size")
    sink.sync()
    return off


def extract_tar(tar_path, dest_dir):
    """Extract into dest_dir (created fresh). Regular files and directories only; absolute and '..' paths refused."""
    shutil.rmtree(dest_dir, ignore_errors=True)
    os.makedirs(dest_dir)
    root = os.path.realpath(dest_dir)
    try:
        with tarfile.open(tar_path) as t:
            for m in t.getmembers():
                p = os.path.realpath(os.path.join(root, m.name))
                if m.name.startswith("/") or not (p == root or p.startswith(root + os.sep)) or not (m.isreg() or m.isdir()):
                    raise OtaError("bad_blob", f"unsafe tar member {m.name!r}")
                t.extract(m, root, filter="data") if hasattr(tarfile, "data_filter") else t.extract(m, root)
    except (tarfile.TarError, OSError) as e:
        shutil.rmtree(dest_dir, ignore_errors=True)
        raise OtaError("bad_blob", str(e))
