#!/usr/bin/env python3
"""source-release: build the per-version GPL source bundle (GPL section 3: the corresponding source next to the binary).

  tools/source-release.py build --version X --out DIR [--cache DIR] [--offline] [--dry-run] [--strict] [--repo PATH]

Reads licences/components.toml (every component whose licence names GPL, LGPL included, must have a source), licences/source-pins.toml,
devices/rgds/card/pins.txt (+ rocknix-files.txt), the package lists and the *PIN files. Writes DIR/eternalos-source-X/ with upstream/
(pinned tarballs, sha256 verified; git pins as tar.gz), ours/ (our patches, configs, build scripts), debian/ (package lists + a fetch
script), SOURCES.md, sha256sums and manifest.json. --cache keeps downloads between runs; --offline never touches the network;
--dry-run lists and fetches nothing; --strict also fails on sources that carry no sha256/commit (the Debian packages). Never uploads.
Nothing here publishes: where the bundle goes on release is a separate decision (docs/source-release.md)."""
import argparse, fnmatch, hashlib, json, os, re, shutil, subprocess, sys, tempfile, tomllib, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO)
from ota import publish   # the release guards: forbidden file names, private key material

HEX64, HEX40 = re.compile(r"^[0-9a-f]{64}$"), re.compile(r"^[0-9a-f]{40}$")
SKIP_DIRS = {"__pycache__", ".git"}
COMMON = ["licences/components.toml", "licences/source-pins.toml", "licences/texts/gpl-2.0.txt", "licences/texts/gpl-3.0.txt"]


def is_gpl(c): return "GPL" in c["licence"]          # GPL, LGPL, AGPL


def names(path):
    out = []
    for ln in open(path, encoding="utf-8"):
        if not ln.lstrip().startswith("#"): out += [w for w in ln.split() if not w.startswith("#")]
    return out


def keyvals(path):
    d = {}
    for ln in open(path, encoding="utf-8"):
        if "=" in ln and not ln.lstrip().startswith("#"): k, v = ln.split("=", 1); d[k.strip()] = v.strip()
    return d


def debian_packages(repo, comps):
    """component id -> shipped binary packages it claims (image/packages.txt + runtime-packages.txt)."""
    shipped = set()
    for f in ("image/packages.txt", "licences/runtime-packages.txt"):
        p = os.path.join(repo, f)
        if os.path.isfile(p): shipped |= set(names(p))
    per = {c["id"]: [] for c in comps}
    for pk in sorted(shipped):
        for c in comps:
            if c.get("debian") and any(fnmatch.fnmatchcase(pk, g) for g in c.get("packages", [])): per[c["id"]].append(pk); break
    return per


def pin_sources(repo, cid, pin_ids, problems):
    """Tarballs for the component's `pins` (devices/rgds/card/pins.txt; rocknix-commit expands to its text files)."""
    pf = os.path.join(repo, "devices/rgds/card/pins.txt"); rows = {}
    if os.path.isfile(pf):
        for ln in open(pf, encoding="utf-8"):
            if ln.strip() and not ln.startswith("#"): f = [x.strip() for x in ln.rstrip("\n").split("|")]; rows[f[0]] = f
    out = []
    for i in pin_ids:
        r = rows.get(i)
        if not r: problems.append("%s: pin %s is not in pins.txt" % (cid, i)); continue
        if r[1] == "-":      # ROCKNIX: only the listed text files at one commit
            rf = os.path.join(repo, "devices/rgds/card/rocknix-files.txt")
            base = "https://raw.githubusercontent.com/ROCKNIX/distribution/" + r[2]
            for ln in (open(rf, encoding="utf-8") if os.path.isfile(rf) else []):
                if ln.strip(): h, p = ln.split(None, 1); out.append(dict(kind="tarball", name="rocknix/" + p.strip(), url=base + "/" + p.strip(), sha256=h))
        else: out.append(dict(kind="tarball", name=r[1], url=r[3], sha256=r[2]))
    return out


