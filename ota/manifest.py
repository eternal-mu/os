"""Signed update manifest: verify the signature over the exact bytes first, only then parse and validate."""
import base64
import binascii
import json
import calendar
import re
import time
import urllib.parse

from . import ed25519
from .errors import OtaError

FORMAT = 1
MAX_MANIFEST = 256 * 1024
_HEX = re.compile(r"^[0-9a-f]{64}$")
CHANNELS = ("stable", "beta")
KINDS = ("raw", "tar")


def load_pubkeys(text):
    """Key file: one 64-hex-digit ed25519 public key per line; '#' comments and blank lines ignored."""
    keys = []
    for line in text.splitlines():
        line = line.split("#")[0].strip()
        if line:
            try:
                k = bytes.fromhex(line)
            except ValueError:
                raise OtaError("bad_keyfile", "not hex")
            if len(k) != 32:
                raise OtaError("bad_keyfile", "wrong key length")
            keys.append(k)
    if not keys:
        raise OtaError("bad_keyfile", "no keys")
    return keys


def verify_signature(raw, sig_b64, pubkeys):
    if not raw:
        raise OtaError("empty_manifest")
    if len(raw) > MAX_MANIFEST:
        raise OtaError("bad_manifest", "too large")
    try:
        sig = base64.b64decode(sig_b64.strip(), validate=True)
    except (binascii.Error, ValueError):
        raise OtaError("unsigned", "signature is not base64")
    if len(sig) != 64:
        raise OtaError("unsigned", "signature length")
    if not any(ed25519.verify(k, raw, sig) for k in pubkeys):
        raise OtaError("bad_signature")


MAX_URL = 2048


def _url_ok(url):
    """A relative path (resolved against the manifest's URL; no '..', no scheme) or an absolute http(s) URL with a host, no
    credentials and no fragment. Which hosts and schemes are actually fetched is the engine's and the fetcher's policy."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL:
        return False
    sp = urllib.parse.urlsplit(url)
    if sp.scheme:
        return (sp.scheme.lower() in ("http", "https") and bool(sp.hostname) and "@" not in sp.netloc and not sp.fragment
                and ".." not in sp.path.split("/"))
    return not url.startswith(("/", "\\")) and ".." not in url.split("/") and ":" not in url.split("/")[0] and "#" not in url


def _piece(p, what, need_rev=False):
    if not isinstance(p, dict):
        raise OtaError("bad_manifest", what)
    url, size, sha, kind = p.get("url"), p.get("size"), p.get("sha256"), p.get("kind", "raw")
    if not _url_ok(url):
        raise OtaError("bad_manifest", f"{what}.url must be a relative path or an absolute http(s) URL")
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        raise OtaError("bad_manifest", f"{what}.size")
    if not isinstance(sha, str) or not _HEX.match(sha):
        raise OtaError("bad_manifest", f"{what}.sha256")
    if kind not in KINDS:
        raise OtaError("bad_manifest", f"{what}.kind")
    if need_rev and (not isinstance(p.get("rev"), int) or isinstance(p.get("rev"), bool)):
        raise OtaError("bad_manifest", f"{what}.rev")
    return {"url": url, "size": size, "sha256": sha, "kind": kind, "rev": p.get("rev")}


MAX_COMPONENT = 16 * 1024 * 1024
_COMPONENT_NAME = re.compile(r"^[a-z0-9_-]{1,32}$")


def _components(c):
    """Optional signed `components`: {name: {version, url, size, sha256}}, files that are not part of the system image (the Homebrew Launcher,
    docs/homebrew.md). Hosts and hashes are enforced when one is fetched. A malformed entry is dropped: it can never fail an OS update, and an
    older device that does not know the key ignores it."""
    out = {}
    for name, p in (c.items() if isinstance(c, dict) else ()):
        try:
            if not isinstance(name, str) or not _COMPONENT_NAME.match(name) or not isinstance(p, dict):
                continue
            v = p.get("version")
            if not isinstance(v, str) or not v or len(v) > 40:
                continue
            piece = _piece(p, f"components.{name}")
            if piece["size"] > MAX_COMPONENT:
                continue
            out[name] = {"version": v, "url": piece["url"], "size": piece["size"], "sha256": piece["sha256"].lower()}
        except OtaError:
            continue
    return out


_TIME = re.compile(r"^(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)Z$")
_VERSION = re.compile(r"^v?(\d{1,6}(?:\.\d{1,6}){0,5})$")


def _parse_time(s):
    """'2027-01-15T10:00:00Z' -> epoch seconds (UTC), None if it is not exactly that shape."""
    m = _TIME.match(s) if isinstance(s, str) else None
    if not m:
        return None
    try:
        return calendar.timegm(tuple(int(x) for x in m.groups()))
    except (ValueError, OverflowError):
        return None


def version_key(v):
    """'v2.4.5' -> (2, 4, 5); None for anything that is not a plain dotted number, so it never orders against a floor."""
    m = _VERSION.match(v) if isinstance(v, str) else None
    return tuple(int(x) for x in m.group(1).split(".")) if m else None


def parse(raw, sig_b64, pubkeys, channel, device, now=None):
    """Verify, then validate against the channel asked for and this device. Returns a normalised dict.
    now (epoch seconds): when given, a manifest whose signed `expires` is not in the future is refused as `expired` (SR-13).
    `expires` is optional in the format (manifests signed before it existed have none); the engine decides what that means."""
    verify_signature(raw, sig_b64, pubkeys)
    try:
        m = json.loads(raw)
    except ValueError:
        raise OtaError("bad_manifest", "not JSON")
    if not isinstance(m, dict):
        raise OtaError("bad_manifest", "not an object")
    if m.get("format") != FORMAT:
        raise OtaError("unsupported_format")
    if m.get("channel") != channel:
        raise OtaError("wrong_channel", f"manifest is for {m.get('channel')!r}")
    build, minb = m.get("build"), m.get("min_build", 0)
    for name, v in (("build", build), ("min_build", minb)):
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            raise OtaError("bad_manifest", name)
    if not isinstance(m.get("version"), str) or not m["version"] or len(m["version"]) > 40:
        raise OtaError("bad_manifest", "version")
    expires = None
    if "expires" in m:
        expires = _parse_time(m["expires"])
        if expires is None:
            raise OtaError("bad_manifest", "expires")
        if now is not None and expires <= now:
            raise OtaError("expired", m["expires"])
    boots = m.get("boot")
    if not isinstance(boots, dict):
        raise OtaError("bad_manifest", "boot")
    if device not in boots:
        raise OtaError("no_boot_for_device", device)
    return {"channel": channel, "version": m["version"], "build": build, "min_build": minb, "expires": expires,
            "released": str(m.get("released", "")), "notes": str(m.get("notes", ""))[:4000],
            "system": _piece(m.get("system"), "system"),
            "boot": _piece(boots[device], f"boot.{device}", need_rev=True), "components": _components(m.get("components"))}
