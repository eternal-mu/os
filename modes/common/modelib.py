"""DS/DSi mode layer: config generator for melonDS and the mode-switch logic. Pure functions plus a small Switch driver with an
injectable controller, so tests need neither a VM nor a running emulator. No Nintendo files, names or paths live here."""
import json, os, re, sys
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path: sys.path.insert(0, _HERE)
import padmap
import swapview

RA_HARDCORE_ALLOWED = True    # mirrors sysbridge/schema.py RA_HARDCORE_ALLOWED (a test keeps them equal): DS and DSi hardcore runs in the RA-approved melonDS DS core (modes/common/dshardcore.py)

HERE = os.path.dirname(os.path.abspath(__file__))
LANGS = {"ja": 0, "en": 1, "fr": 2, "de": 3, "it": 4, "es": 5}
ZONE_RE = re.compile(r"^[A-Za-z0-9_+\-]+(/[A-Za-z0-9_+\-]+){0,2}$")
SIZING = {"top": 4, "bottom": 5}  # melonDS ScreenSizing_TopOnly / BotOnly


class SwitchError(Exception):
    pass


def load_modes(path=None):
    with open(path or os.path.join(HERE, "..", "modes.json")) as f:
        return json.load(f)


# ---- TOML emit (flat dotted keys -> nested tables; scalars only) ----
def _val(v):
    if isinstance(v, bool): return "true" if v else "false"
    if isinstance(v, int): return str(v)
    if isinstance(v, float): return repr(v)
    return '"' + str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def to_toml(flat):
    tree = {}
    for k, v in flat.items():
        parts = k.split("."); d = tree
        for p in parts[:-1]: d = d.setdefault(p, {})
        d[parts[-1]] = v
    out = []

    def emit(d, path):
        scal = {k: v for k, v in d.items() if not isinstance(v, dict)}
        if scal:
            out.append(f"[{'.'.join(path)}]" if path else "")
            out.extend(f"{k} = {_val(v)}" for k, v in scal.items()); out.append("")
        for k, v in d.items():
            if isinstance(v, dict): emit(v, path + [k])
    emit(tree, [])
    return "\n".join(out).lstrip("\n")


def game_entry_of(root, game):
    """(id, system) of `game`, a file under <root>/games/, from <root>/state/games.json (docs/games.md); ("", "") when unknown (no game, outside games/,
    not indexed, a bad index or an id that is not a safe folder name). The overlay then keeps the emulator's own state folder."""
    try:
        if not game: return "", ""
        rel = os.path.relpath(os.path.realpath(game), os.path.realpath(f"{root}/games"))
        if rel.startswith(".."): return "", ""
        with open(f"{root}/state/games.json") as f: games = json.load(f)["games"]
        for k, e in games.items():
            if isinstance(e, dict) and re.fullmatch(r"[0-9A-Za-z_-]{1,64}", k) and (e.get("path") == rel or rel in (e.get("dupes") or [])):
                return k, str(e.get("system") or "")
    except (OSError, ValueError, KeyError, TypeError, AttributeError): pass
    return "", ""


def game_id_of(root, game): return game_entry_of(root, game)[0]


def boot_mode(mode, modes, default):
    """A session start never begins in a game-only mode (retro needs a game): the first choice is `default` then."""
    return default if (modes["modes"].get(mode) or {}).get("game_only") else mode


def files_dir(storage): return f"{storage}/eternalos/system"
def state_dir(storage, mode): return f"{storage}/eternalos/states/{mode}"
def run_dir(storage, mode): return f"{storage}/eternalos/run/{mode}"


def file_path(storage, mode_def, role): return f"{files_dir(storage)}/{mode_def['files'][role]}"


def tw_work(mode_def):
    """TWiLight Menu++'s working folder (modes.json twilight.work; $ETERNALOS_TWILIGHT_WORK overrides it for tests)."""
    return os.environ.get("ETERNALOS_TWILIGHT_WORK") or mode_def["twilight"]["work"]


def workcopy_path(storage, mode_def):
    """EternalOS' own copy of the user's NAND that the mode runs on (modes.json "workcopy", under <storage>/eternalos), or None. The user's file is never run or written."""
    return f"{storage}/eternalos/{mode_def['workcopy']}" if mode_def.get("workcopy") else None


def fwcopy_path(storage, mode_def):
    """EternalOS' copy of the user's firmware (modes.json "fwcopy"): melonDS writes the guest's settings back to its firmware file, so it never gets the user's."""
    return f"{storage}/eternalos/{mode_def['fwcopy']}" if mode_def.get("fwcopy") else None


def missing_files(mode, modes, storage, exists=os.path.exists):
    m = modes["modes"].get(mode, {})
    return [r for r in m.get("files", {}) if not exists(file_path(storage, m, r))]