def manifest(repo):
    """-> ({component id: [source, ...]}, problems). Sources: tarball {name,url,sha256}, git {name,url,commit,submodules}, repo {paths}, debian {packages,release}."""
    problems = []
    comps = tomllib.load(open(os.path.join(repo, "licences/components.toml"), "rb")).get("component", [])
    ids = {c["id"] for c in comps}; man = {}
    sp = os.path.join(repo, "licences/source-pins.toml")
    entries = tomllib.load(open(sp, "rb")).get("source", []) if os.path.isfile(sp) else []
    debs = debian_packages(repo, comps)
    for c in comps:
        cid, srcs = c["id"], []
        if is_gpl(c): srcs += pin_sources(repo, cid, c.get("pins", []), problems)   # proprietary pins (libmali, Rockchip blob, firmware) are never bundled
        if c.get("debian") and is_gpl(c) and debs[cid]:
            m = re.search(r"\((\w+)\)", c["version"]); srcs.append(dict(kind="debian", packages=debs[cid], release=m.group(1) if m else "stable"))
        for e in entries:
            if e["component"] != cid: continue
            s = dict(e)
            if s["kind"] == "git":
                if s.get("pinfile"):
                    pf = os.path.join(repo, s["pinfile"])
                    if not os.path.isfile(pf): problems.append("%s: pinfile %s is missing" % (cid, s["pinfile"])); continue
                    kv = keyvals(pf); s.setdefault("url", kv.get("repo")); s["commit"] = kv.get("commit") or kv.get("SHA")
                s["name"] = "%s-%s.tar.gz" % (cid, (s.get("commit") or "unpinned")[:12])
            srcs.append(s)
        if srcs or is_gpl(c): man[cid] = srcs
    for e in entries:
        if e["component"] not in ids: problems.append("source-pins.toml: entry for %s, which is not in components.toml" % e["component"])
    for c in comps:
        if is_gpl(c) and not man.get(c["id"]): problems.append("%s: GPL/LGPL component with no source entry (licence %s)" % (c["id"], c["licence"]))
    for cid, srcs in man.items():
        for s in srcs:
            k = s["kind"]
            if k == "tarball":
                if not HEX64.match(s.get("sha256", "")): problems.append("%s: %s has no valid sha256" % (cid, s.get("name")))
                if not str(s.get("url", "")).startswith("https://"): problems.append("%s: %s needs an https url" % (cid, s.get("name")))
            elif k == "git":
                if not HEX40.match(s.get("commit") or ""): problems.append("%s: git source has no 40-hex commit" % cid)
                if not str(s.get("url", "")).startswith("https://"): problems.append("%s: git source needs an https url" % cid)
            elif k == "repo":
                for p in s.get("paths", []):
                    if not os.path.exists(os.path.join(repo, p)): problems.append("%s: repo path %s does not exist" % (cid, p))
            elif k != "debian": problems.append("%s: unknown source kind %r" % (cid, k))
    return man, problems


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def fetch_tarball(s, cache, offline):
    dest = os.path.join(cache, s["name"])
    if os.path.isfile(dest):
        if sha256_file(dest) == s["sha256"]: return dest
        if offline: raise SystemExit("source-release: cached %s has the wrong sha256 (pinned %s)" % (s["name"], s["sha256"]))
        os.remove(dest)
    if offline: raise SystemExit("source-release: %s is not in the cache and --offline is set" % s["name"])
    os.makedirs(os.path.dirname(dest), exist_ok=True); part = dest + ".part"
    with urllib.request.urlopen(urllib.request.Request(s["url"], headers={"User-Agent": "source-release"}), timeout=120) as r, open(part, "wb") as f:
        shutil.copyfileobj(r, f)
    got = sha256_file(part)
    if got != s["sha256"]:
        os.remove(part); raise SystemExit("source-release: %s sha256 %s, pinned %s" % (s["name"], got, s["sha256"]))
    os.replace(part, dest); return dest


def git(*a, cwd=None): subprocess.run(["git", *a], cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def fetch_git(s, cache, offline):
    dest = os.path.join(cache, s["name"])
    if os.path.isfile(dest): return dest
    if offline: raise SystemExit("source-release: %s is not in the cache and --offline is set" % s["name"])
    w = tempfile.mkdtemp(prefix="srcrel-", dir=cache)
    try:
        git("init", "-q", w); git("fetch", "-q", "--depth", "1", s["url"], s["commit"], cwd=w); git("checkout", "-q", "FETCH_HEAD", cwd=w)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=w, capture_output=True, text=True, check=True).stdout.strip()
        if head != s["commit"]: raise SystemExit("source-release: %s fetched %s, pinned %s" % (s["url"], head, s["commit"]))
        if s.get("submodules"): git("-c", "protocol.file.allow=never", "submodule", "update", "-q", "--init", "--recursive", "--depth", "1", cwd=w)
        part = dest + ".part"
        cmd = "tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner --exclude=.git -cf - . | gzip -n -9 > %s" % shlex_q(part)
        subprocess.run(cmd, shell=True, cwd=w, check=True); os.replace(part, dest)
    finally:
        shutil.rmtree(w, ignore_errors=True)
    return dest


def shlex_q(p):
    import shlex; return shlex.quote(p)


