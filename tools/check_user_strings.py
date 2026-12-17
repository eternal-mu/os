#!/usr/bin/env python3
"""Guard: the old product names must not appear where a user can see them.

The product is EternalOS. `ds-os`, `eternalos`, `eternalos` and `duo 3ds` (any case) are internal names (docs/naming.md) and may stay
in identifiers, paths, unit names and comments, but not in text a user reads: screen strings, USB descriptors, logs,
bug-report names, installer page, labels, hostname, os-release, release asset names.

Two kinds of source are checked (the lists below ARE the list of user-visible sources):
  WHOLE    every byte of the file is user-visible text (installer page, os-release, motd, hostname, ...).
  LITERALS only string literals are checked (code: comments, identifiers, #include lines and docstrings are skipped), after
           dropping tokens that are plainly machine names: anything holding a "/", `*.service`, UPPER_CASE env vars,
           the `eos:sb` service name and `eternalos.*` kernel arguments.
Exceptions live in tools/user_strings_allow.txt (path-glob <TAB> regex <TAB> why), kept tiny.

usage: check_user_strings.py [--list]   exit 1 on any hit.
"""
import ast
import fnmatch
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLD = re.compile(r"ds-os|eternalos|eternalos|duo 3ds", re.I)
# The product's previous name as a person reads it: "EternalOS", "EternalOS", "ETERNALOS" (the drive label) and "EternalOS" alone ("EternalOS Connect").
# Case-sensitive on purpose: a lowercase `eternalos` is a file, unit, log-prefix or label name (renamed in the follow-up sweep), but the
# hostname and the public addresses are shown to people, so OLD_URL catches those in any case.
OLD_NAME = re.compile(r"EternalOS ?OS|\bETERNALOS\b|\bEternalos\b")
# The pre-rename public addresses. Checked on the raw string (before MACHINE drops anything holding a "/"): a URL is user-visible.
OLD_URL = re.compile("eter" + r"nal\.mu/eternalos\b|eter" + r"nal-mu/eternalos|\beternalos\.local\b", re.I)
HOSTNAME_SET = re.compile(r"echo\s+(\S*eternalos\S*)\s*>\s*\S*etc/hostname", re.I)   # a shell line that sets the host name (shown as <name>.local)

WHOLE = [
    "installer/site/index.html", "installer/site/*.css", "installer/site/images/manifest.json",
    "stage/overlay/usr/lib/os-release", "stage/overlay/etc/hostname", "stage/overlay/etc/motd", "stage/overlay/etc/issue",
    "stage/overlay/etc/NetworkManager/*", "licences/texts/*", "licences/components.toml",
]
LITERALS = [
    "settings-app/*", "firstboot/src/*", "stage/splash/*", "stage/customize.sh", "stage/overlay/usr/local/bin/*",
    "azahar/overlay/*", "melonds/eternalos/*", "sysbridge/*.py", "usbbridge/*.py", "ota/*.py", "tools/release",
    "tools/banner/*", "tools/make_title.py", "installer/site/*.js", "installer/site/lib/*",
    "installer/loader/*.c", "installer/loader/image/*.py", "host/mac/*.sh", "image/*.sh", "image/initramfs/init",
    "devices/*/boot/*.sh", "devices/*/boot/*.cfg", "devices/rgds/card/*.sh", "devices/rgds/card/overlay/*", "modes/*", "profiles/*.json",
    "stage/overlay/etc/eternalos/device.json", "stage/customize.sh", "gamescart/*", "games/*", "forwarder/*", "installer/site/*.html", "installer/site/*.mjs",
]
CODE_EXT = (".c", ".h", ".cpp", ".cc", ".hpp", ".js", ".mjs", ".py", ".sh", ".S", ".json", ".conf", ".service", ".rsf", "")
STR = re.compile(r'"((?:[^"\\\n]|\\.)*)"|\'((?:[^\'\\\n]|\\.)*)\'|`([^`\n]*)`')
MACHINE = re.compile(r"\S*/\S*|\S*\.service\b|\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b|\beos:sb\b|\beternalos\.\w+\S*", re.I)
ALLOW_FILE = os.path.join(ROOT, "tools", "user_strings_allow.txt")


def tracked():
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [f for f in out.split("\n") if f and os.path.isfile(os.path.join(ROOT, f))]


def matches(path, globs):
    return any(fnmatch.fnmatch(path, g) for g in globs)


def allowlist():
    rules = []
    if os.path.exists(ALLOW_FILE):
        for ln in open(ALLOW_FILE, encoding="utf-8"):
            if ln.strip() and not ln.startswith("#"):
                g, rx, why = (ln.rstrip("\n").split("\t") + ["", ""])[:3]
                assert why.strip(), f"allowlist rule without a reason: {ln!r}"
                rules.append((g, re.compile(rx)))
    return rules


def literals(path, text):
    """yield (line, string) for each string literal in `text`, skipping comments, #include lines and docstrings."""
    if path.endswith(".py") or open(os.path.join(ROOT, path), "rb").read(64).startswith(b"#!/usr/bin/env python"):
        try:
            tree = ast.parse(text)
        except SyntaxError:
            tree = None
        if tree is not None:
            doc = set()
            for n in ast.walk(tree):
                if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef, ast.AsyncFunctionDef)) and n.body \
                        and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant):
                    doc.add(id(n.body[0].value))
            for n in ast.walk(tree):
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in doc:
                    yield n.lineno, n.value
            return
    for i, ln in enumerate(text.split("\n"), 1):
        s = ln.lstrip()
        if s.startswith(("//", "#", "/*", "*")):
            continue   # comments and #include/#define lines (a #define string is rare; none is user text here)
        for m in STR.finditer(ln):
            yield i, next(g for g in m.groups() if g is not None)


def scan(files=None):
    rules, hits = allowlist(), []
    for f in files or tracked():
        whole, lit = matches(f, WHOLE), matches(f, LITERALS)
        if not (whole or lit) or (lit and not whole and not f.endswith(CODE_EXT)):
            continue
        try:
            text = open(os.path.join(ROOT, f), encoding="utf-8").read()
        except (UnicodeDecodeError, OSError):
            continue
        items = [(i + 1, ln) for i, ln in enumerate(text.split("\n"))] if whole else literals(f, text)
        if lit:
            hits += [(f, i + 1, ln.strip()[:100]) for i, ln in enumerate(text.split("\n")) if HOSTNAME_SET.search(ln)]
        for line, s in items:
            shown = s if whole else MACHINE.sub(" ", s)
            if (OLD.search(shown) or OLD_NAME.search(shown) or OLD_URL.search(s)) and not any(fnmatch.fnmatch(f, g) and rx.search(s) for g, rx in rules):
                hits.append((f, line, s.strip()[:100]))
    return hits


def main():
    hits = scan()
    for f, line, s in hits:
        print(f"{f}:{line}: {s}")
    print(f"check_user_strings: {len(hits)} user-visible hit(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