def homes_status(modes, storage, scan=None):
    """homes.status for this storage: [{id,label,enabled,missing}] (modes/common/homes.py). On the device the 3DS set is checked by
    sysbridge's firstboot scan (so eternalos-mode, sysbridge and the bridge always agree); without it 3DS counts as enabled."""
    import homes
    roots = [files_dir(storage)]
    if scan is None:
        try:
            for d in ("/opt/eternalos/sysbridge", os.path.join(HERE, "..", "..", "sysbridge")):
                if os.path.isdir(d) and d not in sys.path: sys.path.append(d)
            import firstboot
            scan = lambda: firstboot.scan(roots, modes)["homes"]
        except Exception:
            scan = lambda: homes.status(modes, roots)
    try: return scan()
    except Exception: return homes.status(modes, roots)


def home_missing(mode, modes, storage):
    """Roles missing for `mode`; [] when its home is on. An unknown mode has none (validate refuses it)."""
    for h in homes_status(modes, storage):
        if h["id"] == mode: return h["missing"]
    return []


def first_enabled(modes, storage):
    for h in homes_status(modes, storage):
        if h["enabled"]: return h["id"]
    return None


def _user_overrides(settings):
    """Optional settings keys (not in the schema yet: additive later). Bad values are ignored, never fatal."""
    o = {}
    mine = settings.get("_user_set")      # sysbridge says which values the user set; an EternalOS default never goes into a home (absent: older sysbridge, all)
    if isinstance(mine, list): settings = {k: v for k, v in settings.items() if not k.startswith("user.") or k in mine}
    n = settings.get("user.nickname", settings.get("user.name"))
    if isinstance(n, str) and n.strip(): o["Username"] = n.strip()[:10]
    l = settings.get("user.language")
    if isinstance(l, str) and l.lower() in LANGS: o["Language"] = LANGS[l.lower()]
    b = settings.get("user.birthday")
    if isinstance(b, str):
        m = re.fullmatch(r"(\d{1,2})-(\d{1,2})", b)
        if m and 1 <= int(m[1]) <= 12 and 1 <= int(m[2]) <= 31: o["BirthdayMonth"], o["BirthdayDay"] = int(m[1]), int(m[2])
    c = settings.get("user.colour")
    if isinstance(c, int) and not isinstance(c, bool) and 0 <= c <= 15: o["FavouriteColour"] = c
    return o


# ---- fast forward (ff.key, ff.speed): melonDS Keyboard.HK_FastForward + FastForwardFPS, Azahar "Turbo Mode (Hold)" + turbo_limit ----
FF_MULT = {"2x": 2, "3x": 3}   # "unlimited" = no cap
MELON_BASE_FPS, MELON_UNLIMITED_FPS = 60.0, 1000.0


def _screenfit():
    """sysbridge/screenfit.py (the Matched scale math, shared with sysbridge): found beside the modes dir in the repo and in /opt/eternalos on the device."""
    for d in ("/opt/eternalos/sysbridge", os.path.join(HERE, "..", "..", "sysbridge")):
        if os.path.isdir(d) and d not in sys.path: sys.path.append(d)
    import screenfit
    return screenfit


def load_panels(path="/etc/eternalos/screens.json"):
    """Both panels' pixel and physical sizes from the device's screen map; {} when unknown (Matched then behaves as Fit)."""
    try:
        with open(path) as f: return _screenfit().panels_from_screens(json.load(f))
    except (OSError, ValueError): return {}


DS_SCREEN = (256, 192)


def window_screen_cfg(settings, window, panels=None, dual=True):
    """The melonDS per-window screen keys for one window ("Window0" = top). Fit = native 4:3; Fill = the window; Integer scale only on a window
    that is not Fill; Matched (both windows, two panels known) = the picture at the shared physical scale, as fractions of the window."""
    top = window == "Window0"
    mode = settings.get("screen.top.mode" if top else "screen.bottom.mode", "fit")
    integer = settings.get("screen.integer", False) is True
    out = {"ScreenAspect" + ("Top" if top else "Bot"): 3 if mode == "fill" else 0, "IntegerScaling": integer and mode != "fill",
           "MatchedW": 0.0, "MatchedH": 0.0}
    if mode == "matched" and dual and panels and "top" in panels and "bottom" in panels:
        sf = _screenfit()
        p = panels["top" if top else "bottom"]
        w, h = sf.picture_px(p, DS_SCREEN, sf.matched_scale(panels["top"], DS_SCREEN, panels["bottom"], DS_SCREEN, integer))
        out.update(IntegerScaling=False, MatchedW=round(min(1.0, w / p["w_px"]), 4), MatchedH=round(min(1.0, h / p["h_px"]), 4))
    return out


