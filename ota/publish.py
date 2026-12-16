"""Release channels: layout, pre-publish checks and the upload plan. Used by tools/release and tests/unit/test_release.py.

Static layout (the publish root is what a web server / R2 bucket serves; the device's base_url ends in /channels/):
  channels/<channel>/latest.json         unsigned index: version, build, notes, pointers (a convenience for the installer/web page;
                                         devices never trust it, they verify manifest.json.sig)
  channels/<channel>/manifest.json(.sig) the signed manifest the engine fetches (ota/manifest.py)
  channels/<channel>/blobs/<sha256>.img|.boot   content-addressed artifacts, immutable
"""
import fnmatch
import json
import os
import re
import shutil
import subprocess
import tarfile

from . import ed25519, manifest as mf, release
from .errors import OtaError

KEY_DIR = os.path.expanduser("~/.config/eternalos-release")
SEED_FILE = os.path.join(KEY_DIR, "release.seed")
NOTES_MAX = 4000  # manifest.parse truncates at this; refuse instead of silently cutting the changelog

# Never in any artifact: Nintendo firmware/keys/user files, and key material. Matched on lowercase path components/basenames.
FORBIDDEN_NAMES = ["aes_keys.txt", "boot9.bin", "boot11.bin", "secret_sector.bin", "otp.bin", "movable.sed", "sysdata", "nand",
                   "sdmc", "*.cia", "*.3ds", "*.cci", "*.cxi", "*.firm", "release.seed", "id_ed25519", "id_rsa"]
PEM_RE = re.compile(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----")


def forbidden(path):
    """The forbidden pattern a file path matches (any component), or None."""
    for part in path.lower().strip("/").split("/"):
        for pat in FORBIDDEN_NAMES:
            if fnmatch.fnmatchcase(part, pat):
                return pat
    return None


def list_names(path):
    """File names inside an artifact, or None when the format is not one we can list (then the caller must refuse)."""
    with open(path, "rb") as f:
        head = f.read(1024)
    if head[:4] == b"hsqs":
        if not shutil.which("unsquashfs"):
            return None
        p = subprocess.run(["unsquashfs", "-l", "-no-progress", path], capture_output=True, text=True)
        if p.returncode:
            return None
        return [ln[len("squashfs-root"):] for ln in p.stdout.splitlines() if ln.startswith("squashfs-root/")]
    if tarfile.is_tarfile(path):
        with tarfile.open(path) as t:
            return t.getnames()
    return None


# distinctive file names only: a raw kernel Image would contain "nand" or "sdmc" as driver strings
_LITERAL = ["aes_keys.txt", "boot9.bin", "boot11.bin", "secret_sector.bin", "movable.sed", "release.seed"]


def is_fat(path):
    with open(path, "rb") as f:
        h = f.read(512)
    return h[510:512] == b"\x55\xaa" and (h[54:57] == b"FAT" or h[82:85] == b"FAT")


def scan_bytes(path, secrets=(), names=()):
    """Raw-content check: a PEM private key header, any given secret (bytes) or any literal file name (ASCII or UTF-16, any
    case; for FAT images that cannot be listed) anywhere in the file. Streams, bounded memory."""
    pats = [n.encode() for n in names] + [n.encode("utf-16-le") for n in names]
    keep = max([len(s) for s in list(secrets) + pats] + [40])
    tail = b""
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 22)
            if not b:
                return None
            buf = tail + b
            if PEM_RE.search(buf):
                return "PEM private key"
            for s in secrets:
                if s and s in buf:
                    return "release key material"
            if pats:
                low = buf.lower()
                for p in pats:
                    if p in low:
                        return "forbidden file name " + p.replace(b"\x00", b"").decode()
            tail = buf[-keep:]


def check_artifact(path, secrets=(), require_listing=True):
    """Problems (list of strings) that must fail a release build: forbidden file names, key material, unlistable format."""
    probs = []
    names = list_names(path)
    fat = names is None and is_fat(path)
    if names is None and not fat and require_listing:
        probs.append(f"{os.path.basename(path)}: cannot list contents (not squashfs/tar/FAT, or unsquashfs missing)")
    for n in names or []:
        pat = forbidden(n)
        if pat:
            probs.append(f"{os.path.basename(path)}: forbidden file {n} (matches {pat})")
            if len(probs) > 20:
                break
    hit = scan_bytes(path, secrets, _LITERAL if fat else ())
    if hit:
        probs.append(f"{os.path.basename(path)}: contains {hit}")
    return probs


# ---- keys -----------------------------------------------------------------------------------------------------------------
def load_seed(path=SEED_FILE):
    st = os.stat(path)
    if st.st_mode & 0o077:
        raise OtaError("bad_key_perms", f"{path} must be mode 600")
    try:
        seed = bytes.fromhex(open(path).read().strip())
    except (ValueError, UnicodeDecodeError):
        raise OtaError("bad_key", "seed file must hold 64 hex digits")
    if len(seed) != 32:
        raise OtaError("bad_key", "seed must be 32 bytes")
    return seed


