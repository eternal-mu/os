"""CI release helpers (docs/ci.md): tag -> plan, and the approval-gated signing step. No network, no gh: tools/ci-release is the CLI and the
workflows (ci/github/release.yml) call it. Kept apart from ota/github.py so the signing key is only ever read by `sign`."""
import json
import os
import re

from . import ed25519, manifest as mf
from .testkey import TEST_PUBLIC

STABLE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
BETA = re.compile(r"^v(\d+)\.(\d+)\.(\d+)-beta\.(\d+)$")
CITEST = re.compile(r"^v0\.0\.0-citest\.(\d+)$")   # pipeline test: only when the repo allows it (allow_citest), only the release-test environment
class CiError(Exception):
    """A CI-side refusal (not a device error: not in the 3DS error table)."""

    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


FULLTEST = re.compile(r"^v0\.0\.0-fulltest\.(\d+)$")   # the same, but a REAL arm64 build with the strict source bundle (test key, release-test environment, ch-citest)
GATETEST = re.compile(r"^v0\.0\.0-gatetest\.(\d+)$")   # approval-gate test: runs against the `release` environment with fixture files; its sign step refuses to sign
REPO_TRUST = os.path.join("stage", "overlay", "etc", "eternalos", "ota-pubkeys")


def build_number(major, minor, patch, beta=None):
    """Monotonic OTA `build` from a version: a beta of X.Y.Z is below its stable, and every X.Y.Z is below the next patch.
    0.1.0-beta.1 = 100001, 0.1.0 = 100999. Above the rc builds (100 + n) the beta channel serves today."""
    if minor > 99 or patch > 99 or (beta is not None and not 1 <= beta <= 998):
        raise CiError("bad_tag", "minor and patch must be below 100 and a beta number 1..998")
    return major * 10_000_000 + minor * 100_000 + patch * 1000 + (999 if beta is None else beta)


def plan(tag, allow_citest=False):
    """tag -> what the pipeline does. kind 'ignore' for any other tag (the workflow then skips every job)."""
    if m := STABLE.match(tag):
        a = tuple(int(x) for x in m.groups())
        return {"kind": "stable", "version": tag[1:], "build": build_number(*a), "channel": "stable", "channel_tag": "ch-stable", "prerelease": "false",
                "environment": "release", "strict": "1", "mode": "full", "title": f"EternalOS {tag[1:]}"}
    if m := BETA.match(tag):
        a = tuple(int(x) for x in m.groups())
        return {"kind": "beta", "version": tag[1:], "build": build_number(*a[:3], a[3]), "channel": "beta", "channel_tag": "ch-beta", "prerelease": "true",
                "environment": "release", "strict": "1", "mode": "full", "title": f"EternalOS {tag[1:]}"}
    if allow_citest and (m := CITEST.match(tag)):
        return {"kind": "citest", "version": tag[1:], "build": int(m.group(1)), "channel": "beta", "channel_tag": "ch-citest", "prerelease": "true",
                "environment": "release-test", "strict": "0", "mode": "fixture", "title": f"Test {tag[1:]}"}
    if allow_citest and (m := FULLTEST.match(tag)):
        return {"kind": "citest", "version": tag[1:], "build": int(m.group(1)), "channel": "beta", "channel_tag": "ch-citest", "prerelease": "true",
                "environment": "release-test", "strict": "1", "mode": "full", "title": f"Full test {tag[1:]}"}
    if allow_citest and (m := GATETEST.match(tag)):
        return {"kind": "gatetest", "version": tag[1:], "build": int(m.group(1)), "channel": "beta", "channel_tag": "ch-gatetest", "prerelease": "true",
                "environment": "release", "strict": "0", "mode": "fixture", "title": f"Gate test {tag[1:]}"}
    return {"kind": "ignore"}


RC = re.compile(r"^\d+\.\d+\.\d+-rc(\d+)$")   # tools/rc-build.sh local release candidates: build = RC_BUILD_BASE + rc number


