#!/usr/bin/env python3
"""fetch_pinned: the one download helper of the CI and card builds. Every third-party fetch goes through here.

  tools/fetch_pinned.py DEST SHA256 URL [--mirror URL]... [--tries 4] [--timeout 60]

Tries each URL (primary first, then the mirrors in order) up to --tries times with backoff (2, 4, 8 ... s), a per-try timeout, and
verifies the sha256 of every download. A sha256 mismatch is final: it is never retried and never papered over by a mirror (the pin
or the upstream changed, a human looks). A cached DEST that already matches is kept without touching the network.
Library: fetch(dest, sha256, urls, ...), retry(fn, ...) for non-HTTP fetches (git)."""
import argparse, hashlib, os, shutil, sys, time, urllib.request


class FetchFailed(Exception): pass
class ShaMismatch(FetchFailed): pass


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def http_fetch(url, part, timeout):
    req = urllib.request.Request(url, headers={"User-Agent": "eternalos-build"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as f: shutil.copyfileobj(r, f)


def retry(fn, tries=4, backoff=2, sleep=time.sleep, errors=(Exception,), log=lambda m: print(m, file=sys.stderr)):
    """Call fn() until it returns; on `errors` wait backoff*2**n and retry, the last error is raised after `tries` calls."""
    for n in range(tries):
        try: return fn()
        except errors as e:
            if n == tries - 1: raise
            log("retry %d/%d after %s: %s" % (n + 1, tries - 1, type(e).__name__, e)); sleep(backoff * 2 ** n)


def fetch(dest, sha256, urls, tries=4, timeout=60, backoff=2, fetcher=http_fetch, sleep=time.sleep, log=lambda m: print(m, file=sys.stderr)):
    if not urls: raise FetchFailed("no url for %s" % dest)
    if os.path.isfile(dest) and sha256_file(dest) == sha256: return dest
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True); part = dest + ".part"; errs = []
    try:
        for url in urls:
            try:
                retry(lambda: fetcher(url, part, timeout), tries, backoff, sleep, (Exception,), log)
            except Exception as e:
                errs.append("%s: %s: %s" % (url, type(e).__name__, e)); log("giving up on %s" % url); continue
            got = sha256_file(part)
            if got != sha256: raise ShaMismatch("%s: sha256 %s, pinned %s (from %s)" % (os.path.basename(dest), got, sha256, url))
            if os.path.isfile(dest): os.remove(dest)
            os.replace(part, dest); return dest
        raise FetchFailed("%s: every source failed: %s" % (os.path.basename(dest), "; ".join(errs)))
    finally:
        if os.path.exists(part): os.remove(part)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("dest"); ap.add_argument("sha256"); ap.add_argument("url")
    ap.add_argument("--mirror", action="append", default=[]); ap.add_argument("--tries", type=int, default=4); ap.add_argument("--timeout", type=int, default=60)
    try: a = ap.parse_args(argv)
    except SystemExit as e: return e.code
    try: fetch(a.dest, a.sha256, [a.url] + a.mirror, a.tries, a.timeout)
    except FetchFailed as e: print("fetch_pinned: FAIL: %s" % e, file=sys.stderr); return 1
    return 0


if __name__ == "__main__": sys.exit(main())
