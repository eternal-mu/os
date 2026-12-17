"""Showcase allowlist. Never log recognized text, profile names or rejected paths."""

import hashlib
import json
import re
import shutil
import subprocess
from datetime import datetime

from PIL import Image

TITLE = re.compile(r"[a-f\d]{16}|0004[0-9a-f]{4}[-_/ ][0-9a-f]{8}", re.IGNORECASE)
PERSONAL = re.compile(
    r"(?:\d{1,3}\.){3}\d{1,3}|(?:[a-f\d]{2}:){5}[a-f\d]{2}|"
    r"\b[A-Z]{1,3}\d{8,12}\b|\S+@\S+\.\w+|/(?:storage|home|users|mnt)/",
    re.IGNORECASE,
)
FIELDS = {
    "id",
    "surface",
    "home",
    "theme",
    "screens",
    "file",
    "sha256",
    "captured_at",
    "version",
    "profile",
    "privacy",
    "backend",
}


def filename(s):
    return f"{s['id']}@{s['theme']}.{s['output']}"


def validate(rows, catalog):
    allowed = {filename(s): s for s in catalog}
    seen = set()
    for row in rows:
        name = row["file"]
        spec = allowed.get(name)
        if (
            not spec
            or name in seen
            or set(row) != FIELDS
            or row["profile"] != "showcase"
            or row["backend"] not in ("host", "vm", "rgds")
            or row["privacy"] not in ("passed", "offline", "no-ocr")
            or not re.fullmatch("[a-f0-9]{64}", row["sha256"])
            or not re.fullmatch(r"[a-zA-Z0-9.+_-]{1,48}", row["version"])
            or any(row[k] != spec[k] for k in ("id", "surface", "home", "theme", "screens"))
            or TITLE.search(json.dumps({k: v for k, v in row.items() if k != "sha256"}))
            or not re.fullmatch(r"[a-z0-9-]+@(dark|light)\.(png|mp4|webm)", name)
        ):
            raise ValueError("unsafe showcase record")
        datetime.fromisoformat(row["captured_at"])
        seen.add(name)


def scan_text(text, deny):
    compact = lambda s: re.sub(r"\W+", "", s.casefold())
    if (
        PERSONAL.search(text)
        or TITLE.search(text)
        or any(compact(d) and compact(d) in compact(text) for d in deny)
    ):
        raise ValueError("privacy check refused media")


def ocr(im, psm=6):
    im = im.convert("RGB")
    if im.width < 1000:
        im = im.resize((im.width * 2, im.height * 2))
    return subprocess.check_output(
        ["tesseract", "stdin", "stdout", "--psm", str(psm)],
        input=b"P6\n%d %d\n255\n" % im.size + im.tobytes(),
        stderr=subprocess.DEVNULL,
        timeout=20,
    ).decode()


def inspect(path, deny):
    if not shutil.which("tesseract"):
        return "no-ocr"
    if path.suffix == ".png":
        with Image.open(path) as im:
            scan_text(ocr(im), deny or [])
    else:
        # Inspect the encoded frames as well as the metadata.
        frames = subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", path, "-vf", "fps=2", "-f", "image2pipe", "-vcodec", "ppm", "-"]
        )
        import io

        stream = io.BytesIO(frames)
        while stream.tell() < len(frames):
            header = stream.readline()
            if header != b"P6\n":
                raise ValueError("invalid video frame")
            w, h = map(int, stream.readline().split())
            stream.readline()
            scan_text(ocr(Image.frombytes("RGB", (w, h), stream.read(w * h * 3))), deny or [])
    return "offline" if deny is None else "passed"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def audit(out, rows, catalog, deny):
    validate(rows, catalog)
    files = {r["file"] for r in rows}
    for path in out.iterdir():
        if path.name != "manifest.json" and (
            path.name not in files or not path.is_file() or path.is_symlink()
        ):
            raise ValueError("unexpected file in showcase output")
    for row in rows:
        path = out / row["file"]
        if digest(path) != row["sha256"]:
            raise ValueError("shot changed since capture")
        row["privacy"] = inspect(path, deny)
