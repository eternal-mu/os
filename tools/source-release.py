#!/usr/bin/env python3
"""source-release: build the per-version GPL source bundle (GPL section 3: the corresponding source next to the binary).

  tools/source-release.py build --version X --out DIR [--cache DIR] [--offline] [--dry-run] [--prefetch] [--strict] [--repo PATH]
    [--image-packages DPKG_STATUS] [--kernel-config kernel.config.card]
  tools/source-release.py split --archive eternalos-source-X.tar.xz --version X --out DIR [--max-part-bytes N]   the release assets: numbered parts, SOURCES.sha256, README
  tools/source-release.py verify DIR [--deep]                                                              check the parts against SOURCES.sha256 (--deep: they join into one xz tar)

Reads licences/components.toml (every component whose licence names GPL, LGPL included, must have a source), licences/source-pins.toml,
devices/rgds/card/pins.txt (+ rocknix-files.txt), the package lists and the *PIN files. Writes DIR/eternalos-source-X/ with upstream/
(pinned tarballs, sha256 verified; git pins as tar.gz), ours/ (our patches, configs, build scripts), debian/ (package lists + a fetch
script), SOURCES.md, sha256sums and manifest.json. --cache keeps downloads between runs; --offline never touches the network;
--dry-run lists and fetches nothing; --strict also fails on sources that carry no sha256/commit (the Debian packages unless --image-packages pins them) and on a missing --kernel-config. Never uploads.
split cuts ONE tar.xz of the bundle into parts of at most 1.9 GiB (GitHub allows 2 GiB per asset): one archive means one tar/xz command on the
packer's side and `cat` on the user's, whatever the size. Nothing here publishes: where the bundle goes on release is a separate decision (docs/source-release.md)."""
import argparse, fnmatch, hashlib, json, lzma, os, re, shutil, subprocess, sys, tempfile, tomllib, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.realpath(os.path.join(HERE, ".."))
sys.path.insert(0, REPO); sys.path.insert(0, HERE)
from fetch_pinned import fetch, retry, http_fetch, ShaMismatch   # tools/: retries, mirrors, sha256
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
        if s["sha256"] is None or sha256_file(dest) == s["sha256"]: return dest
        if offline: raise SystemExit("source-release: cached %s has the wrong sha256 (pinned %s)" % (s["name"], s["sha256"]))
        os.remove(dest)
    if offline: raise SystemExit("source-release: %s is not in the cache and --offline is set" % s["name"])
    os.makedirs(os.path.dirname(dest), exist_ok=True); part = dest + ".part"
    if s["sha256"] is None:   # unpinned (non-strict) source: retried, nothing to verify against
        retry(lambda: http_fetch(s["url"], part, 120))
    else:
        try: fetch(dest, s["sha256"], [s["url"]], timeout=120); return dest
        except ShaMismatch as e: raise SystemExit("source-release: %s" % e)
    os.replace(part, dest); return dest


def git(*a, cwd=None): subprocess.run(["git", *a], cwd=cwd, check=True, stdout=subprocess.DEVNULL)


def git_net(*a, cwd=None): retry(lambda: git(*a, cwd=cwd), errors=(subprocess.CalledProcessError,))   # fetch / submodule update: the network ones


def fetch_git(s, cache, offline):
    dest = os.path.join(cache, s["name"])
    if os.path.isfile(dest): return dest
    if offline: raise SystemExit("source-release: %s is not in the cache and --offline is set" % s["name"])
    w = tempfile.mkdtemp(prefix="srcrel-", dir=cache)
    try:
        git("init", "-q", w); git("remote", "add", "origin", s["url"], cwd=w)   # relative submodule urls (../Name.git) resolve against it
        git_net("fetch", "-q", "--depth", "1", s["url"], s["commit"], cwd=w); git("checkout", "-q", "FETCH_HEAD", cwd=w)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=w, capture_output=True, text=True, check=True).stdout.strip()
        if head != s["commit"]: raise SystemExit("source-release: %s fetched %s, pinned %s" % (s["url"], head, s["commit"]))
        if s.get("submodules"): git_net("-c", "protocol.file.allow=never", "submodule", "update", "-q", "--init", "--recursive", "--depth", "1", cwd=w)
        part = dest + ".part"
        cmd = "tar --sort=name --mtime=@0 --owner=0 --group=0 --numeric-owner --exclude=.git -cf - . | gzip -n -9 > %s" % shlex_q(part)
        subprocess.run(cmd, shell=True, cwd=w, check=True); os.replace(part, dest)
    finally:
        shutil.rmtree(w, ignore_errors=True)
    return dest


