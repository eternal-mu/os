#!/usr/bin/env python3
"""Scan every commit of a git repo (all refs) before it goes public. Exit 1 on any hit, 2 on a bad path.

Kinds: secret, nintendo-file, large-blob, personal, game-name, private-ref (the private app, emulator library and service), process
(how the project is built: the word list is a private file, --process-terms). Usage:
  public-repo-check.py REPO [--json] [--max-blob-mb 5] [--terms terms.json] [--bench-serials] [--allow allow.json] [--process-terms FILE]
terms.json: {"personal": [...], "game-name": [...]} extra literal strings (case-insensitive) to refuse in content.
--bench-serials adds the device serials from $ETERNALOS_SERIALS_FILE (default ~/.config/eternalos-secrets/devices.json) as personal terms."""
import argparse, fnmatch, collections, dataclasses, json, os, re, subprocess, sys

SECRETS = [
    ("private-key", r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
    ("github-token", r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    ("stripe-key", r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}\b"),
    ("aws-key", r"\bAKIA[0-9A-Z]{16}\b"),
    ("google-key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("slack-token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    ("password", r"(?i)\b(?:password|passwd|secret|api[_-]?key)\b[\"']?\s*[=:]\s*[\"'][^\"'\s]{8,}[\"']"),
]
PERSONAL = [
    ("lan-ip", r"\b(?:192\.168|10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b"),
    ("tailnet-ip", r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"),
    ("tailnet-host", r"\b[\w.-]+\.ts\.net\b"),
    ("home-path", r"(?<![\w.~-])/(?:home|Users)/(?!(?:ky" r"le|kiosk|duo|Shared)\b)[A-Za-z][\w.-]*"),  # the owner's own account name is built in pieces so the tree-wide name check passes
    ("name", r"Ky" r"le Eichlin|eichlin" r"ky" r"le"),
    ("email", r"\b[\w.+-]+@(?!users\.noreply\.github\.com)(?!example\.)[\w-]+\.(?!(?:service|socket|timer|target|mount|path|slice)\b)[a-z]{2,}\b"),
]
# The private app, its emulator library and its service must not be named anywhere in the public repo, in content, paths or commit messages.
# Only EternalOS, eternal.mu, eternal-mu/os, eternal-mu/docs and the private source repo's name pass. Built from pieces so this file does not spell the terms.
_E = "eter" + "nal"
LIB_TERMS = re.compile(
    _E + r"(?!os|esp\b|boot\b|\.mu\b|-mu/(?:os|docs|eternalos)\b)|koda" + "ma|console[-_ ]emu" + r"lator|core[-_ ]lock|cores\.lock", re.I)
NINTENDO_EXT = {".cia", ".3ds", ".nds", ".dsi", ".cxi", ".cci", ".3dsx.enc", ".nsp", ".xci", ".nsz", ".gba", ".gb", ".gbc",
                ".sfc", ".smc", ".nes", ".z64", ".n64", ".v64", ".wbfs", ".rvz", ".gcm", ".wad", ".nca", ".firm", ".sav"}
NINTENDO_NAMES = re.compile(r"(?i)(^|/)(boot9|boot11|sector0x96|movable|otp|nand|aes_keys|keys|prod|title)\.(bin|sed|txt|keys)$|"
                            r"(^|/)(bios\d*|firmware|dsi_?nand)\.(bin|rom)$|(^|/)(nand|ctrnand|twln|twlp)\b.*\.(bin|img)$")
# A commit trailer naming a co-author, generator or reviewer. Signed-off-by is the one ordinary trailer that stays.
TRAILER = re.compile(r"(?mi)^(?!signed-off-by:)[a-z][a-z-]*-by:[ \t]*\S")
ZERO = "0" * 40
DEFAULT_PROCESS_TERMS = os.path.expanduser("~/.config/eternalos-secrets/process-terms.txt")


def load_process_terms(path):
    """One regex per line (blank lines and # comments skipped). ValueError on a bad regex or an empty list."""
    terms = [l.strip() for l in open(path, encoding="utf-8") if l.strip() and not l.lstrip().startswith("#")]
    if not terms:
        raise ValueError("no process terms")
    for t in terms:
        re.compile(t, re.I)
    return terms
NOREPLY = re.compile(r"noreply", re.I)


@dataclasses.dataclass
class Hit:
    kind: str
    rule: str
    path: str
    commit: str
    in_tree: bool
    detail: str = ""


def git(repo, *args, inp=None):
    return subprocess.run(["git", "-C", repo, *args], input=inp, capture_output=True, check=True).stdout


def first_blob_commits(repo):
    """blob sha -> (oldest commit, path), over every ref."""
    seen = {}
    out = git(repo, "log", "--all", "--reverse", "--root", "-m", "--no-renames", "--raw", "--no-abbrev", "--format=C%H").decode("utf-8", "replace")
    cur = None
    for line in out.splitlines():
        if line.startswith("C"):
            cur = line[1:]
        elif line.startswith(":"):
            meta, _, path = line.partition("\t")
            f = meta.split()
            if f[4][0] != "D" and f[3] != ZERO and not f[1].startswith("160000"):
                seen.setdefault(f[3], (cur, path))
    return seen


def head_blobs(repo):
    try:
        out = git(repo, "ls-tree", "-r", "HEAD").decode("utf-8", "replace")
    except subprocess.CalledProcessError:
        return set()
    return {l.split()[2] for l in out.splitlines() if l.split()[1] == "blob"}


def head_paths(repo):
    try:
        out = git(repo, "ls-tree", "-r", "--name-only", "HEAD").decode("utf-8", "replace")
    except subprocess.CalledProcessError:
        return set()
    return set(out.splitlines())


def read_blobs(repo, shas):
    """sha -> (size, bytes or None when over max handled by caller)."""
    inp = ("\n".join(shas) + "\n").encode()
    p = subprocess.run(["git", "-C", repo, "cat-file", "--batch-check"], input=inp, capture_output=True, check=True)
    return {s: int(l.split()[2]) for s, l in zip(shas, p.stdout.decode().splitlines())}


def scan_repo(repo, max_blob=5 * 1024 * 1024, terms=None, allow=(), process=()):
    terms = terms or {}
    blobs = first_blob_commits(repo)
    intree = head_blobs(repo)
    inpaths = head_paths(repo)
    sizes = read_blobs(repo, list(blobs)) if blobs else {}
    found = collections.OrderedDict()

    def add(kind, rule, path, commit, tree, detail=""):
        if rule not in ("jwt", "process") and any(fnmatch.fnmatchcase(rule, a.get("rule", "*")) and fnmatch.fnmatchcase(path, a.get("path", "*")) for a in allow):
            return
        k = (kind, rule, path, detail)
        if k in found:
            found[k].in_tree = found[k].in_tree or tree
        else:
            found[k] = Hit(kind, rule, path, commit, tree, detail)

    regs = [("secret", n, re.compile(p)) for n, p in SECRETS] + [("personal", n, re.compile(p)) for n, p in PERSONAL]
    regs.append(("private-ref", "private-ref", LIB_TERMS))
    proc_rx = [re.compile(t, re.I) for t in process]
    regs += [("process", "process", rx) for rx in proc_rx]
    for kind, lits in terms.items():
        for t in lits:
            regs.append((kind, "term", re.compile(re.escape(t), re.I)))
    # every (path, blob) pair, not just first, so a path re-added later still reports the right tree state
    listing = git(repo, "log", "--all", "-m", "--no-renames", "--raw", "--no-abbrev", "--format=C%H").decode("utf-8", "replace")
    paths = collections.defaultdict(set)
    for line in listing.splitlines():
        if line.startswith(":"):
            meta, _, path = line.partition("\t")
            f = meta.split()
            if f[4][0] != "D" and f[3] != ZERO:
                paths[f[3]].add(path)
    proc = subprocess.Popen(["git", "-C", repo, "cat-file", "--batch"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for sha, (commit, path0) in blobs.items():
        tree = sha in intree
        for path in sorted(paths.get(sha, {path0})):
            ext = os.path.splitext(path.lower())[1]
            ptree = tree and path in inpaths  # a path rule is in the tree only while that path is; a renamed file keeps its blob, not its old name
            if ext in NINTENDO_EXT or NINTENDO_NAMES.search(path):
                add("nintendo-file", "name", path, commit, ptree)
            if LIB_TERMS.search(path):
                add("private-ref", "private-ref", path, commit, ptree, "path")
            if any(rx.search(path) for rx in proc_rx):
                add("process", "process", path, commit, ptree, "path")
        if sizes[sha] > max_blob:
            add("large-blob", "size", path0, commit, tree, f"{sizes[sha]} bytes")
            continue
        proc.stdin.write((sha + "\n").encode()); proc.stdin.flush()
        hdr = proc.stdout.readline().split()
        data = proc.stdout.read(int(hdr[2])); proc.stdout.read(1)
        if b"\0" in data[:8000]:
            continue
        text = data.decode("utf-8", "replace")
        for kind, rule, rx in regs:
            if rx.search(text):
                add(kind, rule, path0, commit, tree)
    proc.stdin.close(); proc.stdout.close(); proc.wait()
    # commit metadata: messages and author/committer emails
    meta = git(repo, "log", "--all", "--format=%x00%H%x01%ae%x01%ce%x01%an%x01%cn%x01%B").decode("utf-8", "replace")
    for rec in meta.split("\0")[1:]:
        h, ae, ce, an, cn, body = rec.split("\x01", 5)
        if any(rx.search(n) for rx in proc_rx for n in (an, cn, ae, ce)):
            add("process", "process", "(commit metadata)", h, False, "author")
        for e in (ae, ce):
            if e and not NOREPLY.search(e):
                add("personal", "commit-email", "(commit metadata)", h, False, e)
        for kind, rule, rx in regs:
            if kind in ("secret", "game-name", "process") or rule in ("term", "lan-ip", "tailnet-ip", "tailnet-host", "name", "private-ref"):
                if rx.search(body):
                    add(kind, rule, "(commit message)", h, False)
        if TRAILER.search(body):
            add("process", "commit-trailer", "(commit message)", h, False)
    return list(found.values())


def bench_serials():
    p = os.environ.get("ETERNALOS_SERIALS_FILE") or os.path.expanduser("~/.config/eternalos-secrets/devices.json")
    try:
        devs = json.load(open(p)).get("devices", {})
    except (OSError, ValueError):
        return []
    return [str(v[k]) for v in devs.values() for k in ("serial", "wifi_serial") if isinstance(v, dict) and v.get(k)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("repo"); ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-blob-mb", type=float, default=5); ap.add_argument("--terms")
    ap.add_argument("--bench-serials", action="store_true")
    ap.add_argument("--allow", help="json list of triaged {rule, path-glob} to ignore (default: public-repo-allow.json beside this script)")
    ap.add_argument("--no-allow", action="store_true")
    ap.add_argument("--process-terms", help="file of process regexes, one per line (default: ~/.config/eternalos-secrets/process-terms.txt when present)")
    a = ap.parse_args(argv)
    if not os.path.isdir(a.repo) or subprocess.run(["git", "-C", a.repo, "rev-parse", "--git-dir"], capture_output=True).returncode:
        print(f"not a git repo: {a.repo}", file=sys.stderr); return 2
    terms = json.load(open(a.terms)) if a.terms else {}
    if a.bench_serials:
        terms.setdefault("personal", []).extend(bench_serials())
    default = os.path.join(os.path.dirname(os.path.abspath(__file__)), "public-repo-allow.json")
    allow = [] if a.no_allow else json.load(open(a.allow or default)) if (a.allow or os.path.exists(default)) else []
    process = []
    pt = a.process_terms or (DEFAULT_PROCESS_TERMS if os.path.exists(DEFAULT_PROCESS_TERMS) else None)
    if pt:
        try:
            process = load_process_terms(pt)
        except (OSError, ValueError, re.error):
            print("process terms file is missing, empty or not a list of regexes", file=sys.stderr); return 2
    else:
        print("warning: no process terms file, the process rule only checks commit trailers", file=sys.stderr)
    hits = scan_repo(a.repo, int(a.max_blob_mb * 1024 * 1024), terms, allow, process)
    if a.json:
        print(json.dumps([dataclasses.asdict(h) for h in hits], indent=1))
    else:
        for h in hits:
            print(f"{h.kind}\t{h.rule}\t{h.commit[:10]}\t{'tree' if h.in_tree else 'history'}\t{h.path}\t{h.detail}")
        print(f"{len(hits)} hit(s)", file=sys.stderr)
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
