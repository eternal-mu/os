"""TWiLight Menu++ as a home (modes.json "twilight"): the SD it runs from, the games it sees, and the saves bridge.

TWiLight Menu++ ships unmodified from upstream (GPL-3.0, read-only in the image at `pack`). It wants a DSi SD card, so melonDS gets
one: a FAT image built from the folder `<work>/sd` when melonDS starts and written back into it when melonDS stops (`DSi.SD.FolderSync`).
`prepare()` fills that folder while melonDS is stopped:
  * the pack (BOOT.NDS, _nds/): copied once per pack version, then left alone, so TWiLight's own settings and caches survive;
  * `_nds/TWiLightMenu/settings.ini`: the keys EternalOS owns are forced (games folder, save location next to the game), the rest is
    TWiLight's own and the user's; a first start is seeded so the language/region wizard does not stop it;
  * the games: one symlink per game in roms/nds -> the card's games/ds and games/dsi folders. Never a copy. The card's exFAT cannot hold
    links, so `work` lives on the data partition (modes.json `work`);
  * the saves: TWiLight (nds-bootstrap) keeps `<game>.sav` next to the game; EternalOS keeps one save file per game under saves/ds|dsi
    (what direct boot writes). `sync_saves()` is the bridge, run before melonDS starts and after it stops.
No Nintendo file or byte lives here."""
import hashlib, json, os, re, shutil

GAME_EXTS = {"ds": (".nds", ".srl"), "dsi": (".dsi", ".nds", ".srl")}
ROM_DIR = "roms/nds"
MARK = ".eternalos-twilight.json"      # in <work>: {pack: version, links: {name: source}, saves: {name: sha256 last synced}}
FORCED = {"SRLOADER": {"ROM_FOLDER": "sd:/roms/nds/", "INITIAL_ROM_FOLDER": "sd:/roms/nds/", "SAVE_LOCATION": "1"}}  # 1 = next to the game
SEED = {"SRLOADER": {"LANGUAGE_SET": "1", "REGION_SET": "1", "LANGUAGE": "-1", "SYS_REGION": "-1", "SHOW_DIRECTORIES": "0"}}  # only when absent
SAFE_NAME = re.compile(r"^[^/\\\x00-\x1f]{1,200}$")


class TwilightError(Exception):
    pass


def cfg(modes):
    return modes["modes"]["twilight"]["twilight"]


def work_dir(modes): return os.environ.get("ETERNALOS_TWILIGHT_WORK") or cfg(modes)["work"]
def sd_dir(modes): return os.path.join(work_dir(modes), "sd")
def image_path(modes): return os.path.join(work_dir(modes), "sd.bin")
def boot_path(modes): return os.path.join(sd_dir(modes), "BOOT.NDS")


def _sha(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    except OSError: return None
    return h.hexdigest()


def _plain(path):
    """A regular file that is not a symlink (a save is only ever read or written as one)."""
    return os.path.isfile(path) and not os.path.islink(path)


def _atomic_copy(src, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".tmp"
    try:
        shutil.copyfile(src, tmp)
        with open(tmp, "rb") as f: os.fsync(f.fileno())
        os.replace(tmp, dst)
    except BaseException:       # a full card: do not leave the half copy eating what space is left
        try: os.unlink(tmp)
        except OSError: pass
        raise


def load_mark(work):
    try:
        with open(os.path.join(work, MARK)) as f: d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError): return {}


def save_mark(work, d):
    os.makedirs(work, exist_ok=True)
    p = os.path.join(work, MARK); tmp = p + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, sort_keys=True)
    os.replace(tmp, p)


# ---- settings.ini (TWiLight's own format: [SECTION] / KEY = value) ----
def parse_ini(text):
    sec, out = None, {}
    for ln in text.splitlines():
        t = ln.strip()
        m = re.fullmatch(r"\[(.+)\]", t)
        if m: sec = m[1]; out.setdefault(sec, {})
        elif sec is not None and "=" in t and not t.startswith((";", "#")):
            k, v = t.split("=", 1); out[sec][k.strip()] = v.strip()
    return out