def shlex_q(p):
    import shlex; return shlex.quote(p)


SNAP = "https://snapshot.debian.org/archive/debian/"
KCONFIG_REL = "devices/rgds/card/kernel.config.card"   # where the card's final .config sits under ours/


def snapshot_ts(repo):
    """The snapshot.debian.org timestamp the image was built from (image/debian-snapshot: the one place; build-system.sh reads it too)."""
    p = os.path.join(repo, "image/debian-snapshot")
    ts = (names(p) or [""])[0] if os.path.isfile(p) else ""
    if not re.match(r"^\d{8}T\d{6}Z$", ts): raise SystemExit("source-release: image/debian-snapshot is missing or not a YYYYMMDDTHHMMSSZ timestamp")
    return ts


def deb822(text):
    """[{field: value}] from a Packages/Sources/status style file (continuation lines joined with newlines)."""
    out = []
    for block in re.split(r"\n\s*\n", text.strip("\n")):
        d, last = {}, None
        for ln in block.split("\n"):
            if ln[:1] in (" ", "\t") and last: d[last] += "\n" + ln.strip()
            elif ":" in ln: last, v = ln.split(":", 1); d[last] = v.strip()
        if d: out.append(d)
    return out


def parse_status(text):
    """Installed binaries of a dpkg status file -> [{package, version, source, source_version}] (Source: name or 'name (version)')."""
    out = []
    for d in deb822(text):
        if not d.get("Status", "").endswith(" installed") or "Package" not in d: continue
        m = re.match(r"^(\S+)(?:\s+\((\S+)\))?$", d.get("Source", "")) if d.get("Source") else None
        out.append(dict(package=d["Package"], version=d.get("Version", ""), source=m.group(1) if m else d["Package"],
                        source_version=(m.group(2) if m and m.group(2) else d.get("Version", ""))))
    return out


def debian_pins(repo, status_text, cache, offline, claimed, problems):
    """Resolve the image's binaries to source packages in the snapshot. -> dict(snapshot, suite, release_sha256, sources_sha256, sources=[...]); fills problems."""
    ts, suite = snapshot_ts(repo), "trixie"; base = "%s%s/" % (SNAP, ts); pkgs = parse_status(status_text)
    if not pkgs: problems.append("--image-packages: no installed packages in the dpkg status file"); return None
    for cid, want in claimed.items():
        for pk in sorted(set(want) - {p["package"] for p in pkgs}): problems.append("%s: claims %s, which the image does not install (rebuild the image or fix the lists)" % (cid, pk))
    rel = fetch_tarball(dict(name="debian/%s/dists/%s/Release" % (ts, suite), url=base + "dists/%s/Release" % suite, sha256=None), cache, offline)
    m = re.search(r"^ ([0-9a-f]{64}) +\d+ main/source/Sources\.xz$", open(rel, encoding="utf-8").read(), re.M)
    if not m: raise SystemExit("source-release: the snapshot's Release file has no main/source/Sources.xz")
    sx = dict(name="debian/%s/dists/%s/main/source/Sources.xz" % (ts, suite), url=base + "dists/%s/main/source/Sources.xz" % suite, sha256=m.group(1))
    index = {(d["Package"], d["Version"]): d for d in deb822(lzma.open(fetch_tarball(sx, cache, offline), "rt", encoding="utf-8").read())}
    bysrc = {}
    for p in pkgs: bysrc.setdefault((p["source"], p["source_version"]), []).append(p["package"])
    sources = []
    for (src, ver), bins in sorted(bysrc.items()):
        e = index.get((src, ver))
        if not e: problems.append("%s %s (source of %s): not in the Debian snapshot %s" % (src, ver, ", ".join(sorted(bins)), ts)); continue
        files = []
        for ln in e.get("Checksums-Sha256", "").split("\n"):
            if ln.strip(): h, size, n = ln.split(); files.append(dict(name=n, sha256=h, size=int(size)))
        dsc = [f for f in files if f["name"].endswith(".dsc")]
        if not dsc: problems.append("%s %s: no .dsc in the snapshot's Sources index" % (src, ver)); continue
        sources.append(dict(source=src, version=ver, directory=e["Directory"], dsc_sha256=dsc[0]["sha256"], files=files, binaries=sorted(bins)))
    return dict(snapshot=ts, suite=suite, release_sha256=sha256_file(rel), sources_sha256=sx["sha256"], sources=sources)