def our_files(repo, paths, problems):
    """Files under the repo paths, minus caches; names and key material checked with the release guards."""
    out = []
    for p in paths:
        full = os.path.join(repo, p)
        walk = [(os.path.dirname(full), [], [os.path.basename(full)])] if os.path.isfile(full) else os.walk(full)
        for d, dirs, files in walk:
            dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
            for f in sorted(files):
                rel = os.path.relpath(os.path.join(d, f), repo)
                bad = publish.forbidden(rel)
                if bad: problems.append("%s: forbidden file name (matches %s)" % (rel, bad)); continue
                try: head = open(os.path.join(repo, rel), "rb").read(1 << 21)
                except OSError as e: problems.append("%s: unreadable (%s)" % (rel, e)); continue
                if publish.PEM_RE.search(head): problems.append("%s: private key material" % rel); continue
                out.append(rel)
    return sorted(set(out))


def sources_md(version, man, comps, ours, upstream, unpinned, rev):
    L = ["# EternalOS %s: corresponding source" % version, "",
         "This bundle holds the source of the GPL and LGPL parts of EternalOS %s: what each came from, our changes, and how to rebuild." % version, "",
         "Verify every file with `sha256sum -c sha256sums` in this folder. Our repo revision: `%s`." % rev, "",
         "## Components", "", "| Component | Licence | Upstream source (pinned) | Our files |", "|---|---|---|---|"]
    byid = {c["id"]: c for c in comps}
    for cid, srcs in man.items():
        up = [x for x in srcs if x["kind"] in ("tarball", "git")]
        ts = [x for x in up if x["name"].startswith("rocknix/")]; up = [x for x in up if x not in ts]
        cells = ["`upstream/%s` sha256 `%s`" % (x["name"], upstream[x["name"]]) + (" (git %s @ %s)" % (x["url"], x["commit"]) if x["kind"] == "git" else "") for x in up]
        if ts: cells.append("%d ROCKNIX text files under `upstream/rocknix/` (commit in pins.txt)" % len(ts))
        for x in srcs:
            if x["kind"] == "debian": cells.append("Debian %s source of the packages in `debian/%s.packages`" % (x["release"], cid))
        mine = sorted({p for x in srcs if x["kind"] == "repo" for p in x["paths"]})
        L.append("| %s | %s | %s | %s |" % (cid, byid[cid]["licence"], "<br>".join(cells) or "none", ", ".join("`ours/%s`" % p for p in mine) or "none"))
    L += ["", "## How to rebuild", "",
          "- Kernel, U-Boot, mali_kbase, firmware, the card image: `ours/devices/rgds/card/` (`build.sh`, `kernel.sh`, `uboot.sh`, `assemble.sh`; `pins.txt` and `rocknix-files.txt` name every input and its sha256).",
          "- Azahar: unpack `upstream/azahar-*.tar.gz` (submodules included), apply `ours/azahar/patches/*.patch` in order, copy `ours/azahar/overlay/` over the tree, build with `ours/azahar/build.sh`.",
          "- melonDS: unpack `upstream/melonds-*.tar.gz`, apply `ours/melonds/patches/*.patch`, copy `ours/melonds/eternalos/`, build with `ours/melonds/build.sh`.",
          "- RetroArch and the older-console cores: unpack `upstream/retroarch-*.tar.gz` and `upstream/retro-cores-*.tar.gz` (one per core, in the order of `ours/retroarch/cores/*.pin`), build with `ours/retroarch/build.sh` (a docker cross-build for aarch64).",
          "- Debian parts (BusyBox and the libraries): `debian/fetch.sh` downloads the source packages for the lists in `debian/`; `ours/image/build-system.sh` builds the system image.", ""]
    if unpinned:
        L += ["## Not pinned by hash", "", "These have no sha256 in this bundle (Debian source packages follow the release's suite); `debian/fetch.sh` fetches them: " + ", ".join(unpinned) + ".", ""]
    L += ["Upstream trees are as published; the forbidden-file guard applies to `ours/` only. No Nintendo file, key or game is in this bundle.", ""]
    return "\n".join(L)


FETCH_SH = """#!/bin/sh
# Download the Debian source packages for the lists in this folder (needs a deb-src line for the suite and network).
set -eu
suite=${1:-%s}
echo "deb-src http://deb.debian.org/debian $suite main" > /tmp/eternalos-src.list
for l in *.packages; do for p in $(cat "$l"); do
  apt-get -o Dir::Etc::sourcelist=/tmp/eternalos-src.list -o Dir::Etc::sourceparts=/dev/null source --download-only "$p" || echo "FAILED $p"
done; done
"""