def edit_ini(text, forced, seed=None):
    """-> text with every `forced` key set and every `seed` key added when absent; other lines (and their order) stay as they are."""
    lines, have, cur = text.splitlines(), parse_ini(text), None
    def want(sec, k):
        if k in (forced.get(sec) or {}): return forced[sec][k]
        return None
    out = []
    for ln in lines:
        m = re.fullmatch(r"\[(.+)\]", ln.strip())
        if m: cur = m[1]
        elif cur is not None and "=" in ln:
            k = ln.split("=", 1)[0].strip(); w = want(cur, k)
            if w is not None: ln = f"{k} = {w}"
        out.append(ln)
    text = "\n".join(out) + ("\n" if out else "")
    add = {}
    for src, force in ((forced, True), (seed or {}, False)):
        for sec, kv in src.items():
            for k, v in kv.items():
                if k not in (have.get(sec) or {}) and k not in add.setdefault(sec, {}): add[sec][k] = v
    for sec, kv in add.items():
        if not kv: continue
        if sec in have:
            i = next(n for n, ln in enumerate(text.splitlines(True)) if ln.strip() == f"[{sec}]")
            ls = text.splitlines(True)
            ls[i + 1:i + 1] = [f"{k} = {v}\n" for k, v in kv.items()]
            text = "".join(ls)
        else: text += ("\n" if text else "") + f"[{sec}]\n" + "".join(f"{k} = {v}\n" for k, v in kv.items())
    return text


# ---- the pack ----
def pack_version(pack):
    try:
        with open(os.path.join(pack, "version.txt")) as f: return f.read().strip()
    except OSError: return ""


def install_pack(modes, log=print):
    """Copy BOOT.NDS and _nds/ from the image into <work>/sd when the pack version changed (or the copy is damaged). -> True if copied."""
    pack, sd, work = cfg(modes)["pack"], sd_dir(modes), work_dir(modes)
    if not os.path.isfile(os.path.join(pack, "BOOT.NDS")): raise TwilightError("TWiLight Menu++ is not in this image")
    mark = load_mark(work); ver = pack_version(pack) or "unknown"
    ok = os.path.isfile(os.path.join(sd, "BOOT.NDS")) and os.path.isfile(os.path.join(sd, "_nds/TWiLightMenu/main.srldr"))
    if ok and mark.get("pack") == ver: return False
    os.makedirs(sd, exist_ok=True)
    shutil.copyfile(os.path.join(pack, "BOOT.NDS"), os.path.join(sd, "BOOT.NDS"))
    shutil.copytree(os.path.join(pack, "_nds"), os.path.join(sd, "_nds"), dirs_exist_ok=True, symlinks=False)   # settings.ini is not in the pack: never overwritten
    for d in ("roms/nds", "roms/dsi", "roms/gba"): os.makedirs(os.path.join(sd, d), exist_ok=True)
    mark["pack"] = ver; save_mark(work, mark); log(f"twilight: installed pack {ver}")
    return True


def write_settings(modes):
    p = os.path.join(sd_dir(modes), "_nds/TWiLightMenu/settings.ini")
    try:
        with open(p) as f: text = f.read()
    except OSError: text = ""
    new = edit_ini(text, FORCED, SEED)
    if new != text:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as f: f.write(new)


# ---- the games ----
def scan_games(storage, modes):
    """-> [(link name, source path, system)] for every game file of the card's games/ds and games/dsi, flattened; a name taken twice gets
    the first 8 hex digits of its source path's hash before the extension. Symlinks in the games folders are ignored."""
    out, used = [], set()
    for system, rel in cfg(modes)["games"].items():
        root = os.path.join(storage, rel)
        for d, dirs, files in os.walk(root, followlinks=False):
            dirs[:] = sorted(x for x in dirs if not x.startswith(".") and not os.path.islink(os.path.join(d, x)))
            for f in sorted(files):
                p = os.path.join(d, f)
                if f.startswith(".") or not f.lower().endswith(GAME_EXTS[system]) or os.path.islink(p) or not SAFE_NAME.match(f): continue
                name = f
                if name.lower() in used:
                    stem, ext = os.path.splitext(f); name = f"{stem}-{hashlib.sha1(p.encode()).hexdigest()[:8]}{ext}"
                used.add(name.lower()); out.append((name, p, system))
    return out