def release_build(version, rc_base=100):
    """The OTA `build` a release version is published with: plan()'s number for a tag, rc_base + N for a local rcN (tools/rc-build.sh publish).
    The card stamps the same number into its own ota-release.json (B1), so it never offers its own release as an update. Anything else is refused."""
    if m := RC.match(version):
        return rc_base + int(m.group(1))
    p = plan("v" + version, allow_citest=True)
    if p["kind"] == "ignore" or p["version"] != version:
        raise CiError("bad_version", f"'{version}' is not a release version (0.1.0, 0.1.0-beta.N, 0.1.0-rcN)")
    return p["build"]


def release_file(version, rc_base=100):
    """The card's /etc/eternalos/ota-release.json for this release."""
    return {"version": version, "build": release_build(version, rc_base)}


def on_main(repo_dir, sha):
    """'yes' if sha is in origin/main of the checkout at repo_dir, 'no' if the checkout has it but main does not, 'unknown' if the checkout lacks it
    or has no origin/main. Each commit is checked in its OWN repo's checkout (staging: the tag lives in the workflow repo, the source elsewhere)."""
    import subprocess
    def git(*a):
        return subprocess.run(["git", "-C", repo_dir, *a], capture_output=True).returncode
    if git("rev-parse", "--verify", "-q", "refs/remotes/origin/main") != 0 or git("cat-file", "-e", sha + "^{commit}") != 0:
        return "unknown"
    return "yes" if git("merge-base", "--is-ancestor", sha, "origin/main") == 0 else "no"


def approval_summary(tag, tag_sha, source_sha, tag_on_main, source_on_main):
    """Markdown lines for the plan job's step summary (SR-14): which commits the reviewer approves signing, and whether each is on main.
    *_on_main is 'yes', 'no' or 'unknown'; anything but 'yes' puts the warning on the first line."""
    lines = []
    if "yes" != tag_on_main or "yes" != source_on_main:
        lines += ["**NOT on main: do not approve**", ""]
    lines += ["### Commit to approve",
              f"tag `{tag}`",
              f"tag commit: `{tag_sha}` (on main: {tag_on_main})",
              f"source commit (SOURCE_REF): `{source_sha}` (on main: {source_on_main})"]
    return lines


def trusted_keys(repo_root):
    with open(os.path.join(repo_root, REPO_TRUST)) as f:
        return mf.load_pubkeys(f.read())


def check_manifest(raw, want):
    """The unsigned manifest the build job produced must say exactly what the plan says, and name its blobs only by bare file name
    (relative to the manifest: the channel release they are published in)."""
    m = json.loads(raw)
    for k in ("channel", "version", "build"):
        if m.get(k) != want[k]:
            raise CiError("manifest_mismatch", f"{k}: {m.get(k)!r} != {want[k]!r}")
    if "expires" not in m:
        raise CiError("manifest_mismatch", "no expires (SR-13: every published manifest carries a signed expiry)")
    pieces = [m["system"], *m["boot"].values()]
    for p in pieces:
        name = p["url"]
        if not re.match(r"^[0-9a-f]{64}\.(img|boot)$", name) or name.split(".")[0] != p["sha256"]:
            raise CiError("manifest_mismatch", f"url {p['url']}")
    return m


def sign(manifest_path, seed, kind, repo_root):
    """Sign the manifest in place (writes <manifest>.sig) and verify it with the repo's trust file. The key and the kind must agree: a citest
    run signs only with the TEST key and refuses any key the image trusts; every other run signs only with a key the image trusts.
    Returns the public key (hex), never the seed."""
    if kind == "gatetest":
        raise CiError("gate_test", "an approval-gate test run never signs, whoever approves it")
    pub = ed25519.public_key(seed)
    real = trusted_keys(repo_root)
    if kind == "citest":
        if pub != TEST_PUBLIC:
            raise CiError("wrong_key", "a test run signs with the test key only")
    elif pub not in real or pub == TEST_PUBLIC:
        raise CiError("wrong_key", "the signing key is not in the image's trust file (stage/overlay/etc/eternalos/ota-pubkeys)")
    from . import github
    github.sign_manifest(manifest_path, seed)
    with open(manifest_path, "rb") as f, open(manifest_path + ".sig") as g:
        mf.verify_signature(f.read(), g.read().strip(), [pub])
    return pub.hex()