def load_profile(path="/etc/eternalos/device.json"):
    try:
        with open(path) as f: return json.load(f)
    except (OSError, ValueError): return {}


def reserved_keys(profile): return list((profile or {}).get("reserved_keys") or [])


def overlay_key(settings, profile):
    """The overlay's key: its setting, else the profile's first reserved key (sysbridge/schema.py)."""
    k, r = settings.get("overlay.hotkey", "default"), reserved_keys(profile)
    return k if k in r else (r[0] if r else None)


def ff_key(settings, profile):
    """The fast-forward key name: ff.key, "default" = the profile's last reserved key. Never the overlay's key, None when there is none."""
    r, ov, k = reserved_keys(profile), overlay_key(settings, profile), settings.get("ff.key", "default")
    if k == "default" or k not in r: k = next((x for x in reversed(r) if x != ov), None)
    return k if k != ov else None


def qt_key(name):
    """Qt::Key code of a plain function key ("f10"); chords and pad buttons have no keyboard code (None)."""
    m = re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", name or "")
    return 0x1000030 + int(m[1]) - 1 if m else None


def ff_speed(settings):
    v = settings.get("ff.speed", "2x")
    return v if v in FF_MULT or v == "unlimited" else "2x"


def azahar_ff_ini(settings, profile):
    """qt-config.ini fragment for Azahar: turbo_limit in percent (0 = unlimited) and the hold hotkey (Turbo Mode (Hold))."""
    sp = ff_speed(settings)
    out = ["[Renderer]", "turbo_limit\\default=false", f"turbo_limit={0 if sp == 'unlimited' else FF_MULT[sp] * 100}"]
    k = ff_key(settings, profile)
    if k and qt_key(k):
        g = "Shortcuts\\Main%20Window\\Turbo%20Mode%20%28Hold%29\\KeySeq"   # Azahar keeps shortcuts in [UI] as Shortcuts\<group>\<action>\KeySeq
        out += ["", "[UI]", f"{g}\\default=false", f"{g}={k.upper()}"]
    return "\n".join(out) + "\n"


def azahar_view_ini(screens, n_outputs, profile):
    """qt-config.ini fragment for a one-screen device (swapview.active): SingleScreen layout showing the top screen; "" everywhere else (the RG DS keeps its own layout)."""
    return swapview.azahar_ini(swapview.start_view()) if swapview.active(screens, n_outputs, profile) else ""


def azahar_device_ini(profile):
    """qt-config.ini fragment from the device profile's `azahar` block ({section: {key: value}}): per-device Azahar defaults, e.g. the RG DS's
    background shader building and fast shader math (HOME lagged). Bools become true/false; a bad section, key or value is skipped."""
    blk = profile.get("azahar") if isinstance(profile, dict) else None
    if not isinstance(blk, dict): return ""
    out = []
    for sec, kv in blk.items():
        if not isinstance(kv, dict) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]*", str(sec)): continue
        lines = []
        for k, v in kv.items():
            val = ("true" if v else "false") if isinstance(v, bool) else str(v)
            if not re.fullmatch(r"[A-Za-z0-9_\\]+", str(k)) or "\n" in val or "\r" in val: continue
            lines += [f"{k}\\default=false", f"{k}={val}"]
        if lines: out += ([""] if out else []) + [f"[{sec}]"] + lines
    return "\n".join(out) + "\n" if out else ""


STOCK_MOTION = "engine:motion_emu,update_period:100,sensitivity:0.01,tilt_clamp:90.0"   # Azahar's own default motion device
DSU_ADDRESS, DSU_PORT = "127.0.0.1", 26760   # sysbridge's motion server (sysbridge/motion.py)


def azahar_motion_ini(settings, profile, base=None):
    """qt-config.ini fragment for Azahar's input profile 1: motion from sysbridge's local DSU server (docs/input.md) while `input.motion` is on,
    Azahar's stock motion device when it is off. "" when the device profile has no IMU (`motion.iio` unset): nothing changes there.
    `base` = the config it will be merged into; when it has no profile array yet (first boot) the array size is added so Azahar reads profile 1."""
    m = (profile or {}).get("motion")
    if not isinstance(m, dict) or not m.get("iio"):
        return ""
    k = "profiles\\1\\"
    out = ["[Controls]"]
    if base is not None and "profiles\\size=" not in base:
        out.append("profiles\\size=1")
    if settings.get("input.motion", True) is not False:
        out += [f"{k}motion_device\\default=false", f"{k}motion_device=engine:otherhookudp",
                f"{k}udp_input_address\\default=false", f"{k}udp_input_address={DSU_ADDRESS}",
                f"{k}udp_input_port\\default=false", f"{k}udp_input_port={DSU_PORT}"]
    else:
        out += [f"{k}motion_device\\default=false", f"{k}motion_device={STOCK_MOTION}"]
    return "\n".join(out) + "\n"


