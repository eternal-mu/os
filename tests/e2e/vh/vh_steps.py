"""The pure logic of the virtual-handheld run, kept apart so tests/unit/test_vh_*.py can run it without a VM, a browser or a card."""
import json
import os
import re

# Names that exist only in the harness. None may appear in the public site build, in the OS code or in the release image: a test hook that shipped would be
# a hole. (The fake files' marker text is allowed on the fake card's volume only.) tests/unit/test_vh_guard.py checks the repo; the run checks the build and the image.
FORBIDDEN_IN_PUBLIC = (b"__vhFs", b"__vhShowDirectoryPicker", b"__vhDecline", b"__vhPickerCalls", b"VH_TEST_KEY", b"ETERNALOS-VIRTUAL-HANDHELD")


def parse_card_ref(ref):
    """'v0.0.0-fulltest.14' -> ('tag', ...); a path to a .img.xz (or anything with a slash or .xz) -> ('path', ...). Anything else is refused."""
    if not ref or not isinstance(ref, str):
        raise ValueError("no card given")
    if ref.endswith(".xz") or "/" in ref or ref.startswith((".", "~")):
        return "path", os.path.expanduser(ref)
    if re.fullmatch(r"v?\d+\.\d+\.\d+([-.][0-9A-Za-z.]+)?", ref):
        return "tag", ref if ref.startswith("v") else "v" + ref
    raise ValueError(f"not a release tag or a path: {ref!r}")


def scan_forbidden(root, names=FORBIDDEN_IN_PUBLIC, exts=(".html", ".js", ".mjs", ".css", ".json", ".txt", ".map", ".astro", ".ts", ".py", ".sh")):
    """Files under root (text-like ones) that contain any forbidden name. Returns relative paths."""
    hits = []
    for d, _, fs in os.walk(root):
        for f in fs:
            if f.endswith(exts) or "." not in f:
                p = os.path.join(d, f)
                try:
                    with open(p, "rb") as h:
                        data = h.read()
                except OSError:
                    continue
                if any(n in data for n in names):
                    hits.append(os.path.relpath(p, root))
    return sorted(hits)


def find_pin(root):
    """(repo, tag, file, sha256) the built install page points at, read from its HTML (the download link and the checksum line)."""
    page = os.path.join(root, "os", "install", "index.html")
    html = open(page, encoding="utf-8").read()
    m = re.search(r"https://github\.com/([\w.-]+/[\w.-]+)/releases/download/([^/\"]+)/([^\"?#]+\.img\.xz)", html)
    s = re.search(r'id="image-sha"[^>]*>\s*([0-9a-f]{64})', html)
    if not m or not s:
        raise ValueError("no card download link or checksum in " + page)
    return m.group(1), m.group(2), m.group(3), s.group(1)


def rewrite_pin(root, repo, tag, file, sha):
    """Point every mention of the pinned card in a scratch copy of the built site at (tag, file, sha). Returns (the download URL, whether anything moved)."""
    old_repo, old_tag, old_file, old_sha = find_pin(root)
    url = f"https://github.com/{repo}/releases/download/{tag}/{file}"
    changed = (old_repo, old_tag, old_file, old_sha) != (repo, tag, file, sha)
    if changed:
        for d, _, fs in os.walk(root):
            for f in fs:
                if f.endswith((".html", ".js", ".json", ".txt")):
                    p = os.path.join(d, f)
                    try:
                        t = open(p, encoding="utf-8").read()
                    except (OSError, UnicodeDecodeError):
                        continue
                    n = t.replace(f"{old_repo}/releases/download/{old_tag}/{old_file}", f"{repo}/releases/download/{tag}/{file}").replace(old_sha, sha)
                    if n != t:
                        open(p, "w", encoding="utf-8").write(n)
    return url, changed


def expected_card_paths(manifest, homes):
    """{sha256: 'system/...'} for the system files Connect must write, by the card layout (docs/firstboot.md): the DS pair is shared by DS and DSi."""
    out = {}
    for h in homes:
        for f in manifest["homes"].get(h, []):
            rel = f["path"]                        # '<home>/<file as the user's folder has it>'
            out[f["sha256"]] = "system/" + rel
    return out


def home_enabled(homes_reply, home):
    """From sysbridge `homes.status`: is `home` enabled (its files complete)?"""
    for h in (homes_reply or {}).get("homes", []):
        if h.get("id") == home:
            return bool(h.get("enabled"))
    return False