def link_games(storage, modes):
    """Make roms/nds hold exactly one symlink per game, and remove the links an earlier start made that are gone. Only symlinks recorded in
    the marker are ever removed, so a file TWiLight or the user put in roms/nds is never touched. -> the scan_games list."""
    rom = os.path.join(sd_dir(modes), ROM_DIR); work = work_dir(modes)
    os.makedirs(rom, exist_ok=True)
    mark = load_mark(work); old = mark.get("links") or {}; games = scan_games(storage, modes); want = {n: p for n, p, _ in games}
    for n in old:
        p = os.path.join(rom, n)
        if n not in want and os.path.islink(p): os.remove(p)
    for n, src in want.items():
        p = os.path.join(rom, n)
        if os.path.islink(p):
            if os.readlink(p) == src: continue
            os.remove(p)
        elif os.path.lexists(p): continue            # a real file of that name (TWiLight's or the user's): not ours
        os.symlink(src, p)
    mark["links"] = want; mark["systems"] = {n: s for n, _, s in games}; save_mark(work, mark)
    return games


# ---- the saves bridge ----
def _canon(storage, modes, name, system):
    return os.path.join(storage, cfg(modes)["saves"][system], os.path.splitext(name)[0] + ".sav")


def sync_saves(storage, modes, log=print):
    """Two-way, per game, by content hash against what the last sync saw. Only `<stem>.sav` of a linked game is touched, never a game.
      same bytes                     nothing
      only TWiLight's file changed   copied to the per-game save (a new save too)
      only the per-game save changed copied to TWiLight's
      both changed                   the per-game save wins; TWiLight's is kept beside it as `<stem>.sav.twilight`
    -> {name: "to_canon"|"to_twilight"|"conflict"}"""
    work, rom = work_dir(modes), os.path.join(sd_dir(modes), ROM_DIR)
    mark = load_mark(work); base = mark.get("saves") or {}; systems = mark.get("systems") or {}; done = {}
    for name, system in sorted(systems.items()):
        if system not in cfg(modes)["saves"]: continue
        c, w = _canon(storage, modes, name, system), os.path.join(rom, os.path.splitext(name)[0] + ".sav")
        cs = _sha(c) if _plain(c) else None; ws = _sha(w) if _plain(w) else None; b = base.get(name)
        if cs == ws:
            if cs: base[name] = cs
            continue
        try:
            if ws is not None and ws != b and (cs is None or cs == b):
                _atomic_copy(w, c); base[name] = ws; done[name] = "to_canon"
            elif cs is not None and cs != b and (ws is None or ws == b):
                _atomic_copy(c, w); base[name] = cs; done[name] = "to_twilight"
            elif cs is not None and ws is not None:
                _atomic_copy(w, c + ".twilight"); _atomic_copy(c, w); base[name] = cs; done[name] = "conflict"
                log(f"twilight: both saves of {name} changed; yours is kept, TWiLight's is {os.path.basename(c)}.twilight")
        except OSError as e:
            log(f"twilight: save of {name} not synced: {e}")
    mark["saves"] = base; save_mark(work, mark)
    return done


def prepare(storage, modes, log=print):
    """Everything TWiLight needs on disk, while melonDS is stopped. -> {"boot": BOOT.NDS path, "games": n}. Raises TwilightError."""
    try:
        install_pack(modes, log); write_settings(modes)
        sync_saves(storage, modes, log)            # a crash or a kill left TWiLight's saves in the folder: bring them home first
        games = link_games(storage, modes)
        sync_saves(storage, modes, log)            # and give TWiLight the per-game saves of the games it is about to list
        try: os.remove(image_path(modes))          # the image is a cache of the folder: rebuilt, never kept (it would hold a second copy of every game)
        except OSError: pass
    except OSError as e:
        raise TwilightError(f"TWiLight Menu++ could not be prepared: {e}")
    return {"boot": boot_path(modes), "games": len(games)}


def finish(storage, modes, log=print):
    """melonDS has stopped and written its image back into the folder: bring the saves home, drop the image."""
    try:
        done = sync_saves(storage, modes, log)
        try: os.remove(image_path(modes))
        except OSError: pass
        return done
    except OSError as e:
        log(f"twilight: finish: {e}"); return {}
