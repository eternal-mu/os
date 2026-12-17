#!/usr/bin/env python3
"""Sync EternalOS's core pins with a maintainers' list of tested upstream core commits (the one source of truth for which core repo and commit is built).

  tools/sync-core-pins.py [--source DIR] [--ref REF] [--file PATH]  rewrite repo=, commit=, licence= of every pin file with a `pin_id=<id>` line
  tools/sync-core-pins.py --check                                    verify the pins against retroarch/pin-record.json (no checkout needed); exit 1 on drift

Where the list lives is private: PIN_SOURCE_REPO, PIN_SOURCE_REF and PIN_SOURCE_FILE in the environment, or the same keys (repo, ref, file) in
~/.config/eternalos-secrets/pin-source.json. Nothing about it is checked in; only maintainers run the sync, everyone else runs --check.
Pin files: retroarch/cores/*.pin and mupen64plus/*.pin. A pin file without `pin_id=` and without a `no_pin=<why>` line is a problem in --check.
The source checkout is only read (`git show REF:FILE`), never changed. The entries used are written to retroarch/pin-record.json
together with the commit they came from, so a test can tell when a pin was edited by hand."""
import argparse, glob, json, os, re, subprocess, sys

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
PIN_GLOBS = ("retroarch/cores/*.pin", "mupen64plus/*.pin")
RECORD = "retroarch/pin-record.json"
CONFIG = os.path.expanduser("~/.config/eternalos-secrets/pin-source.json")


def source_setting(name, default=None):
    """PIN_SOURCE_<NAME> from the environment, else <name> from the private config, else default."""
    v = os.environ.get("PIN_SOURCE_" + name.upper())
    if v:
        return v
    try:
        return json.load(open(CONFIG)).get(name, default)
    except (OSError, ValueError):
        return default


# the product is free and GPL-3.0: only what that rule allows (no GPLv2-only, nothing non-commercial)
LICENCE_OK = re.compile(r"^(GPL-2\.0-or-later|GPL-3\.0(-only|-or-later)?|LGPL-[23]\.\d(-only|-or-later)?|AGPL-3\.0(-only|-or-later)?|MPL-2\.0|MIT|BSD-[23]-Clause|ISC|Zlib)$")
KEYS = ("repo", "commit", "licence")


def die(msg):
    sys.exit("sync-core-pins: " + msg)


def pin_files(root):
    out = []
    for g in PIN_GLOBS:
        out += sorted(glob.glob(os.path.join(root, g)))
    return out


def pin_id(text):
    m = re.search(r"(?m)^pin_id=(\S+)\s*$", text)
    return m.group(1) if m else None


def get(text, key):
    m = re.search(r"(?m)^%s=(.*)$" % key, text)
    return m.group(1).strip() if m else None


def put(text, key, value):
    line = "%s=%s" % (key, value)
    if re.search(r"(?m)^%s=" % key, text):
        return re.sub(r"(?m)^%s=.*$" % key, lambda _m: line, text, count=1)
    return text.rstrip("\n") + "\n" + line + "\n"


def validate_lock(lock):
    cores = lock.get("cores") if isinstance(lock, dict) else None
    if not cores:
        die("the lock has no cores")
    by = {}
    for c in cores:
        for k in ("id", "repo", "commit", "license"):
            if not isinstance(c.get(k), str) or not c[k]:
                die("lock entry %r has no %s" % (c.get("id"), k))
        if not re.fullmatch(r"[0-9a-f]{40}", c["commit"]):
            die("lock entry %s: commit is not a full sha" % c["id"])
        by[c["id"]] = c
    return by


def sync(root, lock, src_commit):
    """Rewrite the pins from `lock` (the parsed list) and write the record. Nothing is written when any pin names an unknown id or a bad licence."""
    by = validate_lock(lock)
    plan, used = [], {}
    for p in pin_files(root):
        text = open(p).read()
        i = pin_id(text)
        if not i:
            continue
        c = by.get(i)
        if not c:
            die("%s names pin_id=%s, which the list does not have" % (os.path.relpath(p, root), i))
        if not LICENCE_OK.match(c["license"]):
            die("%s: licence %s is not allowed (GPL-3.0 compatible only)" % (i, c["license"]))
        text = put(put(put(text, "repo", c["repo"].removesuffix(".git")), "commit", c["commit"]), "licence", c["license"])
        plan.append((p, text))
        used[i] = {k: c[k] for k in ("repo", "commit", "describe", "license", "systems") if k in c}
    for p, text in plan:
        with open(p, "w") as f:
            f.write(text)
    rec = {"_note": "Written by tools/sync-core-pins.py from the maintainers' pin list at src_commit; do not edit by hand (tests/unit/test_core_pins.py).",
           "src_commit": src_commit, "cores": dict(sorted(used.items()))}
    with open(os.path.join(root, RECORD), "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
    return [os.path.relpath(p, root) for p, _ in plan]


def check(root):
    """[problem, ...]: every pin against the record. Empty when they agree."""
    rp = os.path.join(root, RECORD)
    try:
        rec = json.load(open(rp))
    except (OSError, ValueError):
        return ["%s is missing or unreadable (run tools/sync-core-pins.py)" % RECORD]
    cores = rec.get("cores", {})
    out = []
    if not re.fullmatch(r"[0-9a-f]{40}", str(rec.get("src_commit", ""))):
        out.append("%s has no src_commit" % RECORD)
    seen = set()
    for p in pin_files(root):
        text, name = open(p).read(), os.path.relpath(p, root)
        i = pin_id(text)
        if not i:
            if not re.search(r"(?m)^no_pin=.{10,}$", text):
                out.append("%s: neither pin_id=<id> nor no_pin=<reason>" % name)
            continue
        seen.add(i)
        c = cores.get(i)
        if not c:
            out.append("%s: pin_id=%s is not in %s" % (name, i, RECORD))
            continue
        want = {"repo": c["repo"].removesuffix(".git"), "commit": c["commit"], "licence": c["license"]}
        for k in KEYS:
            if get(text, k) != want[k]:
                out.append("%s: %s=%s, but the pin list (%s) says %s" % (name, k, get(text, k), str(rec.get("src_commit"))[:10], want[k]))
    for i in sorted(set(cores) - seen):
        out.append("%s lists %s but no pin file uses it" % (RECORD, i))
    return out


def read_lock(src, ref, path):
    def git(*a):
        r = subprocess.run(["git", "-C", src, *a], capture_output=True, text=True)
        if r.returncode:
            die("git %s failed: %s" % (" ".join(a), r.stderr.strip()))
        return r.stdout
    return json.loads(git("show", ref + ":" + path)), git("rev-parse", ref + "^{commit}").strip()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--source", default=source_setting("repo"))
    ap.add_argument("--ref", default=source_setting("ref"))
    ap.add_argument("--file", default=source_setting("file"))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    if a.check:
        probs = check(ROOT)
        print("\n".join(probs) or "pins match the record")
        return 1 if probs else 0
    if not (a.source and a.ref and a.file):
        die("the pin list is not configured: set PIN_SOURCE_REPO, PIN_SOURCE_REF and PIN_SOURCE_FILE (or %s)" % CONFIG)
    lock, commit = read_lock(a.source, a.ref, a.file)
    done = sync(ROOT, lock, commit)
    print("synced %d pins from %s (%s)" % (len(done), commit[:10], a.ref))
    return 0


if __name__ == "__main__":
    sys.exit(main())