PAD_BUTTONS = {"a": "A", "b": "B", "x": "X", "y": "Y", "l": "L", "r": "R", "select": "Select", "start": "Start", "up": "Up", "down": "Down", "left": "Left", "right": "Right"}


def azahar_pad_ini(profile, base=None, sysfs="/sys/class/input"):
    """qt-config.ini fragment for input profile 1: the device's built-in pad (profile `pad`, modes/common/padmap.py) as SDL bindings on the grabbed pad's clone,
    the circle pad from the stick. "" when the profile has no pad or the node is missing (the VM keeps Azahar's keyboard defaults).
    `base` = the config it is merged into: without a profile array yet (first boot) the array size is added so Azahar reads profile 1."""
    pad = padmap.pad_for(profile, sysfs)
    if not pad or not pad["buttons"]: return ""
    k = "profiles\\1\\"
    out = ["[Controls]"]
    if base is not None and "profiles\\size=" not in base: out.append("profiles\\size=1")
    for key, role in PAD_BUTTONS.items():
        if role in pad["buttons"]:
            out += [f"{k}button_{key}\\default=false", f"{k}button_{key}=\"engine:sdl,guid:{pad['guid']},port:0,button:{pad['buttons'][role]}\""]
    st = pad["stick"]
    if st: out += [f"{k}circle_pad\\default=false", f"{k}circle_pad=\"engine:sdl,guid:{st['guid']},port:0,axis_x:{st['axis_x']},axis_y:{st['axis_y']},deadzone:0.100000\""]
    return "\n".join(out) + "\n"


def merge_ini(base, frag):
    """Qt ini merge: every key of `frag` replaces the same key in the same section of `base` (added at the section's end, or a new section)."""
    def parse(t):
        secs, cur = {}, None
        for ln in t.splitlines():
            m = re.fullmatch(r"\[(.*)\]", ln.strip())
            if m: cur = m[1]; secs.setdefault(cur, [])
            elif cur is not None and ln.strip(): secs[cur].append(ln)
            elif cur is None and ln.strip(): secs.setdefault("", []).append(ln)
        return secs
    b, f = parse(base), parse(frag)
    for sec, lines in f.items():
        lines = list(dict.fromkeys(lines))   # a section named twice in `frag` (motion + pad) repeats its shared lines once
        keys = {l.split("=", 1)[0] for l in lines}
        b[sec] = [l for l in b.get(sec, []) if l.split("=", 1)[0] not in keys] + lines
    return "".join((f"[{k}]\n" if k else "") + "".join(l + "\n" for l in v) + ("\n" if k else "") for k, v in b.items())


