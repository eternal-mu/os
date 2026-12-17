"""Older consoles on RetroArch (docs/classic-consoles.md): the retroarch.cfg we generate at every launch from the settings store, the launch command, the
staged BIOS folder, and the bottom-screen panel. Pure functions plus one atomic file write: nothing here starts a process or talks to the network.

The config is the whole interface to RetroArch: the four basic settings (classic.*), the shared RetroAchievements sign-in (the 0600 token file
<ra_dir>/token.json that sysbridge/ra.py and melonDS use; only the user name and the token ever reach RetroArch, never a password), fast forward, input, paths.
Nothing here logs a game name, a path, a user name or a token."""
import json, os, re, shutil, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (os.path.join(HERE, "..", ".."), "/opt/eternalos"):
    if os.path.isdir(os.path.join(_p, "games")) and _p not in sys.path: sys.path.append(_p)
import modelib, padmap
from games import consoles, pixfont, fmt as _fmt

SECRET_KEYS = ("cheevos_token", "cheevos_username")
GID_RE = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
USER_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_.~=+/-]{1,128}$")
# Qt::Key (modes.json input.keyboard) -> RetroArch key name
QT_NAMES = {16777220: "enter", 16777219: "backspace", 16777235: "up", 16777237: "down", 16777234: "left", 16777236: "right"}
PADS = {"A": "a", "B": "b", "X": "x", "Y": "y", "L": "l", "R": "r", "Start": "start", "Select": "select", "Up": "up", "Down": "down", "Left": "left", "Right": "right"}
HATS = {257: "h0up", 258: "h0right", 260: "h0down", 264: "h0left"}   # SDL hat 0 as modes.json encodes it (0x100 | direction bits)


def _b(v): return "true" if v else "false"


