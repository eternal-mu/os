"""Private replacement and scan helpers for public-repo-build.sh."""

import collections
import json
import os
from pathlib import Path
import subprocess
import sys


def read_rules(path):
    rules = [tuple(line.split(b"==>")) for line in path.read_bytes().splitlines()]
    if not rules or any(
        len(rule) != 2
        or not all(rule)
        or rule[0] in rule[1]
        or rule[0].startswith((b"regex:", b"glob:", b"literal:"))
        or any(value != value.strip() or b"\0" in value for value in rule)
        for rule in rules
    ):
        raise ValueError("Expected literal OLD==>NEW rules")
    return rules


def read_drops(path):
    """Relative literal paths (a file or a whole directory) to remove from every commit."""
    drops = [line.decode("utf-8") for line in path.read_bytes().splitlines() if line.strip()]
    if not drops or any(
        drop != drop.strip()
        or drop.startswith(("/", "#"))
        or drop.endswith("/")
        or ":" in drop or "==>" in drop
        or any(part in ("", ".", "..") for part in drop.split("/"))
        or any(char in drop for char in "*?[\\\0")
        for drop in drops
    ):
        raise ValueError("Expected relative literal paths")
    return drops


def replace(data, rules):
    for old, new in rules:
        data = data.replace(old, new)
    return data


def git(*args, data=None):
    return subprocess.run(
        ["git", *args], input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def rewrite_index(rules, drops):
    cache = Path(os.environ["ETERNALOS_BUILD_BLOB_CACHE"])
    changes = []
    for entry in git("ls-files", "--stage", "-z").split(b"\0")[:-1]:
        mode_oid, name = entry.split(b"\t", 1)
        mode, oid, stage = mode_oid.split()
        text = name.decode("utf-8", "surrogateescape")
        if any(text == drop or text.startswith(drop + "/") for drop in drops):
            changes.append(b"0 " + b"0" * 40 + b" 0\t" + name + b"\0")
            continue
        if mode == b"160000":
            continue
        cached = cache / oid.decode("ascii")
        if cached.exists():
            new_oid = cached.read_bytes()
        else:
            original = git("cat-file", "blob", oid)
            scrubbed = replace(original, rules)
            new_oid = oid if original == scrubbed else git(
                "hash-object", "-w", "--stdin", data=scrubbed
            ).strip()
            cached.write_bytes(new_oid)
        new_name = replace(name, rules)             # file and directory names carry the old names too
        if new_name != name:
            changes.append(b"0 " + b"0" * 40 + b" 0\t" + name + b"\0")
        if new_oid != oid or new_name != name:
            changes.append(b" ".join((mode, new_oid, stage)) + b"\t" + new_name + b"\0")
    if changes:
        git("update-index", "-z", "--index-info", data=b"".join(changes))


def report(path):
    # Paths and metadata can themselves contain private data. Emit rule names only.
    hits = json.loads(path.read_text())
    tree = sum(hit["in_tree"] for hit in hits)
    print(f"Check hits {len(hits)} ({tree} in HEAD, {len(hits) - tree} history-only)")
    counts = collections.Counter(
        (hit["rule"], "tree" if hit["in_tree"] else "history") for hit in hits
    )
    for (rule, scope), count in sorted(counts.items()):
        print(f"{rule} {scope} {count}")


if __name__ == "__main__":
    command, filename, *extra = sys.argv[1:]
    path = Path(filename)
    if command == "report":
        report(path)
    elif command == "drops":
        read_drops(path)
    else:
        rules = read_rules(path)
        if command == "terms":
            print(json.dumps({"personal": [old.decode("utf-8") for old, _ in rules]}))
        elif command == "rewrite-index":
            rewrite_index(rules, read_drops(Path(extra[0])))
        elif command == "rewrite-message":
            sys.stdout.buffer.write(replace(sys.stdin.buffer.read(), rules))