def fetch_debian_sources(deb, cache, offline, stage):
    """Download (verified against the snapshot's Sources index) every source file into stage/debian/sources; -> {relpath: sha256}."""
    got = {}; d = os.path.join(stage, "debian", "sources"); os.makedirs(d)
    for s in deb["sources"]:
        for f in s["files"]:
            src = fetch_tarball(dict(name="debian/%s/%s/%s" % (deb["snapshot"], s["directory"], f["name"]), sha256=f["sha256"],
                                     url="%s%s/%s/%s" % (SNAP, deb["snapshot"], s["directory"], f["name"])), cache, offline)
            if f["name"] not in got: shutil.copyfile(src, os.path.join(d, f["name"])); got[f["name"]] = f["sha256"]
    return got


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


def sources_md(version, man, comps, ours, upstream, unpinned, rev, deb=None, kconfig=None):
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
            if x["kind"] == "debian":
                cells.append("Debian %s source of the packages in `debian/%s.packages`" % (x["release"], cid) +
                             (": snapshot %s, files in `debian/sources/`, hashes in `debian/sources.txt`" % deb["snapshot"] if deb else ""))
        mine = sorted({p for x in srcs if x["kind"] == "repo" for p in x["paths"]} | ({KCONFIG_REL} if kconfig and cid == "kernel" else set()))
        L.append("| %s | %s | %s | %s |" % (cid, byid[cid]["licence"], "<br>".join(cells) or "none", ", ".join("`ours/%s`" % p for p in mine) or "none"))
    L += ["", "## How to rebuild", "",
          "- Kernel, U-Boot, mali_kbase, firmware, the card image: `ours/devices/rgds/card/` (`build.sh`, `kernel.sh`, `uboot.sh`, `assemble.sh`; `pins.txt` and `rocknix-files.txt` name every input and its sha256).",
          "- Azahar: unpack `upstream/azahar-*.tar.gz` (submodules included), apply `ours/azahar/patches/*.patch` in order, copy `ours/azahar/overlay/` over the tree, build with `ours/azahar/build.sh`.",
          "- melonDS: unpack `upstream/melonds-*.tar.gz`, apply `ours/melonds/patches/*.patch`, copy `ours/melonds/eternalos/`, build with `ours/melonds/build.sh`.",
          "- PPSSPP: unpack `upstream/ppsspp-*.tar.gz` (submodules included), copy `ours/ppsspp/eternalos/` to `UI/eternalos/`, apply `ours/ppsspp/patches/*.patch` in order, build with `ours/ppsspp/build.sh`.",
          "- RetroArch and the older-console cores: unpack `upstream/retroarch-*.tar.gz` and `upstream/retro-cores-*.tar.gz` (one per core, in the order of `ours/retroarch/cores/*.pin`), build with `ours/retroarch/build.sh` (a docker cross-build for aarch64).",
          "- Debian parts (BusyBox and the libraries): " + ("`debian/sources/` holds the source package (`.dsc` + tarballs) of every binary in the system image, fetched from snapshot.debian.org at %s, which is the snapshot `ours/image/build-system.sh` installs from (`ours/image/debian-snapshot`); unpack one with `dpkg-source -x X.dsc`; `debian/sources.txt` lists each source with its .dsc sha256 and its binaries." % deb["snapshot"] if deb else "`debian/fetch.sh` downloads the source packages for the lists in `debian/`") + " `ours/image/build-system.sh` builds the system image.", ""]
    if unpinned:
        L += ["## Not pinned by hash", "", "These have no sha256 in this bundle (Debian source packages follow the release's suite); `debian/fetch.sh` fetches them: " + ", ".join(unpinned) + ".", ""]
    if kconfig: L += ["The card kernel's final `.config` is `ours/%s` (sha256 `%s`): the pinned config plus the deltas of `kernel.sh`, as built." % (KCONFIG_REL, kconfig), ""]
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
    unpinned = [] if a.image_packages else [cid for cid, s in man.items() if any(x["kind"] == "debian" for x in s)]
    if a.kernel_config and not os.path.isfile(a.kernel_config): problems.append("--kernel-config %s is not a file" % a.kernel_config)
    if a.image_packages and not os.path.isfile(a.image_packages): problems.append("--image-packages %s is not a file" % a.image_packages)
    if a.strict and "kernel" in man and not a.kernel_config:
        problems.append("--strict: no kernel.config.card (the card build writes it next to the image: pass --kernel-config out/rgds-card/kernel.config.card)")
    if problems:
        print("source-release: problems:", file=sys.stderr)
        for p in problems: print("  " + p, file=sys.stderr)
        return 1
    if a.prefetch:   # only fill --cache with the pinned upstream tarballs and git trees (CI does it while the image job still builds the dpkg status the strict run needs); no bundle, no --strict checks
        if not a.cache: print("source-release: --prefetch needs --cache", file=sys.stderr); return 1
        os.makedirs(a.cache, exist_ok=True); got = set()
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] in ("tarball", "git") and s["name"] not in got: (fetch_tarball if s["kind"] == "tarball" else fetch_git)(s, a.cache, a.offline); got.add(s["name"])
        print("source-release: prefetched %d upstream sources into %s" % (len(got), a.cache)); return 0
    if a.strict and unpinned:
        print("source-release: --strict: no sha256 for the Debian sources of: " + ", ".join(unpinned) + " (pass --image-packages: the image's dpkg status)", file=sys.stderr); return 1
    if a.dry_run:
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] in ("tarball", "git"): print("%-14s %-6s %s  %s" % (cid, s["kind"], s["name"], s.get("sha256") or s["commit"]))
                elif s["kind"] == "repo": print("%-14s repo   %s" % (cid, " ".join(s["paths"])))
                else: print("%-14s debian %d packages (%s), no sha256" % (cid, len(s["packages"]), s["release"]))
        if a.image_packages: print("debian: %d installed binaries in the image, sources pinned to snapshot %s" % (len(parse_status(open(a.image_packages, encoding="utf-8").read())), snapshot_ts(repo)))
        print("ours: %d files; bundle would be %s/eternalos-source-%s" % (len(files), a.out, a.version)); return 0
    b = os.path.join(a.out, "eternalos-source-" + a.version)
    if os.path.exists(b): raise SystemExit("source-release: %s exists; remove it yourself first" % b)
    own_cache = not a.cache; cache = a.cache or tempfile.mkdtemp(prefix="srcrel-cache-"); os.makedirs(cache, exist_ok=True)
    stage = tempfile.mkdtemp(prefix="srcrel-stage-", dir=os.path.realpath(a.out) if os.path.isdir(a.out) else None)
    try:
        deb = None
        if a.image_packages:
            claimed = {cid: x["packages"] for cid, ss in man.items() for x in ss if x["kind"] == "debian"}
            dprob = []; deb = debian_pins(repo, open(a.image_packages, encoding="utf-8").read(), cache, a.offline, claimed, dprob)
            if dprob:
                print("source-release: problems:", file=sys.stderr)
                for p in dprob: print("  " + p, file=sys.stderr)
                return 1
        upstream = {}
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] not in ("tarball", "git") or s["name"] in upstream: continue
                src = (fetch_tarball if s["kind"] == "tarball" else fetch_git)(s, cache, a.offline)
                dst = os.path.join(stage, "upstream", s["name"]); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copyfile(src, dst)
                upstream[s["name"]] = sha256_file(dst)
        for rel in files:
            dst = os.path.join(stage, "ours", rel); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(os.path.join(repo, rel), dst)
        kconfig = None
        if a.kernel_config:
            dst = os.path.join(stage, "ours", KCONFIG_REL); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copyfile(a.kernel_config, dst); kconfig = sha256_file(dst)
        debsrc = fetch_debian_sources(deb, cache, a.offline, stage) if deb else {}
        os.makedirs(os.path.join(stage, "debian"), exist_ok=True)
        if deb:
            open(os.path.join(stage, "debian", "sources.txt"), "w").write(
                "# snapshot %s (suite %s); sha256 of the .dsc, source package, version, binaries built from it\n" % (deb["snapshot"], deb["suite"]) +
                "".join("%s  %s %s  %s\n" % (x["dsc_sha256"], x["source"], x["version"], " ".join(x["binaries"])) for x in deb["sources"]))
        for cid, srcs in man.items():
            for s in srcs:
                if s["kind"] == "debian": open(os.path.join(stage, "debian", cid + ".packages"), "w").write("\n".join(s["packages"]) + "\n")
        rel_suite = next((s["release"] for ss in man.values() for s in ss if s["kind"] == "debian"), "stable")
        if not deb: fs = os.path.join(stage, "debian", "fetch.sh"); open(fs, "w").write(FETCH_SH % rel_suite); os.chmod(fs, 0o755)
        try: rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip() or "unknown"
        except OSError: rev = "unknown"
        open(os.path.join(stage, "SOURCES.md"), "w").write(sources_md(a.version, man, comps, files, upstream, unpinned, rev, deb, kconfig))
        json.dump(dict(version=a.version, repo_revision=rev, components=man, unpinned=unpinned, debian=deb, kernel_config_sha256=kconfig), open(os.path.join(stage, "manifest.json"), "w"), indent=1)
        allf = sorted(os.path.relpath(os.path.join(d, f), stage) for d, _, fl in os.walk(stage) for f in fl)
        open(os.path.join(stage, "sha256sums"), "w").write("".join("%s  %s\n" % (sha256_file(os.path.join(stage, f)), f) for f in allf))
        os.makedirs(a.out, exist_ok=True); os.replace(stage, b); stage = None
    finally:
        if stage: shutil.rmtree(stage, ignore_errors=True)
        if own_cache: shutil.rmtree(cache, ignore_errors=True)
    size = sum(os.path.getsize(os.path.join(d, f)) for d, _, fl in os.walk(b) for f in fl)
    print("source-release: %s: %d upstream files, %d ours, %.1f MB%s" % (b, len(upstream), len(files), size / 1e6, "; no sha256 for " + ", ".join(unpinned) if unpinned else ""))
    return 0


