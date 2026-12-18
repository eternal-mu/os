"""DSi mode runs melonDS on EternalOS' working copy of the user's NAND, never on the user's file (docs/ds-dsi-applets.md, section 1).

prepare("dsi", ...) makes sure <storage>/eternalos/state/dsi/nand.bin exists and holds our DSi Menu tiles (modes.json "tiles": the Settings
applet, the Games cart), using tools/dsi-import. Rules:
  - the copy is made from <storage>/eternalos/system/dsi/nand.bin on first use, or again when that file changed since (the user replaced
    their NAND): its size and mtime are recorded at copy time, so a board with no RTC (clock behind the file's mtime) cannot loop; with no
    record yet, a copy older than the file by mtime counts as stale. The old copy is kept once as nand.bin.prev. The user's file is only ever read.
  - a tile is imported once: state/dsi/eternalos-import.json records the SHA-1 of each tile's source .nds that is in the copy. A tile whose
    .nds is not installed is skipped; an importer failure is logged and retried at the next start (the copy is still usable).
  - no user NAND (or an empty one) is refused before anything is written: DSi is off then, as homes.status says.
No Nintendo file, name or byte lives here."""
import hashlib, json, os, shutil, subprocess, sys
import modelib

MIN_NAND = 0x10EE00 + 0x100000     # anything smaller is not a DSi NAND image (same bound as tools/dsi_import.py)


class WorkcopyError(Exception):
    pass


def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def subprocess_run(argv):
    r = subprocess.run(argv, capture_output=True, text=True)
    return r.returncode, (r.stderr or r.stdout).strip()


def _importer_argv(modes, storage, *args):
    mel = modes.get("melonds", {}).get("binary", "melonDS")
    return [sys.executable, modes.get("dsi_import", "/opt/eternalos/tools/dsi_import.py"), "--root", f"{storage}/eternalos", "--melonds", mel, *args]


def _stamp_path(work): return os.path.join(os.path.dirname(work), "eternalos-import.json")


def _read_stamp(work):
    try:
        with open(_stamp_path(work)) as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def _write_stamp(work, d):
    p = _stamp_path(work); tmp = p + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, sort_keys=True)
    os.replace(tmp, p)


def _copy(user, work):
    os.makedirs(os.path.dirname(work), exist_ok=True)
    tmp = work + ".tmp"
    try:
        shutil.copyfile(user, tmp)
        if os.path.exists(work): os.replace(work, work + ".prev")
        os.replace(tmp, work)
    except OSError as e:
        try: os.remove(tmp)
        except OSError: pass
        raise WorkcopyError(f"could not make the DSi NAND working copy: {e}")


def prepare_firmware(mode, modes, storage, m=None):
    """DS/DSi/TWiLight: the firmware copy melonDS runs on and writes back to (the guest's settings screen, Internet settings; modes.json "fwcopy").
    Made from the user's firmware on first use, or again when that file changed (size and mtime recorded, as for the NAND). -> path, or None."""
    m = m if m is not None else modes["modes"].get(mode, {})   # `m`: another backend's entry for the same files (dsperatehome.mode_def)
    work = modelib.fwcopy_path(storage, m)
    if not work: return None
    user = modelib.file_path(storage, m, "firmware")
    if not os.path.isfile(user) or os.path.getsize(user) == 0: raise WorkcopyError(f"no firmware at {user}: {mode} stays off")
    if os.path.realpath(work) == os.path.realpath(user): raise WorkcopyError("the firmware work copy is the user's own file: refusing to run on it")
    ust = os.stat(user); sig = [ust.st_size, ust.st_mtime_ns]
    stamp_p = work + ".json"
    try:
        with open(stamp_p) as f: old = json.load(f).get("user")
    except (OSError, ValueError, AttributeError): old = None
    if not os.path.isfile(work) or old != sig:
        _copy(user, work)
        tmp = stamp_p + ".tmp"
        with open(tmp, "w") as f: json.dump({"user": sig}, f)
        os.replace(tmp, stamp_p)
    return work


def prepare(mode, modes, storage, run=subprocess_run, log=print, m=None):
    """-> {"path": working copy or None, "ran": [codes imported now], "copied": bool}. Raises WorkcopyError (nothing written) when the user's NAND is missing/empty."""
    m = m if m is not None else modes["modes"].get(mode, {})   # `m`: DSperate's own copy (dsperatehome.mode_def): same files, its own folder, no tiles
    work = modelib.workcopy_path(storage, m)
    if not work: return {"path": None, "ran": [], "copied": False}
    user = modelib.file_path(storage, m, "nand")
    try: usize = os.path.getsize(user) if os.path.isfile(user) else 0
    except OSError: usize = 0
    if usize < MIN_NAND: raise WorkcopyError(f"no DSi NAND at {user} (or it is empty): DSi mode stays off")
    if os.path.realpath(work) == os.path.realpath(user): raise WorkcopyError("the DSi working copy is the user's own NAND: refusing to run on it")
    copied = False; ust = os.stat(user); sig = [ust.st_size, ust.st_mtime_ns]
    stamp = _read_stamp(work) if os.path.isfile(work) else {}
    stale = stamp["user"] != sig if "user" in stamp else os.path.isfile(work) and os.stat(work).st_mtime < ust.st_mtime
    if not os.path.isfile(work) or os.path.getsize(work) < MIN_NAND or stale:
        _copy(user, work); copied = True; stamp = {}        # the tiles went with the old copy
    if stamp.get("user") != sig: stamp["user"] = sig; _write_stamp(work, stamp)
    ran = []
    for t in m.get("tiles", []):
        nds = f"{modes.get('applets', '/usr/share/eternalos/applets')}/{t['nds']}"
        if not os.path.isfile(nds): continue
        digest = _sha1(nds)
        if stamp.get(t["code"]) == digest: continue
        rc, out = run(_importer_argv(modes, storage, "add", nds, "--code", t["code"], "--name", t["name"]))
        if rc != 0: log(f"eternalos-mode: DSi tile {t['code']} not imported ({out}); retrying at the next start"); continue
        stamp[t["code"]] = digest; ran.append(t["code"]); _write_stamp(work, stamp)
    return {"path": work, "ran": ran, "copied": copied}