def build_config(mode, modes, settings, storage=None, game=None, profile=None, renderer=None, dual=True, home_native=True, onboarding=False, firmware=None, panels=None, sysfs="/sys/class/input", view=None):
    """-> (melonDS.toml text, launch environment). `settings` = sysbridge settings.all values.
    home_native=False: HOME leaves for another home (return_plan), so the DSi power-button hotkey stays unbound and the keeper handles the key.
    onboarding=True: this home is running its own first-run (docs/native-onboarding.md): melonDS leaves the guest's settings alone.
    view: "top"|"bottom" on a one-screen device (modes/common/swapview.py): one window showing that screen only, HK_SwapScreens bound. None = as before.
    firmware: DS mode only, the firmware file to open instead of the firmware copy (the online-service copy built on top of it, modes/common/wfc.py)."""
    storage = storage or modes.get("storage", "/storage")
    m, mel = modes["modes"][mode], modes["melonds"]
    if m["emulator"] != "melonds": raise SwitchError(f"{mode} is not a melonDS mode")
    dsi = m["console_type"] == 1
    f = lambda role: file_path(storage, m, role)
    c = {}
    c["Emu.ConsoleType"] = m["console_type"]
    c["Emu.DirectBoot"] = bool(game)
    c["Emu.ExternalBIOSEnable"] = True  # DS BIOS pair is verified even in DSi mode (docs/ds-dsi-integration.md 6.1)
    c["DS.BIOS9Path"], c["DS.BIOS7Path"] = f("bios9"), f("bios7")
    if dsi:
        c["DSi.ExternalBIOSEnable"] = True
        c["DSi.BIOS9Path"], c["DSi.BIOS7Path"] = f("bios9i"), f("bios7i")
        c["DSi.FirmwarePath"], c["DSi.NANDPath"] = fwcopy_path(storage, m) or f("firmware"), workcopy_path(storage, m) or f("nand")
        # DSi Sound reads the card: a FAT image, filled from a folder when melonDS starts (and written back when it stops). The music
        # library is copied into that folder only while melonDS is stopped (music/sync.py, docs/music.md)
        # TWiLight Menu++ runs from its own image and folder (modes/common/twilight.py), not the music one
        tw = m.get("twilight")
        c["DSi.SD.Enable"] = True
        c["DSi.SD.ImagePath"] = f"{tw_work(m)}/sd.bin" if tw else f"{storage}/eternalos/dsi-sd.bin"
        c["DSi.SD.ImageSize"] = 0
        c["DSi.SD.ReadOnly"] = False
        c["DSi.SD.FolderSync"] = True
        c["DSi.SD.FolderPath"] = f"{tw_work(m)}/sd" if tw else f"{storage}/eternalos/dsi-sd"
    else:
        c["DS.FirmwarePath"] = firmware or fwcopy_path(storage, m) or f("firmware")
        c["DLDI.Enable"] = False
    # render: software by default (VM, llvmpipe); the device sets renderer=opengl. Size from gfx.resolution (auto/1x..4x)
    rd = renderer or mel["render"]["renderer"]
    res = settings.get("gfx.resolution", "auto"); mm = re.fullmatch(r"([1-4])x", res) if isinstance(res, str) else None
    c["3D.Renderer"] = 1 if rd == "opengl" else 0
    c["3D.GL.ScaleFactor"] = int(mm[1]) if mm and rd == "opengl" else mel["render"]["gl_scale"]
    c["Screen.UseGL"] = rd == "opengl"
    c["Screen.VSync"] = False
    # recompiler: melonDS' JIT.Enable defaults to false, so every DS and DSi title ran interpreted (the DSi Menu idles at 26 fps on the RG DS, 42 with it on).
    # The other keys are melonDS' own defaults, written out so an upstream default change cannot switch them. modes.json melonds.jit=false turns it off.
    c["JIT.Enable"] = bool(mel.get("jit", True))
    c["JIT.MaxBlockSize"] = 32
    c["JIT.BranchOptimisations"] = c["JIT.LiteralOptimisations"] = c["JIT.FastMemory"] = True
    c["PauseLostFocus"] = False  # the two-window layout moves focus between panels; never pause on it
    # audio: leave the guest at full scale, sysbridge's host mixer is the volume (same as 3DS mode)
    I = "Instance0."
    c[I + "Audio.Volume"] = 256
    c[I + "Audio.DSiVolumeSync"] = False
    # applet settings (docs/ds-dsi-applets.md 2); melonDS keys per its Config.cpp / Screen.h: Audio.Interpolation 0-3 = none/linear/cosine/cubic,
    # Mic.InputType 0 silence / 1 host mic / 2 noise ("blow"), Screen.Filter bool
    mic = {"device": 1, "blow": 2, "off": 0}.get(settings.get("audio.mic.input", "device"), 1)
    c["Mic.InputType"] = mic if settings.get("audio.mic", True) else 0
    c["Audio.Interpolation"] = {"none": 0, "linear": 1, "cosine": 2, "cubic": 3}.get(settings.get("audio.interp", "cubic"), 3)
    c["Screen.Filter"] = settings.get("gfx.filter", "nearest") == "smooth"
    # clock: host-synced RTC, the zone arrives through TZ (env)
    c[I + "RTC.SyncToHost"] = True
    # battery: static until the D4 emu-thread poll exists
    c[I + "DS.Battery.LevelOkay"] = True
    c[I + "DSi.Battery.Level"] = 15
    c[I + "DSi.Battery.Charging"] = False
    # saves and states live in per-mode dirs
    c[I + "SavestatePath"] = state_dir(storage, mode)
    c[I + "SaveFilePath"] = f"{storage}/eternalos/saves/{mode}"
    # two windows: Window0 = top screen, Window1 = bottom screen (sway rules route them to the panels)
    for w, sz in (("Window0", SIZING["top"] if dual else 0), ("Window1", SIZING["bottom"])):
        c[f"{I}{w}.ScreenSizing"] = sz
        c[f"{I}{w}.ScreenLayout"] = 0
        # fit = native 4:3 (aspect id 0), fill = "window" (id 3), Integer scale = whole-number scaling (melonDS applies it per window), matched = a
        # custom picture size (our patch 0006, MatchedW/H); docs/settings-app.md "Screen modes"
        for k, v in window_screen_cfg(settings, w, panels, dual).items(): c[f"{I}{w}.{k}"] = v
        c[f"{I}{w}.ShowOSD"] = True
    c[I + "Window0.Enabled"], c[I + "Window1.Enabled"] = True, dual  # single output: one window with both screens
    if view: c.update(swapview.melonds_keys(view))   # one-screen device: one screen full size, a key flips it
    # input from the device profile
    for k, v in modes["input"]["keyboard"].items(): c[f"{I}Keyboard.{k}"] = v
    if mode in modes["input"]["hotkeys"] and home_native:
        for k, v in modes["input"]["hotkeys"][mode].items(): c[f"{I}Keyboard.{k}"] = v
    pad = padmap.pad_for(profile, sysfs)   # the device's own pad (RG DS): indices read from the live nodes, not the DualSense table below
    if pad:
        for k, v in pad["buttons"].items(): c[f"{I}Joystick.{k}"] = v
        c[f"{I}JoystickID"] = pad["joy_index"]
    elif ((profile or {}).get("inputs") or {}).get("gamepad"):
        for k, v in modes["input"]["gamepad"].items():
            if not k.startswith("_"): c[f"{I}Joystick.{k}"] = v
    # fast forward: hold key (Keyboard.HK_FastForward, hold) and target speed
    fk = qt_key(ff_key(settings, profile))
    if fk: c[I + "Keyboard.HK_FastForward"] = fk
    c["FastForwardFPS"] = MELON_UNLIMITED_FPS if ff_speed(settings) == "unlimited" else MELON_BASE_FPS * FF_MULT[ff_speed(settings)]
    # guest identity. DS: fields the settings hold are written over the firmware's own. DSi: melonDS rewrites nickname, language, colour, birthday and message
    # in the NAND work copy unconditionally, so it is asked only when the nickname and language are both known (never a partial set that blanks the rest)
    ov = _user_overrides(settings)
    if (dsi and not ("Username" in ov and "Language" in ov)) or onboarding: ov = {}
    c[I + "Firmware.OverrideSettings"] = bool(ov)
    for k, v in ov.items(): c[f"{I}Firmware.{k}"] = v
    tz = settings.get("time.zone", "UTC")
    env = {"TZ": tz if isinstance(tz, str) and ZONE_RE.match(tz) else "UTC",
           "XDG_CONFIG_HOME": f"{run_dir(storage, mode)}/xdg",
           # RetroAchievements (docs/retroachievements.md): melonDS reads these at start; the token lives only in ETERNALOS_RA_DIR/token.json (0600)
           "ETERNALOS_RA_ENABLED": "1" if settings.get("ra.enabled", True) is not False else "0",
           # our patched melonDS is never a hardcore client (RA has not approved it): a stored ra.hardcore never reaches it. Hardcore DS and DSi games run in
           # RetroArch's approved melonDS DS core (modes/common/dshardcore.py); what stays on melonDS is softcore
           "ETERNALOS_RA_HARDCORE_ALLOWED": "0", "ETERNALOS_RA_HARDCORE": "0",
           "ETERNALOS_RA_DIR": f"{storage}/eternalos/ra"}
    return to_toml(c), env


