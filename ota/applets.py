"""Provenance for our own 3DS titles on a card (docs/image.md "Applets"). tools/release check refuses every .cia and installed-title path
(they are how Nintendo titles look) unless the file is in the build manifest written next to the CIA when it was built:
  {"schema": 1, "titles": [{"title_id", "file", "sha256", "commit", "installed": {<rel path under a nand/sdmc root>: sha256}}]}
and the title id is inside our own unique-id range (settings-app/titles.conf, the only place it is defined)."""
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
import shutil

REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
RANGE_FILE = os.path.join(REPO, "settings-app", "titles.conf")
_TID = re.compile(r"^[0-9A-Fa-f]{16}$")
_SIG = {0x10000: 0x240, 0x10001: 0x140, 0x10002: 0x80, 0x10003: 0x240, 0x10004: 0x140, 0x10005: 0x80}


def load_range(path=RANGE_FILE):
    kv = {}
    for ln in open(path):
        ln = ln.split("#", 1)[0].strip()
        if "=" in ln:
            k, v = ln.split("=", 1); kv[k.strip()] = v.strip()
    return kv["high"].upper().zfill(8), int(kv["unique_first"], 16), int(kv["unique_last"], 16)


def in_range(title_id, path=RANGE_FILE):
    """True only for a 16-digit title id whose high word and unique id are inside our range."""
    if not isinstance(title_id, str) or not _TID.match(title_id):
        return False
    high, lo, hi = load_range(path)
    return title_id[:8].upper() == high and lo <= int(title_id[8:14], 16) <= hi


def is_cia(head):
    """Header sniff (size 0x2020, type 0, version 0): finds a CIA whatever it is called."""
    return len(head) >= 8 and struct.unpack_from("<IHH", head, 0) == (0x2020, 0, 0)


def cia_title_id(data):
    """Title id (16 upper-case hex digits) from the ticket of an unencrypted CIA; ValueError when it is not one."""
    if not is_cia(data):
        raise ValueError("not a CIA")
    al = lambda x: (x + 0x3f) & ~0x3f
    try:
        hs, _t, _v, cc, tk, _tmd = struct.unpack_from("<IHHIII", data, 0)
        ot = al(al(hs) + cc)
        tik = data[ot:ot + tk]
        s = _SIG[struct.unpack_from(">I", tik, 0)[0]]
        return tik[s + 0x9C:s + 0xA4].hex().upper()
    except (KeyError, struct.error):
        raise ValueError("unreadable CIA ticket")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def installed_files(cia_path):
    """What tools/install_cias.py writes for this CIA, as {path relative to the nand root: sha256}: the content files under
    title/<hi>/<lo>/content/ and the ticket under dbs/ticket.db/. The first-boot installer writes the same bytes."""
    sys.path.insert(0, os.path.join(REPO, "tools"))
    try:
        import install_cias
    finally:
        sys.path.pop(0)
    d = tempfile.mkdtemp(prefix="applet-manifest-")
    try:
        if not install_cias.install(d, cia_path):
            raise ValueError("system module: refused")
        out = {}
        z = "0" * 32
        for root, _, fs in os.walk(d):
            for f in fs:
                rel = os.path.relpath(os.path.join(root, f), d)
                if rel.startswith(z + os.sep):
                    rel = rel[len(z) + 1:]
                out[rel.replace(os.sep, "/")] = sha256_file(os.path.join(root, f))
        return out
    finally:
        shutil.rmtree(d, True)


def build_manifest(cia_path, commit, name=None, range_path=RANGE_FILE):
    """Manifest for one CIA; ValueError unless its title id is inside our range."""
    data = open(cia_path, "rb").read()
    tid = cia_title_id(data)
    if not in_range(tid, range_path):
        raise ValueError(f"title id {tid} is outside our unique-id range (settings-app/titles.conf)")
    return {"schema": 1, "titles": [{"title_id": tid, "file": name or os.path.basename(cia_path), "sha256": hashlib.sha256(data).hexdigest(),
                                     "commit": commit, "installed": installed_files(cia_path)}]}


def write_manifest(m, path):
    with open(path, "w") as f:
        json.dump(m, f, indent=1, sort_keys=True); f.write("\n")


def load_manifest(m):
    """A manifest dict, or the path of one; None when absent or malformed."""
    if isinstance(m, str):
        try:
            m = json.load(open(m))
        except (OSError, ValueError):
            return None
    return m if isinstance(m, dict) and m.get("schema") == 1 and isinstance(m.get("titles"), list) else None


def titles(m):
    return [t for t in (load_manifest(m) or {}).get("titles", []) if isinstance(t, dict)]


# paths that look like an installed title: title/<hi>/<lo>/ anywhere, or a ticket database entry
_INSTALLED = re.compile(r"(^|/)(title/[0-9a-fA-F]{8}/[0-9a-fA-F]{8}/|dbs/ticket\.db/)")


def looks_installed(name):
    return bool(_INSTALLED.search(name.lower().strip("/")))


def judge(name, head, sha, manifest, range_path=RANGE_FILE):
    """None when this file (a .cia, a CIA by content, or an installed-title file) is ours and verified; else the reason it is refused.
    head: the first bytes; sha: sha256 of the whole file."""
    ts = titles(manifest)
    if not ts:
        return "no applet manifest vouches for it"
    base = name.strip("/").rsplit("/", 1)[-1]
    if is_cia(head) or base.lower().endswith(".cia"):
        t = next((t for t in ts if t.get("sha256") == sha), None)
        if not t:
            return "sha256 is not in the applet manifest"
        if t.get("file") != base:
            return f"renamed: the manifest names it {t.get('file')}"
        if not in_range(str(t.get("title_id", "")).upper(), range_path):
            return f"title id {t.get('title_id')} is outside our unique-id range"
        return None
    low = name.lower().strip("/")
    for t in ts:
        tid = str(t.get("title_id", "")).upper()
        for rel, h in (t.get("installed") or {}).items():
            if h == sha and (low == rel.lower() or low.endswith("/" + rel.lower())):
                if not in_range(tid, range_path):
                    return f"title id {tid} is outside our unique-id range"
                if rel.startswith("title/") and rel.split("/")[1:3] != [tid[:8].lower(), tid[8:].lower()]:
                    return "installed path does not match the manifest title id"
                return None
    return "installed-title file is not in the applet manifest (sha256 or path)"