DEFAULT_PART_BYTES = int(1.9 * 1024 ** 3)
GITHUB_MAX_ASSET = 2 * 1024 ** 3 - 1
SUMS = "SOURCES.sha256"
README = """EternalOS %(v)s source bundle, in %(n)d part(s)

The GPL source of this release is one archive, eternalos-source-%(v)s.tar.xz, cut into numbered parts because GitHub limits one release asset to 2 GiB.

Check the parts (put every .tar.xz.NNN file and %(sums)s in one directory):
    sha256sum -c %(sums)s
Put them back together and unpack:
    cat eternalos-source-%(v)s.tar.xz.* > eternalos-source-%(v)s.tar.xz
    tar -xJf eternalos-source-%(v)s.tar.xz
The archive holds eternalos-source-%(v)s/ with SOURCES.md (what is in it and where each piece comes from) and its own sha256sums.
"""


def _part_re(): return re.compile(r"^(eternalos-source-[A-Za-z0-9][A-Za-z0-9._+-]*\.tar\.xz)\.(\d{3,})$")


def split(a):
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._+-]*$", a.version): raise SystemExit("source-release: bad --version %r" % a.version)
    if not 0 < a.max_part_bytes <= GITHUB_MAX_ASSET: raise SystemExit("source-release: --max-part-bytes must be 1 .. %d (GitHub's per-asset limit)" % GITHUB_MAX_ASSET)
    if not os.path.isfile(a.archive): raise SystemExit("source-release: %s is not a file" % a.archive)
    base = "eternalos-source-%s.tar.xz" % a.version
    os.makedirs(a.out, exist_ok=True)
    mine = [f for f in os.listdir(a.out) if f.startswith(base + ".") or f in (SUMS, "eternalos-source-%s.README.txt" % a.version)]
    if mine: raise SystemExit("source-release: %s exists in %s; remove it yourself first" % (mine[0], a.out))
    sums = []; n = 0
    with open(a.archive, "rb") as src:
        while True:
            n += 1; name = "%s.%03d" % (base, n); h = hashlib.sha256(); left = a.max_part_bytes
            with open(os.path.join(a.out, name), "wb") as dst:
                while left:
                    chunk = src.read(min(1 << 22, left))
                    if not chunk: break
                    h.update(chunk); dst.write(chunk); left -= len(chunk)
            sums.append("%s  %s\n" % (h.hexdigest(), name))
            if not src.peek(1): break
    open(os.path.join(a.out, SUMS), "w").write("".join(sums))
    open(os.path.join(a.out, "eternalos-source-%s.README.txt" % a.version), "w").write(README % dict(v=a.version, n=n, sums=SUMS))
    print("source-release: %d part(s) of at most %d bytes + %s in %s" % (n, a.max_part_bytes, SUMS, a.out)); return 0