# ---- origin: the home a game was launched from (homes design D5, docs/ds-dsi-integration.md "Origin") ----
ORIGIN_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")


def valid_origin(o): return isinstance(o, str) and ORIGIN_RE.fullmatch(o) is not None


def is_applet(game):
    """True for the read-only settings applet carts (eternalos-settings-<mode>.nds in the applets dir): launching one keeps the session's origin."""
    return isinstance(game, str) and re.fullmatch(r"eternalos-settings-[a-z0-9]+\.nds", os.path.basename(game)) is not None


def return_plan(origin, mode, modes, applets_dir=None, exists=os.path.exists):
    """Where HOME / "Return to ..." / the applet's Close goes for a game running in `mode` that was launched from `origin`.
    -> {origin, mode, game, label, native}. mode/game = the switch to make (game = the Games cart, only when it is installed); label = the
    overlay row's text (None = keep the system's own default); native = the emulator's own shortcut already does it (the DS firmware relaunch,
    the DSi power button), so no switch is needed. An unknown, absent or invalid origin plans today's behaviour: this system's own menu."""
    o = (modes.get("origins") or {}).get(origin) if valid_origin(origin) else None
    if ((modes["modes"].get(mode) or {}).get("game_only") or (modes["modes"].get(mode) or {}).get("close_to_default")) and not isinstance(o, dict):   # a game-only mode has no menu of its own, and the PSP's menu has no way out of itself: HOME and Close go to the default home
        return {"origin": None, "mode": modes["default"], "game": None, "label": None, "native": False}
    if not isinstance(o, dict):   # also the "_note" key
        # no origin: this system's own home. DS mode's home is the Games cart when installed (cart_path), else the firmware menu
        cart = cart_path(modes, mode, applets_dir)
        if cart and exists(cart): return {"origin": None, "mode": mode, "game": cart, "label": "Return to Games", "native": False}
        if modes["modes"].get(mode, {}).get("twilight"):   # TWiLight Menu++ has no firmware menu to fall back on: its own start is the home (a restart)
            return {"origin": None, "mode": mode, "game": None, "label": modes["origins"]["twilight"]["label"], "native": False}
        return {"origin": None, "mode": mode, "game": None, "label": None, "native": True}
    game = None
    if o.get("cart"):
        p = f"{applets_dir or modes.get('applets', '/usr/share/eternalos/applets')}/{o['cart']}"
        game = p if exists(p) else None
        if game is None: return {"origin": origin, "mode": o["mode"], "game": None, "label": None, "native": o["mode"] == mode}
    return {"origin": origin, "mode": o["mode"], "game": game, "label": o["label"], "native": o["mode"] == mode and game is None}


