#!/usr/bin/env python3
"""Bench only: give a standalone card's devpack the RG DS bench layer (devices/rgds/boot/build.sh builds it for the ROCKNIX-hosted one-shot; devices/rgds/card/assemble.sh
does not). merge-devpack.py CARD.sqfs BENCH.sqfs OUT.sqfs
  - from BENCH: everything under etc/ (device profile, usbnet, rescue, bench failsafe/mute/report, tmpfiles, kiosk drop-in, watchdog) except the update config, which stays the card's
  - from BENCH under usr/lib/eternalos-gpu/: only files the card does not have (the sway Mali EGL links, the WSI layer); the card's libmali stays
  - never BENCH's kernel modules or firmware: they belong to the other kernel
Never in a published build: the bench layer holds the ROCKNIX-derived WSI layer and the bench transport."""
import os
import shutil
import subprocess
import sys
import tempfile

KEEP_CARD = {"etc/eternalos/ota.json", "etc/eternalos/ota-release.json"}
ONLY_NEW = ("usr/lib/eternalos-gpu/",)


def unpack(sqfs, dest):
    subprocess.run(["unsquashfs", "-q", "-f", "-no-xattrs", "-d", dest, sqfs], check=True, stdout=subprocess.DEVNULL)


def copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if os.path.lexists(dst):
        os.remove(dst)
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)
    else:
        shutil.copy2(src, dst)


def main(argv):
    if len(argv) != 4:
        sys.exit(__doc__)
    card, bench, out = argv[1:]
    for p in (card, bench):
        if not os.path.isfile(p):
            sys.exit("merge-devpack: no such file: " + p)
    if os.path.realpath(out) in (os.path.realpath(card), os.path.realpath(bench)):
        sys.exit("merge-devpack: the output must be a new file")
    with tempfile.TemporaryDirectory() as t:
        a, b = os.path.join(t, "card"), os.path.join(t, "bench")
        unpack(card, a)
        unpack(bench, b)
        added = 0
        for sub in ("etc", "usr/lib/eternalos-gpu"):
            for d, _dirs, files in os.walk(os.path.join(b, sub)):
                for f in files:
                    src = os.path.join(d, f)
                    rel = os.path.relpath(src, b)
                    dst = os.path.join(a, rel)
                    if rel in KEEP_CARD or (rel.startswith(ONLY_NEW) and os.path.lexists(dst)):
                        continue
                    copy(src, dst)
                    added += 1
        tmp = out + ".part"
        subprocess.run(["mksquashfs", a, tmp, "-quiet", "-no-progress", "-noappend", "-all-root", "-comp", "zstd"], check=True, stdout=subprocess.DEVNULL)
        os.replace(tmp, out)
    print("merged %d bench files into %s" % (added, out))


if __name__ == "__main__":
    main(sys.argv)