def ensure_key(path=SEED_FILE, repo=None):
    """Create the release seed (mode 600, dir 700) only if none exists. Returns (public_hex, created). Never returns the seed."""
    real = os.path.realpath(path)
    if repo and (real == repo or real.startswith(repo + os.sep)):
        raise OtaError("key_in_repo", "the release key must live outside the repo")
    if os.path.exists(path):
        return ed25519.public_key(load_seed(path)).hex(), False
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    seed = os.urandom(32)
    with os.fdopen(fd, "w") as f:
        f.write(seed.hex() + "\n")
    return ed25519.public_key(seed).hex(), True


# ---- channel build ---------------------------------------------------------------------------------------------------------
def channel_dir(root, channel):
    return os.path.join(root, "channels", channel)


def current_build(root, channel):
    p = os.path.join(channel_dir(root, channel), "latest.json")
    try:
        return json.load(open(p))["build"]
    except (OSError, ValueError, KeyError):
        return None


def build_channel(root, channel, version, build, system, boots, seed, notes="", min_build=0, released="", force=False, extra_secrets=()):
    """Checks every artifact, then writes <root>/channels/<channel>/. Returns the manifest. Refuses a build <= what the channel
    already serves (devices would ignore it anyway: build is the replay guard) unless force."""
    if channel not in mf.CHANNELS:
        raise OtaError("bad_channel", channel)
    if len(notes.encode()) > NOTES_MAX:
        raise OtaError("notes_too_long", f"{len(notes.encode())} > {NOTES_MAX} bytes")
    cur = current_build(root, channel)
    if cur is not None and build <= cur and not force:
        raise OtaError("build_not_newer", f"{channel} already serves build {cur}")
    secrets = [seed, seed.hex().encode(), *extra_secrets]
    probs = check_artifact(system, secrets)
    for dev, (path, kind, rev) in boots.items():
        probs += check_artifact(path, secrets)
    if probs:
        raise OtaError("forbidden_content", "; ".join(probs[:8]))
    m = release.build_release(os.path.join(root, "channels"), channel, version, build, system, boots, seed, min_build, notes, released)
    d = channel_dir(root, channel)
    latest = {"channel": channel, "version": m["version"], "build": m["build"], "released": m["released"], "notes": m["notes"],
              "min_build": m["min_build"], "manifest": "manifest.json", "signature": "manifest.json.sig",
              "system_bytes": m["system"]["size"], "devices": sorted(m["boot"])}
    tmp = os.path.join(d, "latest.json.tmp")
    with open(tmp, "w") as f:
        json.dump(latest, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, os.path.join(d, "latest.json"))
    return m


def verify_channel(root, channel, pubkeys, device=None):
    """What a device does, offline: signature, structure, every blob present with the stated size and sha256. Raises OtaError."""
    d = channel_dir(root, channel)
    raw = open(os.path.join(d, "manifest.json"), "rb").read()
    sig = open(os.path.join(d, "manifest.json.sig")).read()
    mf.verify_signature(raw, sig, pubkeys)
    m = json.loads(raw)
    pieces = [m["system"]] + [m["boot"][k] for k in (m["boot"] if device is None else [device])]
    for p in pieces:
        f = os.path.join(d, p["url"])
        if not os.path.isfile(f) or os.path.getsize(f) != p["size"] or release.sha256_file(f) != p["sha256"]:
            raise OtaError("blob_mismatch", p["url"])
    return m


# ---- upload (S3 API: Cloudflare R2, rclone) ----------------------------------------------------------------------------------
def upload_plan(root, channel):
    """Ordered (local path, remote key, cache-control) list. Immutable blobs first, then the signature, the manifest, and
    latest.json last: a client never sees a manifest whose blobs are not yet there."""
    d = channel_dir(root, channel)
    rel = f"channels/{channel}"
    blobs = sorted(os.listdir(os.path.join(d, "blobs")))
    plan = [(os.path.join(d, "blobs", b), f"{rel}/blobs/{b}", "public, max-age=31536000, immutable") for b in blobs]
    for n in ("manifest.json.sig", "manifest.json", "latest.json"):
        plan.append((os.path.join(d, n), f"{rel}/{n}", "public, max-age=60"))
    return plan


def publish(root, channel, pubkeys, remote, execute=False, runner=None):
    """Verify against the repo trust store (refuses a test-key or foreign-key build), then upload. Without execute it only
    returns the plan and runs nothing. remote is an rclone remote:bucket path, e.g. 'r2:eternalos-ota'."""
    verify_channel(root, channel, pubkeys)
    plan = upload_plan(root, channel)
    if not execute:
        return plan
    run = runner or (lambda argv: subprocess.run(argv, check=True))
    for local, key, cache in plan:
        run(["rclone", "copyto", "--header-upload", f"Cache-Control: {cache}", "--s3-no-check-bucket", local, f"{remote}/{key}"])
    return plan
