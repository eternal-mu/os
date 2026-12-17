"""DS and DSi hardcore achievements through RetroArch + the RetroAchievements-approved melonDS DS libretro core (docs/ra-hardcore.md option a).

Our patched melonDS is not an approved hardcore client, so while `ra.hardcore` is on and the user is signed in, a DS or DSi game that a launch names (the
Games cart's `mode.switch --game`, a forwarder) starts in RetroArch with the unmodified core instead. Everything else (the DS / DSi homes, TWiLight Menu++,
the settings applets, softcore play) stays on melonDS. RetroArch enforces hardcore itself; this module only (1) decides the engine, (2) writes the config
and core options from our settings, (3) stages the system files, (4) bridges the save file, (5) names the window, (6) says whether a hardcore session runs so
our own side paths stay shut. Pure functions plus atomic file writes: nothing here starts a process or talks to the network, and nothing logs a game name,
a path, a user name or a token."""
import hashlib, json, os, re, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path: sys.path.insert(0, HERE)
import modelib, retro

CORE_DIR = "melonDS DS"          # the core also looks for its files in <system>/melonDS DS/
CORE_NAMES = {"audio.interp": {"none": "disabled", "linear": "linear", "cosine": "cosine", "cubic": "cubic"},
              "mic": {"device": "microphone", "blow": "blow", "off": "silence"}}
# RetroArch hotkeys that touch states, cheats, speed down or the frontend: all unbound in a hardcore run (RetroArch refuses most itself in hardcore; unbinding
# keeps a held key from ever reaching it). Fast forward and pause stay.
NO_HOTKEYS = ("input_load_state", "input_save_state", "input_rewind", "input_slowmotion", "input_slowmotion_hold", "input_frame_advance", "input_cheat_toggle",
              "input_cheat_index_plus", "input_cheat_index_minus", "input_state_slot_increase", "input_state_slot_decrease")
DS_MODES = ("ds", "dsi")


# ---- 1. which emulator ----
def hardcore_wanted(settings, ra_dir):
    """(user, token) when this launch asks for hardcore and can have it: the flag is on, `ra.hardcore` is the boolean True, achievements are on and a usable
    sign-in is stored. None otherwise (softcore or off)."""
    if not modelib.RA_HARDCORE_ALLOWED or settings.get("ra.hardcore", False) is not True or settings.get("ra.enabled", True) is False: return None
    return retro.ra_account(ra_dir)


def _is_home_cart(mode, game, modes, applets_dir=None):
    """The settings applet and the Games cart: our own homes, read-only in the image, always melonDS."""
    if modelib.is_applet(game): return True
    names = {c for c in (m.get("cart") for m in modes["modes"].values()) if c}
    names |= {o["cart"] for o in (modes.get("origins") or {}).values() if isinstance(o, dict) and o.get("cart")}
    names |= {t["nds"] for m in modes["modes"].values() for t in m.get("tiles", [])}
    return os.path.basename(game) in names


def engine_for(mode, game, modes, settings, ra_dir, applets_dir=None):
    """The emulator a launch of `game` in `mode` runs on: the mode's own (modes.json "emulator"), except a DS or DSi game that is a real game (not a home, an
    applet, TWiLight's menu or the firmware menu) with hardcore wanted, which runs on "retroarch". DS-only games on a DSi console stay softcore: rcheevos decides
    that from the console type, nothing to do here."""
    m = modes["modes"][mode]
    if mode not in DS_MODES or m.get("emulator") != "melonds" or m.get("twilight") or not isinstance(game, str) or not game: return m["emulator"]
    if not any(game.lower().endswith(e) for e in m.get("games", [])) or _is_home_cart(mode, game, modes, applets_dir): return m["emulator"]
    return "retroarch" if hardcore_wanted(settings, ra_dir) else m["emulator"]


# ---- 2. configs ----
def _opt_b(v): return "true" if v else "false"