def agent_handles_home(mode, modes, plan):
    """DS: the keeper relaunches the menu (or leaves) on the HOME key. DSi: melonDS's power button does it, unless HOME leaves the DSi Menu."""
    return modes["modes"][mode].get("home") == "relaunch" or modes["modes"][mode].get("game_only") or not plan["native"]


def next_switch(mode, game, origin, persisted, cur_mode, modes, boot=False, applets_dir=None, exists=os.path.exists):
    """What a eternalos-mode call really switches to -> (mode, game, origin to record).
    `return` (HOME, Close): the persisted origin's home. `--boot` into a melonDS mode with an origin on record: the session died with a game
    running (crash, supervisor restart, reboot), so it boots the origin's home instead of a blank DS mode. A plain switch clears a stale origin;
    the settings applet keeps it so its Close goes home."""
    if origin is not None and not valid_origin(origin): raise SwitchError(f"bad origin {origin!r}")
    leaving = mode == "return" or (boot and persisted and modes["modes"].get(mode, {}).get("emulator") in ("melonds", "retroarch", "other"))
    if leaving:
        p = return_plan(persisted, cur_mode if mode == "return" else mode, modes, applets_dir, exists)
        return p["mode"], p["game"], None
    if origin: return mode, game, origin
    return mode, game, (persisted if is_applet(game) else None)


# ---- switching ----
class Controller:
    """What the switcher needs from the system. eternalos-mode implements it for real; tests fake it."""
    def current_running(self): raise NotImplementedError   # "azahar" | "melonds" | "other" | "retroarch" | None
    def stop(self, kind): raise NotImplementedError        # graceful, True when gone
    def write_config(self, mode, game): raise NotImplementedError
    def start(self, mode, game): raise NotImplementedError
    def set_mode(self, mode): raise NotImplementedError
    def prepare(self, mode): pass                          # after the old system stopped, before the config: files the mode runs on (DSi's NAND working copy)
    onboarding = False                                     # the target home runs its own first-run now (onboard_arm said so; docs/native-onboarding.md)
    def onboard_sync(self): pass                           # after a stop: sysbridge reads back what the stopped home's first-run wrote
    def settings_sync(self, phase, mode=None): pass        # sysbridge reads back what the home changed in its own settings (docs/home-settings.md): "stop" = the home that just stopped, "start" = `mode`, before its config
    def theme_sync(self): pass                             # after a stop: sysbridge writes the HOME theme the user chose to apply now (docs/themes.md section 3)
    def onboard_arm(self, mode): return False              # before a melonDS home starts: its work copy marked "setup not done" once
    def agent(self, on): raise NotImplementedError         # heartbeat + HOME + sleep keeper for melonDS modes
    def engine(self, mode, game):
        """The emulator this launch runs on: the mode's own, unless the system decides otherwise (a hardcore DS or DSi game runs on RetroArch, dshardcore.engine_for)."""
        return (getattr(self, "modes", None) or load_modes())["modes"][mode]["emulator"]


def applet_path(modes, mode, applets_dir=None):
    """The settings applet's .nds for a melonDS mode: read-only in the image, built by settings-app/nds/build.sh."""
    if modes["modes"].get(mode, {}).get("emulator") != "melonds": raise SwitchError(f"{mode} has no settings applet of its own")
    return f"{applets_dir or modes.get('applets', '/usr/share/eternalos/applets')}/eternalos-settings-{modes['modes'][mode].get('applet', mode)}.nds"


def cart_path(modes, mode, applets_dir=None):
    """The EternalOS Games cart of a mode that has one (modes.json "cart": DS mode, whose firmware shows a single cart tile), or None.
    `eternalos-mode ds` with no game direct-boots it, so that one tile is the list of the card's games (gamescart/, docs/games.md)."""
    name = modes["modes"].get(mode, {}).get("cart")
    return f"{applets_dir or modes.get('applets', '/usr/share/eternalos/applets')}/{name}" if name else None


