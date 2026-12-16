#!/usr/bin/env python3
"""Guest-side checks for tests/update-saves-vm.sh (quoting through the serial shell is what broke inline python).
  saves-check.py manifest BACKUP_DIR [NAME...]  prints "ok N" if manifest.json lists N files (each size and sha256 matching the stored file) and every NAME given is among them
  saves-check.py find TEXT DIR         prints the paths of files under DIR whose content is exactly TEXT
"""
import hashlib, json, os, sys


def manifest(d, names):
    m = json.load(open(os.path.join(d, "manifest.json")))
    for f in m["files"]:
        p = os.path.join(d, "data", f["file"])
        b = open(p, "rb").read()
        assert f["size"] == len(b) and f["sha256"] == hashlib.sha256(b).hexdigest(), f
    for n in names:
        assert any(f["file"].endswith("/" + n) for f in m["files"]), n
    print("ok", len(m["files"]))


def find(text, d):
    for r, _, fs in os.walk(d):
        for n in fs:
            if open(os.path.join(r, n), "rb").read() == text.encode():
                print(os.path.join(r, n))


{"manifest": lambda: manifest(sys.argv[2], sys.argv[3:]), "find": lambda: find(sys.argv[2], sys.argv[3])}[sys.argv[1]]()
