"""Publish a built release dir to GitHub releases with the `gh` CLI (the test host; the production host is decided later).

Input: <root>/<channel>/{manifest.json,blobs/} as written by ota/release.py (relative blob urls). Output on the repo:
  release ch-<channel>        the blobs as assets, named <sha256>.img / <sha256>.boot (content-addressed, so an upload never replaces different bytes), then
                              manifest.json + manifest.json.sig, replaced with --clobber on every publish. Devices fetch
                              https://updates.eternal.mu/<project>/<channel>/manifest.json (a redirect to the release; docs/ota.md)
  release <tag>               only when extra files are given (CI: the card image and the source parts)
The manifest is rewritten so each blob names itself by a bare file name (relative to the manifest, so the address devices fetch it from does
not matter), then signed again with the same seed. Order: blobs first, the manifest last, so no device sees a manifest whose blobs are not up yet. Names are deliberately neutral: this host is public.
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
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _run(argv):
    p = subprocess.run(argv, capture_output=True, text=True)
    if p.returncode and argv[2:3] != ["view"]:
        print((p.stderr or p.stdout).strip()[-400:])
    return p.returncode


def asset_url(repo, tag, name):
    return f"https://github.com/{repo}/releases/download/{tag}/{name}"


def prepare(root, channel, repo, seed=None, tag=None, channel_tag=None, n=None, extra_assets=(), max_asset=MAX_ASSET, applet_manifest=None):
    """Everything publish does before a signature is needed: validate <root>/<channel>, rewrite the blob urls to absolute asset urls and write the
    UNSIGNED manifest to <root>/<channel>/github/manifest.json (CI signs it in a separate, approval-gated job). seed (optional) only feeds the
    private-key scan of the blobs. Returns {"tag", "channel_tag", "manifest", "files": {name: path}, "extras": {name: path}}.
    Raises OtaError before any gh call when the release dir is unsound (blob missing or not matching the manifest, forbidden content, asset too big)."""
    if not _REPO.match(repo or ""):
        raise OtaError("bad_repo", "expected owner/name")
    if channel not in mf.CHANNELS:
        raise OtaError("bad_channel", channel)
    d = os.path.join(root, channel)
    try:
        with open(os.path.join(d, "manifest.json")) as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        raise OtaError("bad_release_dir", str(e))
    tag = tag or f"v0.0.{n if n is not None else m['build']}-test"
    extras = {}
    for x in extra_assets:
        if not os.path.isfile(x) or os.path.getsize(x) > max_asset:
            raise OtaError("bad_extra_asset", os.path.basename(x))
        extras[os.path.basename(x)] = x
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
        p["url"] = name   # relative: devices resolve it against the manifest URL, so the blob sits in the same release as the manifest
    secrets = [seed, seed.hex().encode()] if seed else []
    probs = [x for path in files.values() for x in pub.check_artifact(path, secrets, require_listing=False, manifest=applet_manifest)]
    if probs:
        raise OtaError("forbidden_content", "; ".join(probs[:8]))
    gd = os.path.join(d, "github")
    os.makedirs(gd, exist_ok=True)
    mpath = os.path.join(gd, "manifest.json")
    for old in (mpath, mpath + ".sig"):
        if os.path.exists(old):
            os.unlink(old)
    with open(mpath, "wb") as f:
        f.write(json.dumps(m, indent=1, sort_keys=True).encode())
    return {"tag": tag, "channel_tag": channel_tag or f"ch-{channel}", "manifest": mpath, "files": files, "extras": extras}


def sign_manifest(mpath, seed):
    """Write <mpath>.sig: base64 ed25519 over the exact manifest bytes."""
    with open(mpath, "rb") as f:
        raw = f.read()
    with open(mpath + ".sig", "w") as f:
        f.write(base64.b64encode(ed25519.sign(seed, raw)).decode() + "\n")


def upload(plan, repo, runner=None, dry_run=False, out=print, prerelease=False, title=None, notes=None):
    """Blobs and manifest go to the channel release plan['channel_tag'] (the manifest's blob urls are relative, so they sit next to it), the manifest
    last. The extra files (card image, source parts) go to release plan['tag'] when it is a different release; with no extras and another tag there
    is no such release. In the one-release mode (tag == channel_tag) everything goes to that one release."""
    tag, ctag, mpath = plan["tag"], plan["channel_tag"], plan["manifest"]
    files, extras = plan["files"], plan["extras"]
    base = ["--repo", repo]
    create = lambda t, *f: ["gh", "release", "create", t, *base, "--title", title or t, "--notes", notes or NOTES,  # noqa: E731
                            *(["--prerelease"] if prerelease else []), *f]
    view = ["gh", "release", "view", ctag, *base]
    upload = lambda *f: ["gh", "release", "upload", ctag, *f, "--clobber", *base]  # noqa: E731
    same = tag == ctag
    steps = []
    if same:
        steps += [("create", create(tag, *files.values(), *extras.values()))]
    elif extras:
        steps += [("create", create(tag, *extras.values()))]
    steps += [("ensure", None)]
    if not same:
        steps += [("upload", upload(*files.values()))]
    steps += [("upload", upload(mpath, mpath + ".sig"))]
    ensure = f"{shlex.join(view)} >/dev/null 2>&1 || {shlex.join(create(ctag))}"
    if dry_run:
        for kind, argv in steps:
            out(ensure if kind == "ensure" else shlex.join(argv))
    else:
        run = runner or _run
        for kind, argv in steps:
            if kind == "ensure":
                if run(view) and run(create(ctag)):
                    raise OtaError("gh_failed", f"release create {ctag}")
            elif run(argv):
                raise OtaError("gh_failed", f"release {kind} {argv[3]}")
    return {"tag": tag, "channel_tag": ctag, "manifest": mpath, "assets": sorted([*files, *extras]),
            "url": asset_url(repo, ctag, "manifest.json")}


def publish(root, channel, repo, runner=None, seed=None, dry_run=False, out=print, max_asset=MAX_ASSET, n=None,
            tag=None, channel_tag=None, prerelease=False, title=None, notes=None, extra_assets=(), applet_manifest=None):
    """tag/channel_tag/prerelease/title/notes/extra_assets: the one-release mode (an rc): everything goes to ONE release `tag`, blobs, the
    extra files (the card image and its checksum, not scanned here: the card build's preflight owns them) and last the manifest.
    runner(argv) -> exit code. Returns {"tag", "channel_tag", "manifest", "assets", "url"}. prepare + sign + upload in one go (tests, rcs);
    CI runs the three apart so the signing key lives only in the approval-gated job."""
    if seed is None:
        raise OtaError("no_key", "a seed is needed to sign the rewritten manifest")
    plan = prepare(root, channel, repo, seed=seed, tag=tag, channel_tag=channel_tag, n=n, extra_assets=extra_assets, max_asset=max_asset,
                   applet_manifest=applet_manifest)
    sign_manifest(plan["manifest"], seed)
    return upload(plan, repo, runner=runner, dry_run=dry_run, out=out, prerelease=prerelease, title=title, notes=notes)