def to_cfg(d):
    """retroarch.cfg text: key = "value", one per line."""
    return "".join('%s = "%s"\n' % (k, str(v).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")) for k, v in d.items())


def describe(cfg):
    """A loggable summary of a config: key names and non-secret values only."""
    return ", ".join("%s=%s" % (k, "<hidden>" if k in SECRET_KEYS else v) for k, v in sorted(cfg.items()) if not k.endswith("_directory"))


def ra_account(ra_dir):
    """(user, token) from the shared sign-in store, or None when signed out, unreadable or holding characters RetroArch's config cannot carry safely."""
    try:
        with open(os.path.join(ra_dir, "token.json")) as f: d = json.load(f)
    except (OSError, ValueError, TypeError): return None
    u, t = (d.get("user"), d.get("token")) if isinstance(d, dict) else (None, None)
    if isinstance(u, str) and isinstance(t, str) and USER_RE.match(u) and TOKEN_RE.match(t): return u, t
    return None


def _keys(modes, settings, profile, sysfs="/sys/class/input"):
    c = {}
    for k, code in modes["input"]["keyboard"].items():
        if k in PADS:
            name = QT_NAMES.get(code) or (chr(code).lower() if 48 <= code <= 90 else None)
            if name: c["input_player1_%s" % PADS[k]] = name
    pad = padmap.pad_for(profile, sysfs)   # the device's own pad (RG DS): the clone is player 1, buttons by SDL's order of its keys
    if pad:
        c["input_joypad_driver"] = "sdl2"; c["input_autodetect_enable"] = "false"; c["input_player1_joypad_index"] = str(pad["joy_index"])
        for k, v in pad["buttons"].items():
            if k in PADS: c["input_player1_%s_btn" % PADS[k]] = str(v)
    elif ((profile or {}).get("inputs") or {}).get("gamepad"):
        c["input_joypad_driver"] = "sdl2"
        for k, v in modes["input"]["gamepad"].items():
            if k in PADS: c["input_player1_%s_btn" % PADS[k]] = HATS.get(v, str(v))
    fk = modelib.qt_key(modelib.ff_key(settings, profile))
    if fk: c["input_hold_fast_forward"] = modelib.ff_key(settings, profile)
    return c


def base_cfg(settings, modes, storage, run=None, system_dir=None, profile=None, sysfs="/sys/class/input"):
    """The settings every RetroArch launch shares, classic or DS hardcore: full-screen output, no RetroArch menu or hotkeys, no remote control, the
    libretro folders, fast forward and the input mapping. The caller adds the screen, save and RetroAchievements keys."""
    ra = modes["retroarch"]
    run = run or "/run/eternalos"
    c = {
        "video_fullscreen": "true", "video_windowed_fullscreen": "true", "video_vsync": "true", "video_font_enable": "false",
        "audio_driver": ra.get("audio_driver", "sdl2"),
        "menu_driver": "null", "menu_enable_widgets": "false", "input_menu_toggle": "nul", "input_exit_emulator": "nul", "quit_press_twice": "false",
        "pause_nonactive": "false", "config_save_on_exit": "false", "log_verbosity": "false", "rewind_enable": "false", "video_message_pos_x": "0.05",
        "screenshot_directory": f"{storage}/eternalos/screenshots", "libretro_directory": ra["cores_dir"],
        "cache_directory": f"{run}/retro-cache", "system_directory": system_dir or f"{run}/retro-system",
        "network_cmd_enable": "false", "stdin_cmd_enable": "false",
        "fastforward_ratio": "%.6f" % (0.0 if modelib.ff_speed(settings) == "unlimited" else float(modelib.FF_MULT[modelib.ff_speed(settings)])),
    }
    c.update(_keys(modes, settings, profile, sysfs))
    return c


def build_cfg(settings, system, storage, gid, modes, profile=None, ra_dir=None, system_dir=None, run=None, sysfs="/sys/class/input"):
    """The retroarch.cfg values for one launch. `storage` is the card root (/storage); `gid` the games-index id ("" = shared folder)."""
    ra = modes["retroarch"]
    eternalos = f"{storage}/eternalos"
    g = gid if GID_RE.match(gid or "") else "shared"
    fill = settings.get("classic.screen.mode", "fit") == "fill"
    integer = settings.get("classic.screen.integer", True) is not False and not fill   # Integer scale is for Fit only
    resume = settings.get("classic.resume", True) is not False
    acct = ra_account(ra_dir or f"{eternalos}/ra") if settings.get("ra.enabled", True) is not False else None
    hardcore = bool(acct) and settings.get("ra.classic.hardcore", False) is True
    lcd = settings.get("classic.lcd", False) is True and consoles.has_lcd(system)
    c = base_cfg(settings, modes, storage, run, system_dir, profile, sysfs)
    c.update({
        "video_scale_integer": _b(integer), "aspect_ratio_index": str(ra["aspect"]["fill" if fill else "fit"]),
        "video_smooth": _b(settings.get("classic.smooth", False) is True),
        "video_shader_enable": _b(lcd), **({"video_shader": ra["shader"]} if lcd else {}),
        "savestate_auto_save": _b(resume), "savestate_auto_load": _b(resume and not hardcore),   # RetroArch refuses state loads in hardcore
        "savefile_directory": f"{eternalos}/saves/retro/{g}", "savestate_directory": f"{eternalos}/states/retro/{g}",
        "cheevos_enable": _b(bool(acct)), "cheevos_hardcore_mode_enable": _b(hardcore),
    })
    if acct: c["cheevos_username"], c["cheevos_token"] = acct
    return c


def write_cfg(path, cfg, log=print):
    """Atomically write the config, mode 0600 (it may hold the RetroAchievements token). Logs the key count only."""
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".cfg-")
    try:
        with os.fdopen(fd, "w") as f: f.write(to_cfg(cfg))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try: os.unlink(tmp)
        except OSError: pass
        raise
    log("retro: config written (%d settings)" % len(cfg))


def stage_bios(eternalos_root, system, run, assets=None):
    """<run>/retro-system/ holding links to the user's verified BIOS files for `system` (also the optional ones when present), under the names the core
    looks for (Dreamcast under dc/), and a link to the core's asset folder when `assets` ({system: dir}) names one (PSP: PPSSPP/). The folder is rebuilt
    every launch. None when the system needs neither. The user's files are only ever linked, never moved or deleted."""
    asset = (assets or {}).get(system)
    if system not in consoles.BIOS and not asset: return None
    root = os.path.join(run, "retro-system")
    if os.path.isdir(root) and not os.path.islink(root): shutil.rmtree(root)
    elif os.path.lexists(root): os.unlink(root)
    sub = os.path.join(root, "dc") if system == "dc" else root
    if system == "msx": sub = os.path.join(root, "Machines", "Shared Roms")
    os.makedirs(sub, exist_ok=True)
    if system in consoles.BIOS:
        src = consoles.bios_dir(eternalos_root, system)
        for n in consoles.bios_found(eternalos_root, system):
            os.symlink(os.path.join(src, n), os.path.join(sub, n))
    if asset: os.symlink(asset, os.path.join(root, os.path.basename(asset)))
    return root


def launch_argv(modes, system, game, cfg_path, saves=None, states=None):
    """The command that plays `game`: RetroArch with the system's libretro core, or (N64) the mupen64plus console frontend with its plugins, which
    keeps its own config under <run>/m64p and puts cartridge saves and states in `saves` / `states`."""
    ra = modes["retroarch"]
    sa = ra.get("standalone", {}).get(system)
    if sa:
        argv = ["env", "SDL_VIDEO_WAYLAND_WMCLASS=" + ra["app_id"], sa["binary"], "--configdir", os.path.join(os.path.dirname(cfg_path), "m64p"),
                "--corelib", sa["corelib"], "--plugindir", sa["plugindir"], "--datadir", sa["datadir"],
                "--gfx", sa["video"], "--audio", sa["audio"], "--input", sa["input"], "--rsp", sa["rsp"], "--fullscreen"]
        if saves: argv += ["--set", f"Core[SaveSRAMPath]={saves}"]
        if states: argv += ["--set", f"Core[SaveStatePath]={states}"]
        return argv + [game]
    core = ra["cores"].get(system)
    if not core: raise modelib.SwitchError(f"no core for {system!r}")
    return [ra["binary"], "-L", f"{ra['cores_dir']}/{core}", "--config", cfg_path, game]


# ---- the bottom-screen panel: console name + "HOME: back" (our pixel font; the PNG is shown on the lower output) ----
def panel_lines(system):
    return [consoles.SYSTEMS[system]["name"].upper(), "HOME: BACK"]


def _panel_text(system, w, h):
    """[(text, x, scale, y, rgb)]: each line centred and at the largest scale that fits inside the panel (the hint is never wider than the name's limit)."""
    name, hint = panel_lines(system)
    fit = lambda t: max(1, w // (pixfont.text_width(t) + 4))     # the widest integer scale that leaves a margin
    s1 = max(1, min(fit(name), h // 12)); s2 = max(1, min(s1 // 2, fit(hint)))
    return [(name, (w - pixfont.text_width(name, s1)) // 2, s1, h // 3 + h // 12, (0xF5, 0xE2, 0xFF)),
            (hint, (w - pixfont.text_width(hint, s2)) // 2, s2, h - h // 4, (0xBB, 0x92, 0xFF))]


def panel_layout(system, w, h):
    """[(text, x, scale)] of the panel's two lines (what panel_png draws): tests check they stay inside the panel."""
    return [(t, x, sc) for t, x, sc, _, _ in _panel_text(system, w, h)]


def panel_png(system, w, h):
    buf = bytearray(w * h * 4)
    for i in range(w * h): buf[i * 4:i * 4 + 4] = b"\x1e\x1b\x2e\xff"
    r, g, b = consoles.SYSTEMS[system]["color"]
    for y in range(h // 3, h // 3 + max(2, h // 60)):
        for x in range(w // 6, w - w // 6): buf[(y * w + x) * 4:(y * w + x) * 4 + 4] = bytes((r, g, b, 255))
    for text, x, scale, y, rgb in _panel_text(system, w, h):
        pixfont.draw(buf, w, text, x, y, scale, rgb)
    return _fmt.png(w, h, bytes(buf))