def build_cfg(settings, mode, storage, game, modes, profile=None, ra_dir=None, system_dir=None, stage_dir=None, run=None, sysfs="/sys/class/input", xdg_config_home=None):
    """The retroarch.cfg values of one hardcore DS or DSi launch. Raises modelib.SwitchError when the sign-in is gone (never starts a hardcore session without one)."""
    eternalos = f"{storage}/eternalos"
    acct = hardcore_wanted(settings, ra_dir or f"{eternalos}/ra")
    if not acct: raise modelib.SwitchError("hardcore needs a RetroAchievements sign-in")
    ra = modes["retroarch"]
    run = run or "/run/eternalos"
    both_fill = settings.get("screen.top.mode", "fit") == "fill" and settings.get("screen.bottom.mode", "fit") == "fill"   # one window: Fill only when both are
    integer = settings.get("screen.integer", False) is True and not both_fill
    c = retro.base_cfg(settings, modes, storage, run, system_dir, profile, sysfs)
    c.update({
        "video_scale_integer": _opt_b(integer), "aspect_ratio_index": str(ra["aspect"]["fill" if both_fill else "fit"]), "video_smooth": _opt_b(settings.get("gfx.filter", "nearest") == "smooth"),
        "video_shader_enable": "false",
        # saves: the staged folder (save_in/save_out bridge it to the one canonical .sav per game); states: RetroArch refuses loading in hardcore, and the DSi core has none
        "savefile_directory": stage_dir or f"{run}/ra-saves", "savestate_directory": f"{run}/ra-states",
        "savestate_auto_save": "false", "savestate_auto_load": "false",
        # RetroArch's own on-screen messages (the hardcore notice, challenge indicators, unlocks) are the visible hardcore state; the core's options are found here
        "video_font_enable": "true", "rgui_config_directory": f"{xdg_config_home or run + '/xdg'}/retroarch/config",
        "cheevos_enable": "true", "cheevos_hardcore_mode_enable": "true", "cheevos_leaderboards_enable": "true", "cheevos_richpresence_enable": "true",
        "cheevos_username": acct[0], "cheevos_token": acct[1],
    })
    for k in NO_HOTKEYS: c[k] = "nul"
    return c


def core_options(mode, modes, settings, wide=False):
    """The melonDS DS core's options (<config>/retroarch/config/melonDS DS/melonDS DS.opt). The BIOS, firmware and NAND files are found by name in the staged
    system folder (stage_system), so no path options are written."""
    swap = settings.get("screen.swap", False) is True
    # wide = the panels sit side by side: the screens go left and right, so each fills one panel (and 512x192 has the shape of 2 x 4:3 panels)
    layout = ("right-left" if swap else "left-right") if wide else ("bottom-top" if swap else "top-bottom")
    mic = CORE_NAMES["mic"].get(settings.get("audio.mic.input", "device"), "microphone") if settings.get("audio.mic", True) else "silence"
    o = {
        "melonds_console_mode": "dsi" if modes["modes"][mode]["console_type"] == 1 else "ds",
        "melonds_boot_mode": "direct",              # the game is named at launch, so rcheevos hashes it; a menu boot could never be identified (docs/ra-hardcore-spike.md)
        "melonds_sysfile_mode": "native",
        "melonds_render_mode": "software", "melonds_jit_enable": "disabled", "melonds_threaded_renderer": "enabled",
        "melonds_number_of_screen_layouts": "1", "melonds_screen_layout1": layout, "melonds_screen_gap": "0",
        "melonds_touch_mode": "auto",
        "melonds_mic_input": mic,
        "melonds_audio_interpolation": CORE_NAMES["audio.interp"].get(settings.get("audio.interp", "cubic"), "cubic"),
        "melonds_sync_time_mode": "sync",           # the host clock, as the patched melonDS does
        "melonds_dsi_sdcard": "disabled",           # a cartridge needs no SD card; the core would otherwise create a large image
        "melonds_show_bios_warnings": "disabled", "melonds_show_unsupported_features": "disabled",
    }
    return o


def _quote(v): return str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


def to_opt(d):
    """RetroArch's core options file: key = "value", one per line."""
    return "".join('%s = "%s"\n' % (k, _quote(v)) for k, v in d.items())


def write_opts(xdg_config_home, opts):
    """<xdg>/retroarch/config/melonDS DS/melonDS DS.opt (where RetroArch reads a core's options), replaced atomically. -> its path."""
    d = os.path.join(xdg_config_home, "retroarch", "config", CORE_DIR)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, CORE_DIR + ".opt")
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".opt-")
    try:
        with os.fdopen(fd, "w") as f: f.write(to_opt(opts))
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise
    return path