def check_game(mode, modes, game):
    m = modes["modes"][mode]
    if game is None: return
    if not m.get("games"):      # a home that picks its own games (TWiLight Menu++) still opens the settings applet
        if m["emulator"] == "melonds" and is_applet(game): return
        raise SwitchError(f"{mode} mode takes no --game")
    if not any(game.lower().endswith(e) for e in m["games"]): raise SwitchError(f"{mode} mode runs {'/'.join(m['games'])} files")


# What to tell the user for a missing role of a home whose files are a folder tree, not one file (the Other home): no guest error code, what to add and where.
ROLE_HELP = {
    "other_menu": "the Other Menu is not in your Other system files. Copy your own console's mlc01 folder to eternalos/system/other/mlc01 from EternalOS Connect.",
    "other_version_data": "your Other system files have the Other Menu but not its version data title (sys/title/00050010/1004x100), "
                         "so the menu would stop with error 157-9999. Copy the complete mlc01 folder of your own console to eternalos/system/other/mlc01 from EternalOS Connect.",
}


def refusal(mode, modes, miss):
    """The message for a home that is off for lack of the user's files."""
    label = modes["modes"].get(mode, {}).get("label", mode)
    helps = [ROLE_HELP[r] for r in miss if r in ROLE_HELP]
    if helps: return f"{label} is off: {helps[0]}"
    return f"{label} is off: it needs your own files first ({', '.join(miss)}). Add them from EternalOS Connect."


def validate(mode, modes, game=None, missing=None, caps=None):
    """Everything that can refuse a switch before anything is stopped (the transition starts only after this passes)."""
    import homes
    if mode not in modes["modes"]: raise SwitchError(f"unknown mode {mode!r} (have {', '.join(modes['modes'])})")
    m = modes["modes"][mode]
    if homes.lacks(m, homes.capabilities() if caps is None else caps): raise SwitchError(f"{m.get('label', mode)} is not available on this device")
    if m.get("game_only") and not game: raise SwitchError(f"{m.get('label', mode)} only runs a game: pick one from its tile")
    check_game(mode, modes, game)
    miss = (missing or (lambda mo: []))(mode)
    if miss: raise SwitchError(refusal(mode, modes, miss))


def _settings_sync(ctl, phase, mode=None):
    """Best effort, never stops a switch: a missing sysbridge or a bad guest file is logged by sysbridge and the switch goes on."""
    try: getattr(ctl, "settings_sync", lambda *a: None)(phase, mode)
    except Exception: pass


def switch(mode, modes, ctl, game=None, missing=None, caps=None):
    validate(mode, modes, game, missing, caps)
    m = modes["modes"][mode]
    eng = ctl.engine(mode, game) if hasattr(ctl, "engine") else m["emulator"]   # fakes and older controllers have no choice to make
    if eng == "azahar": ctl.agent(False)
    run = ctl.current_running()
    if run and not ctl.stop(run): raise SwitchError(f"could not stop {run}")
    getattr(ctl, "disarm", lambda: None)()    # the old emulator's last heartbeat must not time out while the next one loads (sysbridge/supervisor.py)
    getattr(ctl, "onboard_sync", lambda: None)()
    getattr(ctl, "theme_sync", lambda: None)()
    _settings_sync(ctl, "stop")
    if eng == "melonds":
        getattr(ctl, "prepare", lambda m: None)(mode)
        _settings_sync(ctl, "start", mode)       # before the config: a crash mid-switch must not let the launch override revert a change the home made
        ctl.onboarding = bool(getattr(ctl, "onboard_arm", lambda m: False)(mode))
        if mode == "dsi": getattr(ctl, "music_sync", lambda: None)()  # melonDS is stopped: the only moment the DSi SD folder may change
        if m.get("twilight") and game is None: game = getattr(ctl, "boot_game", lambda m: None)(mode)   # TWiLight's own BOOT.NDS from its SD folder
        ctl.write_config(mode, game)
    elif eng == "ppsspp":
        getattr(ctl, "prepare", lambda m: None)(mode)     # the private NAND, installed from the user's updater when there is none yet (modes/common/psphome.py)
        ctl.write_config(mode, game)
    elif eng == "dsperate":
        getattr(ctl, "prepare_dsperate", lambda m: None)(mode)     # its own NAND and firmware copies (modes/common/dsperatehome.py); no settings sync: those read melonDS' copy
        ctl.write_config(mode, game)
    elif eng == "retroarch":
        if m["emulator"] == "melonds": getattr(ctl, "prepare", lambda m: None)(mode)   # a DS or DSi game on RetroArch: the core runs on the same firmware and NAND work copies
        ctl.write_config(mode, game)
    elif eng == "other":
        ctl.write_config(mode, game)           # settings.xml: the user's store, offline (modes/common/otherhome.py)
    ctl.start(mode, game)
    ctl.set_mode(mode)
    if eng in ("melonds", "retroarch", "ppsspp", "other", "dsperate"): ctl.agent(True)