def build(a):
    repo = os.path.realpath(a.repo)
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$", a.version): raise SystemExit("source-release: bad --version %r" % a.version)
    comps = tomllib.load(open(os.path.join(repo, "licences/components.toml"), "rb"))["component"]
    man, problems = manifest(repo)
    mine = sorted({p for s in man.values() for x in s if x["kind"] == "repo" for p in x["paths"]} | set(COMMON))
    files = our_files(repo, [p for p in mine if os.path.exists(os.path.join(repo, p))], problems)
    unpinned = [cid for cid, s in man.items() if any(x["kind"] == "debian" for x in s)]
    if problems:
        print("source-release: problems:", file=sys.stderr)
        for p in problems: print("  " + p, file=sys.stderr)
        return 1
    if a.strict and unpinned:
        print("source-release: --strict: no sha256 for the Debian sources of: " + ", ".join(unpinned), file=sys.stderr); return 1
    if a.dry_run:
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] in ("tarball", "git"): print("%-14s %-6s %s  %s" % (cid, s["kind"], s["name"], s.get("sha256") or s["commit"]))
                elif s["kind"] == "repo": print("%-14s repo   %s" % (cid, " ".join(s["paths"])))
                else: print("%-14s debian %d packages (%s), no sha256" % (cid, len(s["packages"]), s["release"]))
        print("ours: %d files; bundle would be %s/eternalos-source-%s" % (len(files), a.out, a.version)); return 0
    b = os.path.join(a.out, "eternalos-source-" + a.version)
    if os.path.exists(b): raise SystemExit("source-release: %s exists; remove it yourself first" % b)
    own_cache = not a.cache; cache = a.cache or tempfile.mkdtemp(prefix="srcrel-cache-"); os.makedirs(cache, exist_ok=True)
    stage = tempfile.mkdtemp(prefix="srcrel-stage-", dir=os.path.realpath(a.out) if os.path.isdir(a.out) else None)
    try:
        upstream = {}
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] not in ("tarball", "git") or s["name"] in upstream: continue
                src = (fetch_tarball if s["kind"] == "tarball" else fetch_git)(s, cache, a.offline)
                dst = os.path.join(stage, "upstream", s["name"]); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copyfile(src, dst)
                upstream[s["name"]] = sha256_file(dst)
        for rel in files:
            dst = os.path.join(stage, "ours", rel); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(os.path.join(repo, rel), dst)
        os.makedirs(os.path.join(stage, "debian"))
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] == "debian": open(os.path.join(stage, "debian", cid + ".packages"), "w").write("\n".join(s["packages"]) + "\n")
        rel_suite = next((s["release"] for ss in man.values() for s in ss if s["kind"] == "debian"), "stable")
        fs = os.path.join(stage, "debian", "fetch.sh"); open(fs, "w").write(FETCH_SH % rel_suite); os.chmod(fs, 0o755)
        try: rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip() or "unknown"
        except OSError: rev = "unknown"
        open(os.path.join(stage, "SOURCES.md"), "w").write(sources_md(a.version, man, comps, files, upstream, unpinned, rev))
        json.dump(dict(version=a.version, repo_revision=rev, components=man, unpinned=unpinned), open(os.path.join(stage, "manifest.json"), "w"), indent=1)
        allf = sorted(os.path.relpath(os.path.join(d, f), stage) for d, _, fl in os.walk(stage) for f in fl)
        open(os.path.join(stage, "sha256sums"), "w").write("".join("%s  %s\n" % (sha256_file(os.path.join(stage, f)), f) for f in allf))
        os.makedirs(a.out, exist_ok=True); os.replace(stage, b); stage = None
    finally:
        if stage: shutil.rmtree(stage, ignore_errors=True)
        if own_cache: shutil.rmtree(cache, ignore_errors=True)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fl in os.walk(b) for f in fl)
    print("source-release: %s: %d upstream files, %d ours, %.1f MB%s" % (b, len(upstream), len(files), size / 1e6, "; no sha256 for " + ", ".join(unpinned) if unpinned else ""))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0]); sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("--version", required=True); b.add_argument("--out")
    b.add_argument("--cache"); b.add_argument("--offline", action="store_true"); b.add_argument("--dry-run", action="store_true")
    b.add_argument("--strict", action="store_true"); b.add_argument("--repo", default=REPO)
    a = ap.parse_args(argv)
    if not a.out and not a.dry_run: ap.error("--out is required unless --dry-run")
    a.out = a.out or "OUT"
    return build(a)


if __name__ == "__main__":
    sys.exit(main())
