#!/usr/bin/env python3
"""Repeatable captures for EternalOS. See docs/shots.md."""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

import shots_host
import shots_privacy as privacy
import shots_rgds
from PIL import Image, ImageDraw
from shots_vm import VM, Skip

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "shots/out"
SPEC = ROOT / "shots/shots.toml"


def catalog():
    shots = tomllib.loads(SPEC.read_text())["shot"]
    names = set()
    for s in shots:
        if (
            not re.fullmatch("[a-z0-9-]+", s["id"])
            or privacy.TITLE.search(s["id"])
            or s["theme"] not in ("dark", "light")
            or s["screens"] not in ("top", "bottom", "both", "device")
            or s["home"] not in ("3ds", "ds", "dsi", "3ds-apps", "classic")
            or s["output"] not in ("png", "mp4", "webm")
            or not s["steps"]
            or not set(s["tags"]) <= {"docs", "marketing"}
            or privacy.filename(s) in names
        ):
            raise ValueError("invalid or duplicate shot")
        names.add(privacy.filename(s))
    return shots


def compose(pair, screens):
    top, bottom = pair
    if screens == "top":
        return top
    if screens == "bottom":
        return bottom
    if screens == "both":
        im = Image.new("RGB", (top.width + bottom.width, max(top.height, bottom.height)))
        im.paste(top)
        im.paste(bottom, (top.width, 0))
        return im
    w, h = max(top.width, bottom.width) + 96, max(top.height, bottom.height) + 48
    im = Image.new("RGB", (w, h * 2 + 6), "#141320")
    for n, panel in enumerate(pair):
        y = n * (h + 6)
        ImageDraw.Draw(im).rounded_rectangle((0, y, w - 1, y + h - 1), 22, "#39384a", "#646379", 2)
        im.paste(panel, ((w - panel.width) // 2, y + (h - panel.height) // 2))
    return im


def encode(path, shot, frames):
    codec = "libx264" if shot["output"] == "mp4" else "libvpx-vp9"
    with subprocess.Popen(
        [
            "ffmpeg",
            "-loglevel",
            "error",
            "-f",
            "image2pipe",
            "-framerate",
            str(shot["fps"]),
            "-i",
            "-",
            "-pix_fmt",
            "yuv420p",
            "-c:v",
            codec,
            path,
        ],
        stdin=subprocess.PIPE,
    ) as proc:
        for im in frames:
            im.save(proc.stdin, "PPM")
    if proc.returncode:
        raise ValueError("encoding failed")


def selected(args, specs):
    ids = set(args.only.split(",")) if args.only else set()
    if ids - {s["id"] for s in specs}:
        raise ValueError("unknown shot id")
    items = [s for s in specs if (not ids or s["id"] in ids) and (not args.tag or args.tag in s["tags"])]
    # Visit each system once. Close the overlay before launching Settings.
    priority = [
        "first-boot",
        "home-3ds",
        "quick-settings",
        "settings-3ds",
        "home-dsi",
        "settings-dsi",
        "games-dsi",
        "home-ds",
        "settings-ds",
        "games-ds",
        "home-3ds-apps",
    ]
    return sorted(items, key=lambda s: priority.index(s["id"]) if s["id"] in priority else len(priority))


def run(args, tmp, rows, specs, deny):
    version = json.loads((ROOT / "devices/rgds/ota-release.json").read_text())["version"]
    vm = VM(tmp)
    items = selected(args, specs)
    if not items:
        return
    if args.backend == "vm" and args.vm_host:
        import shots_remote

        results = shots_remote.run(args.vm_host, tmp, items)
        for row in results:
            name = row["file"]
            row["privacy"] = privacy.inspect(tmp / name, deny)
            (tmp / name).replace(OUT / name)
            rows[name] = row
        return
    device = None
    try:
        if args.backend == "vm" and any(s["output"] == "png" for s in items):
            vm.boot()
            version = vm.version
        elif args.backend == "rgds":
            try:
                device = shots_rgds.RGDS()
            except Skip as e:
                for s in items:
                    print("skipped", s["id"], e)
                return
            version = device.version
        for s in items:
            name = privacy.filename(s)
            path = tmp / name
            try:
                if s["output"] != "png":
                    if device:
                        device.clip(s, path, encode)
                    elif args.backend == "host":
                        encode(path, s, shots_host.transition(s, tmp))
                    else:
                        raise Skip("use rgds or host for video")
                else:
                    if device:
                        pair = device.capture(s)
                    elif args.backend == "vm":
                        pair = vm.capture(s)
                    elif "state" in s:
                        pair = shots_host.render(s, tmp)
                    else:
                        raise Skip("needs a running home")
                    compose(pair, s["screens"]).save(path)
                status = privacy.inspect(path, deny)
                row = {k: s[k] for k in ("id", "surface", "home", "screens", "theme")}
                row.update(
                    file=name,
                    sha256=privacy.digest(path),
                    captured_at=datetime.now(UTC).isoformat(),
                    version=version,
                    privacy=status,
                    backend=args.backend,
                    profile="showcase",
                )
                privacy.validate([row], specs)
                path.replace(OUT / name)
                rows[name] = row
                print("captured", name, status, flush=True)
            except Skip as e:
                print("skipped", s["id"], e, flush=True)
    finally:
        vm.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["run", "check"])
    parser.add_argument("--backend", choices=["vm", "host", "rgds"], default="vm")
    parser.add_argument("--vm-host", default=os.getenv("ETERNALOS_VM_HOST"), help="SSH alias for an HVF builder")
    parser.add_argument("--only")
    parser.add_argument("--tag", choices=["docs", "marketing"])
    parser.add_argument("--device", action="store_true", help="include the RG DS profile deny list")
    args = parser.parse_args()
    start = time.monotonic()
    specs = catalog()
    OUT.mkdir(exist_ok=True, mode=0o700)
    manifest = OUT / "manifest.json"
    with ExitStack() as cleanup, tempfile.TemporaryDirectory(prefix=".work-", dir=OUT.resolve().parent) as d:
        tmp = Path(d)
        # Lock the actual output directory, even when checkouts share a symlink.
        out_fd = os.open(OUT, os.O_RDONLY)
        cleanup.callback(os.close, out_fd)
        fcntl.flock(out_fd, fcntl.LOCK_EX)
        if args.device or args.backend == "rgds":
            device_lock = os.environ.get("SHOTS_DEVICE_LOCK")   # a lock file shared with whatever else uses the device; none by default
            lock = cleanup.enter_context(open(device_lock, "a")) if device_lock else None
            if lock:
                subprocess.run(["flock", "-w", "1800", str(lock.fileno())], pass_fds=(lock.fileno(),), check=True)
            deny = shots_rgds.denylist()
            if lock and args.backend != "rgds":
                lock.close()
        else:
            deny = None
        data = json.loads(manifest.read_text()) if manifest.exists() else []
        privacy.validate(data, specs)
        rows = {r["file"]: r for r in data}
        if args.command == "check":
            privacy.audit(OUT, data, specs, deny)
        try:
            if args.command == "run":
                run(args, tmp, rows, specs, deny)
        finally:
            pending = tmp / "manifest.json"
            pending.write_text(json.dumps(sorted(rows.values(), key=lambda r: r["file"]), indent=2) + "\n")
            pending.replace(manifest)
    print(f"{len(rows)} manifest entries in {time.monotonic() - start:.1f}s")


if __name__ == "__main__":
    try:
        main()
    except (Skip, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(str(exc) if isinstance(exc, Skip) else f"capture/check failed ({type(exc).__name__})")