# ---- 3. the system files the core reads ----
def stage_system(mode, modes, storage, run):
    """<run>/ra-system/ with `melonDS DS/` holding links under the names the core looks for: the DS BIOS pair, the firmware (our copy when we keep one), and for
    DSi the DSi BIOS pair, firmware and the NAND **work copy** (never the user's NAND: the core writes to it). The folder is rebuilt at every launch; the user's
    files are only linked. Raises modelib.SwitchError for a missing file or a missing work copy. -> the folder to use as system_directory."""
    m = modes["modes"][mode]
    dsi = m["console_type"] == 1
    pick = lambda role: modelib.file_path(storage, m, role)
    fw = modelib.fwcopy_path(storage, m)
    want = {"bios9.bin": pick("bios9"), "bios7.bin": pick("bios7")}
    if dsi:
        want.update({"dsi_bios9.bin": pick("bios9i"), "dsi_bios7.bin": pick("bios7i"), "dsi_firmware.bin": fw if fw and os.path.isfile(fw) else pick("firmware")})
        nand = modelib.workcopy_path(storage, m)
        if not nand or not os.path.isfile(nand): raise modelib.SwitchError("the DSi system copy is not ready yet; start DSi mode once first")
        want["dsi_nand.bin"] = nand
    else:
        want["firmware.bin"] = fw if fw and os.path.isfile(fw) else pick("firmware")
    for name, src in want.items():
        if not os.path.isfile(src): raise modelib.SwitchError(f"a system file is missing ({name}); add it from EternalOS Connect")
    root = os.path.join(run, "ra-system")
    if os.path.isdir(root) and not os.path.islink(root): shutil.rmtree(root)
    elif os.path.lexists(root): os.unlink(root)
    sub = os.path.join(root, CORE_DIR)
    os.makedirs(sub)
    for name, src in want.items(): os.symlink(src, os.path.join(sub, name))
    return root


# ---- 4. one save file per game across both emulators ----
# melonDS keeps <saves/<mode>/<game stem>.sav>: the cart's save memory, raw. The core hands RetroArch the same bytes (melonds-ds src/libretro/sram.cpp:
# SaveManager holds the NdsCart's save memory, `retro_get_memory_data(RETRO_MEMORY_SAVE_RAM)`, no header or footer) and RetroArch writes them as <stem>.srm,
# so the two differ only in the file name. RetroArch's copy lives in a staged folder on the card (not under saves/, which Connect backs up) and is brought
# home after the run; a crash leaves it there and the next launch brings it home first.
def _stem(game):
    s = os.path.splitext(os.path.basename(game or ""))[0]
    if not s or s in (".", "..") or "/" in s or "\0" in s or len(s.encode("utf-8", "replace")) > 200: raise modelib.SwitchError("this game's file name cannot be used for a save")
    return s


def save_paths(storage, mode, game):
    """(canonical melonDS .sav, RetroArch's staged folder, its .srm)"""
    stem = _stem(game)
    stage = f"{storage}/eternalos/state/{mode}/ra-saves"
    return f"{storage}/eternalos/saves/{mode}/{stem}.sav", stage, f"{stage}/{stem}.srm"


def _plain(p): return os.path.isfile(p) and not os.path.islink(p)


def _sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def _real(p): return _sha(p) if _plain(p) and os.path.getsize(p) > 0 else None     # an empty or missing save is "no save", never a value to copy


def _copy(src, dst, own=None):
    """Atomic copy: a temp file beside `dst`, then a rename (it replaces a symlink at dst, never follows it)."""
    d = os.path.dirname(dst); os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".sav-")
    try:
        with os.fdopen(fd, "wb") as out, open(src, "rb") as f: shutil.copyfileobj(f, out); out.flush(); os.fsync(out.fileno())
        if own: own(tmp)
        os.replace(tmp, dst)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise


def _marker(stage): return os.path.join(stage, ".sync.json")


def _base(stage, stem):
    try:
        with open(_marker(stage)) as f: d = json.load(f)
        return d.get(stem) if isinstance(d, dict) else None
    except (OSError, ValueError): return None


def _set_base(stage, stem, sha, own=None):
    try:
        with open(_marker(stage)) as f: d = json.load(f)
        if not isinstance(d, dict): d = {}
    except (OSError, ValueError): d = {}
    if sha is None: d.pop(stem, None)
    else: d[stem] = sha
    os.makedirs(stage, exist_ok=True)
    tmp = _marker(stage) + ".tmp"
    with open(tmp, "w") as f: json.dump(d, f, sort_keys=True)
    if own: own(tmp)
    os.replace(tmp, _marker(stage))


