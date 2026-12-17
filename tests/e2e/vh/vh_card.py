"""The fake microSD: a raw disk image file, written the way a card writer writes it, and its exFAT volume mounted on the Mac without FUSE.

    card.py write-and-mount --xz CARD.img.xz --img fake-sd.img --size 8000000000 --mount DIR     (what the user's card writer does, then the OS mounts the card)
    card.py mount --img fake-sd.img --mount DIR | unmount --img fake-sd.img | gpt --img fake-sd.img

macOS reads exFAT natively and attaches a raw image with `hdiutil attach -imagekey diskimage-class=CRawDiskImage`, so there is no loop device, no FUSE and no docker here.
The `games` partition is partition 7 of the card layout (docs/image.md).
"""
import argparse
import json
import lzma
import os
import plistlib
import re
import shutil
import struct
import subprocess
import sys

GAMES_PART = 7
BLOCK = 1 << 20
WHOLE = re.compile(r"^/dev/disk\d+$")


def gpt(path):
    """[{n, start, sectors, name}] from the primary GPT of an image (sector 512)."""
    with open(path, "rb") as f:
        f.seek(512)
        h = f.read(92)
        if h[:8] != b"EFI PART":
            raise ValueError("no GPT in " + path)
        table, n, size = struct.unpack("<Q", h[72:80])[0], struct.unpack("<I", h[80:84])[0], struct.unpack("<I", h[84:88])[0]
        f.seek(table * 512)
        out = []
        for i in range(n):
            e = f.read(size)
            if e[:16] == bytes(16):
                continue
            first, last = struct.unpack("<QQ", e[32:48])
            out.append({"n": i + 1, "start": first, "sectors": last - first + 1, "name": e[56:128].decode("utf-16le").rstrip("\0")})
        return out


def write_image(xz_path, img, size):
    """Decompress CARD.img.xz into `img` the way a card writer does (every block, in order), skipping runs of zeros so the file stays sparse, then
    make the file `size` bytes: a card bigger than the image, whose backup GPT is not at its end until the first start moves it."""
    zero = bytes(BLOCK)
    done = 0
    with open(img, "wb") as out, lzma.open(xz_path, "rb") as src:
        while True:
            b = src.read(BLOCK)
            if not b:
                break
            if b == zero[: len(b)]:
                out.seek(len(b), 1)
            else:
                out.write(b)
            done += len(b)
        out.truncate(max(size, done))
    return done


def _plist(*cmd):
    return plistlib.loads(subprocess.run(cmd, check=True, capture_output=True).stdout)


def attach(img):
    """hdiutil attach, no auto-mount. Returns the whole-disk node, e.g. /dev/disk9."""
    out = subprocess.run(["hdiutil", "attach", "-imagekey", "diskimage-class=CRawDiskImage", "-nomount", "-plist", img], check=True, capture_output=True)
    ents = plistlib.loads(out.stdout)["system-entities"]
    return next(e["dev-entry"] for e in ents if WHOLE.match(e["dev-entry"]))


def mount_games(img, mount_dir, label="ETERNALOS"):
    """Attach and mount the games volume at mount_dir. Returns {dev, part, mount, label}."""
    os.makedirs(mount_dir, exist_ok=True)
    if not shutil.which("hdiutil"):
        # Linux without root or an exFAT driver (the Deck): the card's games partition must exist in the GPT, and a plain folder stands in for the mounted volume.
        # That covers everything Connect does (it writes files into a directory handle); it does not cover exFAT itself or the VM.
        if not any(p["n"] == GAMES_PART for p in gpt(img)):
            raise RuntimeError(f"{img}: no partition {GAMES_PART} (the games volume) in its GPT")
        return {"dev": None, "part": f"{img}#{GAMES_PART}", "mount": mount_dir, "label": label, "fs": "plain folder (no exFAT mount on this host)"}
    dev = attach(img)
    part = f"{dev}s{GAMES_PART}"
    subprocess.run(["diskutil", "mount", "-mountPoint", mount_dir, part], check=True, capture_output=True)
    info = _plist("diskutil", "info", "-plist", part)
    if info.get("VolumeName") != label or "xfat" not in info.get("FilesystemType", info.get("FilesystemName", "")).lower() + "xfat":
        raise RuntimeError(f"{part}: expected an exFAT volume named {label}, found {info.get('VolumeName')!r} {info.get('FilesystemName')!r}")
    return {"dev": dev, "part": part, "mount": mount_dir, "label": info.get("VolumeName"), "fs": info.get("FilesystemName")}


def unmount(img_or_dev, mount_dir=None):
    """Unmount the volume and detach the image. `img_or_dev` is the whole-disk node (/dev/diskN) or the image path (found through hdiutil info)."""
    dev = img_or_dev
    if not shutil.which("hdiutil"):
        return True   # nothing was attached: the volume was a plain folder
    if not dev.startswith("/dev/"):
        info = _plist("hdiutil", "info", "-plist")
        real = os.path.realpath(img_or_dev)
        dev = next((e["dev-entry"] for im in info.get("images", []) if os.path.realpath(im.get("image-path", "")) == real for e in im["system-entities"] if WHOLE.match(e["dev-entry"])), None)
        if dev is None:
            return False
    if mount_dir and os.path.ismount(mount_dir):
        subprocess.run(["diskutil", "unmount", mount_dir], capture_output=True)
    for _ in range(5):
        r = subprocess.run(["hdiutil", "detach", dev], capture_output=True)
        if r.returncode == 0:
            return True
        subprocess.run(["hdiutil", "detach", "-force", dev], capture_output=True)
    return False


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["write-and-mount", "mount", "unmount", "gpt"])
    ap.add_argument("--xz")
    ap.add_argument("--img", required=True)
    ap.add_argument("--size", type=int, default=8_000_000_000)
    ap.add_argument("--mount")
    a = ap.parse_args(argv)
    if a.cmd == "write-and-mount":
        n = write_image(a.xz, a.img, a.size)
        m = mount_games(a.img, a.mount)
        m["note"] = f"decompressed {n} bytes into {os.path.basename(a.img)} ({a.size} bytes, sparse), as a card writer does; volume {m['label']} ({m['fs']}) mounted"
        print(json.dumps(m))
    elif a.cmd == "mount":
        print(json.dumps(mount_games(a.img, a.mount)))
    elif a.cmd == "unmount":
        print(json.dumps({"ok": unmount(a.img, a.mount)}))
    else:
        print(json.dumps(gpt(a.img)))


if __name__ == "__main__":
    main(sys.argv[1:])
