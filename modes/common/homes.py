"""Which homes (3DS, DS, DSi, TWiLight Menu++) are on. The one place that knows it (docs/sysbridge-api.md, `homes.status`).

The file list per home is `files` in modes/modes.json: no second copy anywhere. A home is enabled when every one of its files is on the
card as a plain file of a plausible size. No home is required on its own: setup needs at least one enabled home (`ready`), and a home
without its files is simply off until they arrive. DSi shares the DS BIOS paths, so a missing DS BIOS turns both off. TWiLight Menu++ needs the DSi files too, plus its own pack, which ships
in the image (`image_files`: absolute paths, plain files). Never raises: an empty, absent or unreadable dir is a disabled home."""
import json, os

MIB = 1024 * 1024
# Size rules per file role (a plausibility check, not a hash). (home, role) first, then role.
SIZES = {("ds", "firmware"): [131072, 262144, 524288], ("dsi", "firmware"): [131072, 262144], ("twilight", "firmware"): [131072, 262144],
         "bios9": [4096], "bios7": [16384], "bios9i": [65536], "bios7i": [65536]}
RANGES = {"nand": (128 * MIB, 512 * MIB), "launcher": (64 * 1024, 8 * MIB), "updater": (1 * MIB, 256 * MIB)}
DEVICE_PROFILE = "/etc/eternalos/device.json"    # $ETERNALOS_DEVICE_PROFILE overrides it (tests, a host that is not the image)
# Other Menu system titles (title ids are 00050010 + these) per region: (the menu, its version data title). Other's 157-9999 is a missing version data title.
OTHER_REGIONS = {"US": ("10040100", "10041100"), "EU": ("10040200", "10041200"), "JP": ("10040000", "10041000")}
MODES_JSON = ("/opt/eternalos/modes/modes.json", os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "modes.json"))


def _clean(doc):
    """doc if it has the shape the rest of this file reads (modes: {id: {files/image_files: {role: str path}}}), else None. Entries that are
    not objects, and file maps that are not str -> str, are dropped: a wrong-shape file is a missing file, never an exception."""
    if not isinstance(doc, dict) or not isinstance(doc.get("modes"), dict): return None
    out = dict(doc); out["modes"] = {}
    for hid, m in doc["modes"].items():
        if not isinstance(m, dict): continue
        m = dict(m)
        for k in ("files", "image_files"):
            v = m.get(k)
            if v is not None: m[k] = {r: p for r, p in v.items() if isinstance(r, str) and isinstance(p, str)} if isinstance(v, dict) else {}
        out["modes"][hid] = m
    return out


def capabilities(path=None):
    """The hardware capabilities the device profile lists (`capabilities`: [str]); an unreadable or odd profile has none. A home with `requires`
    in modes.json is gated by them (the Other home needs `other-home`: an x86-64 board with Vulkan, so the RG DS never lists it)."""
    for p in ([path] if path else [os.environ.get("ETERNALOS_DEVICE_PROFILE") or DEVICE_PROFILE]):
        try:
            with open(p) as f: c = json.load(f).get("capabilities")
        except (OSError, ValueError, AttributeError): continue
        if isinstance(c, list): return {x for x in c if isinstance(x, str)}
    return set()


def lacks(m, caps):
    """The capabilities `m` (a modes.json entry) requires that `caps` does not have; [] for a home with no `requires`."""
    req = m.get("requires") if isinstance(m, dict) else None
    return [r for r in req if r not in caps] if isinstance(req, list) else []


def _dir(root, rel):
    """Directory under root with no symlink at any level, else None."""
    p = root
    for part in rel.split("/"):
        p = os.path.join(p, part)
        if os.path.islink(p): return None
    return p if os.path.isdir(p) else None


def other_menu(mlc, prefer=None):
    """({region, title_id, data_id}, []) for the first region (prefer, then US, EU, JP) whose Other Menu and version data title are both in `mlc`
    (a Other mlc01: sys/title/00050010/<id>/code|content), else (None, [role]): `other_version_data` when a menu is there without its data title
    (what the guest would stop on with 157-9999), else `other_menu`. Symlinks are never followed; the files themselves are never read."""
    order = ([prefer] if prefer in OTHER_REGIONS else []) + [r for r in OTHER_REGIONS if r != prefer]
    sysd = _dir(mlc, "sys/title/00050010") if isinstance(mlc, str) and mlc else None
    seen_menu = False
    for r in order:
        menu, ver = OTHER_REGIONS[r]
        if not sysd: break
        md, vd = _dir(sysd, menu + "/code"), _dir(sysd, ver + "/code")
        if not md or _plain(md, "app.xml") is None: continue
        seen_menu = True
        if vd and _dir(sysd, ver + "/content"): return {"region": r, "title_id": "00050010" + menu, "data_id": "00050010" + ver}, []
    return None, ["other_version_data" if seen_menu else "other_menu"]