def save_in(storage, mode, game, own=None):
    """Before RetroArch starts: put the game's canonical save where RetroArch reads it. A copy RetroArch left behind (a crash) that is newer than the canonical
    save comes home first. Both changed since the last sync: the canonical save wins and RetroArch's copy is kept as <stem>.sav.ra. `own(path)` hands a new file
    to the session user. -> "from_srm" | "conflict" | "to_srm" | None"""
    canon, stage, srm = save_paths(storage, mode, game); stem = _stem(game)
    cs, rs, base = _real(canon), _real(srm), _base(stage, stem)
    done = None
    if rs and rs != base and rs != cs:
        if cs is None or cs == base:
            _copy(srm, canon, own); cs, done = rs, "from_srm"
        else:
            _copy(srm, canon + ".ra", own); done = "conflict"
    if cs and cs != rs: _copy(canon, srm, own); done = done or "to_srm"
    _set_base(stage, stem, cs, own)
    return done


def save_out(storage, mode, game, own=None):
    """After RetroArch stopped: bring its save home. -> "to_canon" | "conflict" (the canonical save changed meanwhile; it is kept and RetroArch's copy is
    <stem>.sav.ra) | None (nothing new, no save, an empty file)."""
    canon, stage, srm = save_paths(storage, mode, game); stem = _stem(game)
    cs, rs, base = _real(canon), _real(srm), _base(stage, stem)
    if not rs or rs == base or rs == cs: return None
    if cs is None or cs == base:
        _copy(srm, canon, own); _set_base(stage, stem, rs, own); return "to_canon"
    _copy(srm, canon + ".ra", own); return "conflict"


# ---- 5. the window across both panels ----
def window_rect(outputs):
    """(x, y, w, h) of one window covering every active output (RetroArch draws the core's 256x384 picture, top screen over bottom, across both panels), or None
    for fewer than two outputs: one output is plain fullscreen. `outputs` = sway `get_outputs` entries."""
    rects = [o["rect"] for o in outputs if o.get("rect")]
    if len(rects) < 2: return None
    x0, y0 = min(r["x"] for r in rects), min(r["y"] for r in rects)
    return (x0, y0, max(r["x"] + r["width"] for r in rects) - x0, max(r["y"] + r["height"] for r in rects) - y0)


def window_cmds(app_id, rect):
    """sway commands that float the RetroArch window over `rect`. Sent after the window mapped: a `for_window` rule at map time did not stick (docs/ra-hardcore-spike.md)."""
    x, y, w, h = rect
    c = f'[app_id="{app_id}"]'
    return [f"{c} floating enable", f"{c} border none", f"{c} resize set {w} {h}", f"{c} move absolute position {x} {y}"]


# ---- 6. is a hardcore session running ----
def launch_info(mode, game, game_id, hardcore=True):
    """What runtime writes to launch.json for a RetroArch-run DS or DSi game: the engine and the hardcore flag every side path checks."""
    return {"mode": mode, "game": game, "title_id": "retro", "game_id": game_id, "engine": "retroarch", "hardcore": bool(hardcore)}


def hardcore_session(run):
    """True while launch.json (<run>/launch.json) says a hardcore RetroArch session is the thing running. Anything unreadable is not hardcore: the callers
    that open a door ask this, and a stale answer of False only matters for the doors RetroArch itself keeps shut."""
    try:
        with open(os.path.join(run, "launch.json")) as f: d = json.load(f)
    except (OSError, ValueError): return False
    return isinstance(d, dict) and d.get("engine") == "retroarch" and d.get("hardcore") is True


def end_session(run):
    """The hardcore RetroArch session is over: launch.json keeps the game but no longer names the engine or hardcore, so no later door reads a stale yes."""
    p = os.path.join(run, "launch.json")
    try:
        with open(p) as f: d = json.load(f)
        if not isinstance(d, dict) or d.get("engine") not in ("retroarch", "ppsspp"): return   # the PSP home (PPSSPP) marks its hardcore session the same way
        d.pop("engine", None); d.pop("hardcore", None)
        tmp = p + ".tmp"
        with open(tmp, "w") as f: json.dump(d, f)
        os.replace(tmp, p)
    except (OSError, ValueError): pass
