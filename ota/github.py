"""Publish a built release dir to GitHub releases with the `gh` CLI (the test host; the production host is decided later).

Input: <root>/<channel>/{manifest.json,blobs/} as written by ota/release.py (relative blob urls). Output on the repo:
  release v0.0.<build>-test   the blobs as assets, named <sha256>.img / <sha256>.boot (immutable; one release per build)
  release ch-<channel>        manifest.json + manifest.json.sig, replaced with --clobber on every publish; devices fetch
                              https://github.com/<repo>/releases/download/ch-<channel>/manifest.json
The manifest is rewritten so each blob names its absolute asset URL, then signed again with the same seed. Order: blobs first, the
manifest last, so no device sees a manifest whose blobs are not up yet. Names are deliberately neutral: this host is public.
`gh` is already logged in; nothing here reads or prints a token."""
import base64
import json
import os
import re
import shlex
import subprocess

from . import ed25519, manifest as mf, publish as pub, release
from .errors import OtaError

NOTES = "Test build."
MAX_ASSET = 2 * 1024 ** 3 - 1  # GitHub's per-asset limit is 2 GiB
_TAG = re.compile(r"^eternalos-ota-test-[0-9A-Za-z._-]{1,40}$")   # --tag: a test release of its own; never ch-* (shared channel releases) or a build/rc release
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _run(argv):
    p = subprocess.run(argv, capture_output=True, text=True)
    if p.returncode and argv[2:3] != ["view"]:
        print((p.stderr or p.stdout).strip()[-400:])
    return p.returncode


def asset_url(repo, tag, name):
    return f"https://github.com/{repo}/releases/download/{tag}/{name}"


def publish(root, channel, repo, runner=None, seed=None, dry_run=False, out=print, max_asset=MAX_ASSET, n=None, tag=None, prerelease=False):
    """runner(argv) -> exit code. Returns {"tag", "channel_tag", "manifest", "assets"}. Raises OtaError before any gh call when the
    release dir is unsound (blob missing or not matching the manifest, forbidden content, asset over the size limit)."""
    if not _REPO.match(repo or ""):
        raise OtaError("bad_repo", "expected owner/name")
    if channel not in mf.CHANNELS:
        raise OtaError("bad_channel", channel)
    if tag is not None and not _TAG.match(tag):
        raise OtaError("bad_tag", "an own tag looks like eternalos-ota-test-<n>")
    if seed is None:
        raise OtaError("no_key", "a seed is needed to sign the rewritten manifest")
    d = os.path.join(root, channel)
    try:
        with open(os.path.join(d, "manifest.json")) as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        raise OtaError("bad_release_dir", str(e))
    own = tag
    tag = own or f"v0.0.{n if n is not None else m['build']}-test"
    pieces = [m["system"], *m["boot"].values()]
    files = {}
    for p in pieces:
        name = os.path.basename(p["url"])
        path = os.path.join(d, "blobs", name)
        if not re.match(r"^[0-9a-f]{64}\.(img|boot)$", name) or name.split(".")[0] != p["sha256"]:
            raise OtaError("bad_release_dir", f"unexpected blob name {name}")
        if not os.path.isfile(path) or os.path.getsize(path) != p["size"] or release.sha256_file(path) != p["sha256"]:
            raise OtaError("blob_mismatch", name)
        if p["size"] > max_asset:
            raise OtaError("asset_too_big", f"{name} is {p['size']} bytes, limit {max_asset}")
        files[name] = path
        p["url"] = asset_url(repo, tag, name)
    secrets = [seed, seed.hex().encode()]
    probs = [x for path in files.values() for x in pub.check_artifact(path, secrets, require_listing=False)]
    if probs:
        raise OtaError("forbidden_content", "; ".join(probs[:8]))
    gd = os.path.join(d, "github")
    os.makedirs(gd, exist_ok=True)
    raw = json.dumps(m, indent=1, sort_keys=True).encode()
    mpath = os.path.join(gd, "manifest.json")
    with open(mpath, "wb") as f:
        f.write(raw)
    with open(mpath + ".sig", "w") as f:
        f.write(base64.b64encode(ed25519.sign(seed, raw)).decode() + "\n")
    ctag = own or f"ch-{channel}"   # an own tag holds blobs and manifest together (like an rc release); the manifest_url of a test device points at it
    base = ["--repo", repo]
    create = lambda t, *f: ["gh", "release", "create", t, *base, "--title", t, "--notes", NOTES, *(["--prerelease"] if prerelease else []), *f]  # noqa: E731
    view = ["gh", "release", "view", ctag, *base]
    upload = ["gh", "release", "upload", ctag, mpath, mpath + ".sig", "--clobber", *base]
    if dry_run:
        lines = [shlex.join(create(tag, *files.values()))]
        if not own:
            lines.append(f"{shlex.join(view)} >/dev/null 2>&1 || {shlex.join(create(ctag))}")
        for line in (*lines, shlex.join(upload)):
            out(line)
    else:
        run = runner or _run
        for argv in (create(tag, *files.values()),):
            if run(argv):
                raise OtaError("gh_failed", f"release create {tag}")
        if not own and run(view) and run(create(ctag)):
            raise OtaError("gh_failed", f"release create {ctag}")
        if run(upload):
            raise OtaError("gh_failed", f"release upload {ctag}")
    return {"tag": tag, "channel_tag": ctag, "manifest": mpath, "assets": sorted(files),
            "url": asset_url(repo, ctag, "manifest.json")}