def verify(a):
    d = a.dir; bad = []
    try: lines = open(os.path.join(d, SUMS), encoding="utf-8").read().splitlines()
    except OSError: print("source-release: verify: no %s in %s" % (SUMS, d), file=sys.stderr); return 1
    rx = _part_re(); listed = []; base = None
    for l in lines:
        m = re.match(r"^([0-9a-f]{64})  (\S+)$", l)
        if not m or not rx.match(m.group(2)): bad.append("bad line in %s: %r" % (SUMS, l)); continue
        listed.append((m.group(2), m.group(1)))
    if not listed and not bad: bad.append("%s lists no parts" % SUMS)
    bases = {rx.match(n).group(1) for n, _ in listed}
    if len(bases) > 1: bad.append("parts of more than one archive: " + ", ".join(sorted(bases)))
    nums = [int(rx.match(n).group(2)) for n, _ in listed]
    if nums != list(range(1, len(nums) + 1)): bad.append("part numbers are not 1..%d in a row: %s" % (len(nums), " ".join(n for n, _ in listed)))
    for n, h in listed:
        p = os.path.join(d, n)
        if not os.path.isfile(p): bad.append("%s: missing" % n)
        elif sha256_file(p) != h: bad.append("%s: sha256 differs (corrupted or truncated)" % n)
    on_disk = {f for f in os.listdir(d) if rx.match(f)}
    for f in sorted(on_disk - {n for n, _ in listed}): bad.append("%s: not listed in %s" % (f, SUMS))
    if a.deep and not bad:
        import tarfile
        class Joined:   # the parts in order as one readable stream
            def __init__(s): s.f = iter(n for n, _ in listed); s.cur = None
            def read(s, k=-1):
                out = b""
                while k < 0 or len(out) < k:
                    if s.cur is None:
                        nxt = next(s.f, None)
                        if nxt is None: break
                        s.cur = open(os.path.join(d, nxt), "rb")
                    b = s.cur.read(-1 if k < 0 else k - len(out))
                    if not b: s.cur.close(); s.cur = None; continue
                    out += b
                return out
        try:
            with tarfile.open(fileobj=Joined(), mode="r|xz") as tf:
                for _ in tf: pass
        except (tarfile.TarError, lzma.LZMAError, EOFError, OSError) as e: bad.append("the parts do not join into one xz tar: %s" % e)
    if bad:
        print("source-release: verify FAILED:", file=sys.stderr)
        for b in bad: print("  " + b, file=sys.stderr)
        return 1
    print("source-release: %d part(s) ok%s" % (len(listed), ", join into one xz tar" if a.deep else "")); return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0]); sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build"); b.add_argument("--version", required=True); b.add_argument("--out")
    b.add_argument("--cache"); b.add_argument("--offline", action="store_true"); b.add_argument("--dry-run", action="store_true")
    b.add_argument("--prefetch", action="store_true", help="only fill --cache with the pinned upstream sources, build nothing")
    b.add_argument("--strict", action="store_true"); b.add_argument("--repo", default=REPO)
    b.add_argument("--image-packages", help="dpkg status of the system image (image/build-system.sh writes system-ARCH.img.dpkg-status): pins the Debian sources")
    b.add_argument("--kernel-config", help="kernel.config.card from the card build (devices/rgds/card/sources.sh copies it to out/rgds-card/)")
    sp = sub.add_parser("split"); sp.add_argument("--archive", required=True); sp.add_argument("--version", required=True); sp.add_argument("--out", required=True)
    sp.add_argument("--max-part-bytes", type=int, default=DEFAULT_PART_BYTES, help="largest part, default 1.9 GiB (GitHub allows 2 GiB per asset)")
    vp = sub.add_parser("verify"); vp.add_argument("dir"); vp.add_argument("--deep", action="store_true", help="also read the parts as one xz tar")
    a = ap.parse_args(argv)
    if a.cmd == "split": return split(a)
    if a.cmd == "verify": return verify(a)
    if not a.out and not a.dry_run: ap.error("--out is required unless --dry-run")
    a.out = a.out or "OUT"
    return build(a)


if __name__ == "__main__":
    sys.exit(main())