def load_modes(path=None):
    for p in ([path] if path else MODES_JSON):
        try:
            with open(p) as f: doc = _clean(json.load(f))
        except (OSError, ValueError): continue
        if doc is not None: return doc
    return {"modes": {"3ds": {"label": "3DS"}}}


def _plain(root, rel):
    """Regular file under root, or None. Symlinks at any level are never followed: a card can hold anything."""
    if not isinstance(root, str) or not root: return None
    p = root
    for part in rel.split("/"):
        p = os.path.join(p, part)
        if os.path.islink(p): return None
    try: return p if os.path.isfile(p) else None
    except OSError: return None


def role_ok(home, role, rel, roots):
    for r in roots:
        p = _plain(r, rel)
        if p is None: continue
        try: n = os.path.getsize(p)
        except OSError: continue
        if (home, role) in SIZES: ok = n in SIZES[(home, role)]
        elif role in SIZES: ok = n in SIZES[role]
        elif role in RANGES: ok = RANGES[role][0] <= n <= RANGES[role][1]
        else: ok = n > 0
        if ok: return True
    return False


def image_ok(path):
    """A file the image ships (absolute path, under $ETERNALOS_IMAGE_ROOT when set): a plain, non-empty file, no symlink below the root."""
    if not isinstance(path, str) or not path.startswith("/"): return False
    p = os.environ.get("ETERNALOS_IMAGE_ROOT") or "/"     # tests point this at a scratch tree
    for part in path.strip("/").split("/"):
        p = os.path.join(p, part)
        if os.path.islink(p): return False
    try: return os.path.isfile(p) and os.path.getsize(p) > 0
    except OSError: return False


def missing(home, modes, roots):
    """Roles of `home` (in modes.json order) whose file is absent or the wrong size. [] for a home with no `files`."""
    m = modes.get("modes", {}).get(home) or {}
    files = m.get("files") or {}
    if m.get("factory_root"): roots = list(roots) + [m["factory_root"]]   # a file the image ships (the Homebrew Launcher): the card's copy, when there is one, comes first
    out = [role for role, rel in files.items() if not role_ok(home, role, rel, roots)]
    if m.get("mlc"):       # the Other home: the user's own mlc01 holds the menu (roots are the card's system dirs; the first one with a complete menu counts)
        miss = None
        for r in roots:
            found, miss1 = other_menu((_dir(r, m["mlc"]) if isinstance(r, str) and r else None) or "")
            if found: miss = []; break
            miss = miss1 if miss is None or miss1 == ["other_version_data"] else miss
        out += miss if miss is not None else ["other_menu"]
    out += [role for role, p in (m.get("image_files") or {}).items() if not image_ok(p)]
    return out


def status(modes, roots, three_ds_missing=None, caps=None):
    """{ready, homes:[{id, label, enabled, missing:[role...]}]} for every home in modes.json order (3DS, DS, DSi, 3DS apps). `ready`: at least one
    home that needs the user's own files is enabled (`ready()`). `three_ds_missing`: the 3DS roles still missing (the 3DS set is checked by sysbridge/firstboot.py, not listed in
    modes.json); None = not checked, so 3DS counts as enabled."""
    roots = [r for r in (roots or []) if isinstance(r, str) and r]
    caps = capabilities() if caps is None else caps
    out = []
    for hid, m in (modes.get("modes") or {}).items():
        if m.get("game_only"):      # a mode that only runs one game (older consoles): not a home, never listed or enabled here
            continue
        if lacks(m, caps): continue    # this hardware cannot run it: never listed (the RG DS never shows the Other home)
        miss = list(three_ds_missing or []) if hid == "3ds" else missing(hid, modes, roots)
        out.append({"id": hid, "label": m.get("label", hid), "enabled": not miss, "missing": miss})
    return out


def ready(hs, modes):
    """At least one home that needs the user's own files is enabled. A `standalone` home (3DS apps: its launcher ships in the image) or an `optional` one (PSP) never counts: setup still asks for a real home."""
    standalone = {h for h, m in ((modes or {}).get("modes") or {}).items() if m.get("standalone") or m.get("optional")}   # an optional home (PSP) never makes setup ready either
    return any(h["enabled"] and h["id"] not in standalone for h in hs)


def summary(modes, roots, three_ds_missing=None, caps=None):
    hs = status(modes, roots, three_ds_missing, caps)
    return {"ready": ready(hs, modes), "homes": hs}


def first_enabled(modes, roots, three_ds_missing=None, caps=None):
    """The default/boot home: the first enabled one in modes.json order, or None when no home is complete."""
    for h in status(modes, roots, three_ds_missing, caps):
        if h["enabled"]: return h["id"]
    return None


def is_enabled(home, modes, roots, three_ds_missing=None, caps=None):
    return any(h["enabled"] for h in status(modes, roots, three_ds_missing, caps) if h["id"] == home)
