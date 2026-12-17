"""Private replacement and scan helpers for public-repo-build.sh."""

import collections
import importlib.util
import json
import os
from pathlib import Path
import re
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


def load_rename():
    """The private rename table (tools/rename-ids.py, or ETERNALOS_RENAME_IDS), imported and never copied."""
    path = os.environ.get("ETERNALOS_RENAME_IDS") or str(Path(__file__).resolve().with_name("rename-ids.py"))
    if not os.path.isfile(path):
        raise FileNotFoundError("rename table is missing")
    spec = importlib.util.spec_from_file_location("eternalos_rename_ids", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Scrubber:
    """The literal OLD==>NEW rules first, then the rename table, over blobs, paths and messages (bytes in, bytes out)."""

    def __init__(self, rules, rename):
        self.rules = rules
        self.rename = rename

    @classmethod
    def from_env(cls):
        return cls(read_rules(Path(os.environ["ETERNALOS_BUILD_RULES"])), load_rename())

    def text(self, data):
        """Literal rules, the rename table, then the literal rules again: the rename can produce a string a literal rule names."""
        data = replace(data, self.rules)
        data = self.rename.rename_text(data.decode("latin-1")).encode("latin-1")
        return replace(data, self.rules)

    def blob(self, data):
        if self.rename.is_binary(data):
            return replace(data, self.rules)   # binaries are never renamed; the summary lists the ones that still hold a name
        return self.text(data)

    def path(self, name):
        name = replace(name, self.rules)
        name = self.rename.rename_name(name.decode("latin-1")).encode("latin-1")
        return replace(name, self.rules)

    def message(self, data):
        return self.text(data)


def git(*args, data=None):
    return subprocess.run(
        ["git", *args], input=data, stdout=subprocess.PIPE, check=True
    ).stdout


def rewrite_index(scrubber, drops):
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
            scrubbed = scrubber.blob(original)
            new_oid = oid if original == scrubbed else git(
                "hash-object", "-w", "--stdin", data=scrubbed
            ).strip()
            cached.write_bytes(new_oid)
        new_name = scrubber.path(name)             # file and directory names carry the old names too
        if new_name != name:
            changes.append(b"0 " + b"0" * 40 + b" 0\t" + name + b"\0")
        if new_oid != oid or new_name != name:
            changes.append(b" ".join((mode, new_oid, stage)) + b"\t" + new_name + b"\0")
    if changes:
        git("update-index", "-z", "--index-info", data=b"".join(changes))


def check_old_names(repo, rename):
    """Count old names left in the text contents, the paths and the commit messages of every commit on every ref.
    -> (contents, paths, messages, binaries); binaries are listed by path and never count as a refusal."""
    old = rename.OLD
    paths, blobs = set(), {}
    for line in git("-C", repo, "log", "--all", "-m", "--root", "--no-renames", "--raw", "--no-abbrev", "--format=C%H").splitlines():
        if line.startswith(b":"):
            meta, _, name = line.partition(b"\t")
            fields = meta.split()
            paths.add(name)
            if fields[4][:1] != b"D" and not fields[1].startswith(b"160000"):
                blobs.setdefault(fields[3].decode(), name)
    bad_paths = sum(1 for name in paths if old.search(name.decode("latin-1")))
    contents, binaries = 0, []
    proc = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for sha, name in blobs.items():
        proc.stdin.write(sha.encode() + b"\n")
        proc.stdin.flush()
        size = int(proc.stdout.readline().split()[2])
        data = proc.stdout.read(size)
        proc.stdout.read(1)
        if not old.search(data.decode("latin-1")):
            continue
        if rename.is_binary(data):
            binaries.append(name.decode("utf-8", "replace"))
        else:
            contents += 1
    proc.stdin.close()
    proc.stdout.close()
    proc.wait()
    messages = sum(
        1 for rec in git("-C", repo, "log", "--all", "--format=%x00%B").split(b"\0")[1:] if old.search(rec.decode("latin-1"))
    )
    return contents, bad_paths, messages, sorted(set(binaries))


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
    elif command == "old-names":
        try:
            contents, bad_paths, messages, binaries = check_old_names(filename, load_rename())
        except (OSError, ValueError, subprocess.CalledProcessError):
            sys.exit(2)
        print(f"Old names: {contents} blobs, {bad_paths} paths, {messages} messages, {len(binaries)} binaries")
        for name in binaries:
            print(f"Binary with old name: {name}")
        sys.exit(1 if contents or bad_paths or messages else 0)
    elif command == "rename-table":
        try:
            load_rename()
        except (OSError, SyntaxError, ImportError, AttributeError):
            sys.exit(1)
    else:
        rules = read_rules(path)
        if command == "terms":
            print(json.dumps({"personal": [old.decode("utf-8") for old, _ in rules]}))
        elif command == "rewrite-index":
            rewrite_index(Scrubber(rules, load_rename()), read_drops(Path(extra[0])))
        elif command == "rewrite-message":
            sys.stdout.buffer.write(Scrubber(rules, load_rename()).message(sys.stdin.buffer.read()))
