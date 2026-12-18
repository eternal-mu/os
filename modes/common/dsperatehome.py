"""DSperate as the DSi home (prototype, docs/dsperate-home.md): which backend runs the DSi Menu, what DSperate is started with, and its private NAND.

The DSi home is melonDS by default. A device that lists the `dsperate-dsi` capability (the RG DS) and has the Developer-page setting `dsi.home_backend` = dsperate runs the DSi
Menu itself (no game) on DSperate instead; every launch with a game, the DS home and the settings applets stay on melonDS. Nothing here starts a process: runtime.py does.

NAND ownership (prototype): melonDS writes its working copy in place; DSperate opens the NAND read-only and keeps changes in `<nand>.ovr` beside it. So DSperate gets its own copy
of the user's NAND and firmware (state/dsi-dsperate/), made by workcopy.py from the user's files, and the two backends never share DSi settings or DSiWare saves. The user's
files are only ever read."""
import os

import modelib

CAP = "dsperate-dsi"
BACKENDS = ("melonds", "dsperate")
SETTING = "dsi.home_backend"
WORK = "state/dsi-dsperate"                 # under <storage>/eternalos: DSperate's own NAND and firmware copies, its settings file and its saves
SAVES, STATES = f"{WORK}/saves", f"{WORK}/states"

# What we own in DSperate's settings file; every other key stays as DSperate (or the player, through its menu) left it. The handheld's own hardware (volume keys, lid, power key,
# brightness, LEDs, the clock, the headphone jack) belongs to EternalOS' daemons, so DSperate's supervisor-only takeovers are off (docs/dsperate-home.md "Hardware ownership").
INI = {"audio": {"jack": "off", "driver": "alsa"},
       "emu": {"host_backlight": "off", "host_leds": "off", "rtc_system_clock": "false", "boot_fast": "off"}}


def pick(modes, settings, caps):
    """The backend of the DSi Menu: "dsperate" only when the image has the section (the device lists `dsperate-dsi`, tools/home_gate.py), `caps` still lists it, and the setting
    (else modes.json modes.dsi.home_backend) says so. Anything else, a typo or a missing key included, is melonDS."""
    sec = (modes or {}).get("dsperate")
    if not isinstance(sec, dict) or any(c not in (caps or ()) for c in sec.get("requires") or [CAP]): return "melonds"
    want = os.environ.get("ETERNALOS_DSI_HOME_BACKEND") or (settings or {}).get(SETTING)      # the env is the bench's switch: a device run without touching the stored setting
    if want not in BACKENDS: want = ((modes.get("modes") or {}).get("dsi") or {}).get("home_backend")
    return "dsperate" if want == "dsperate" else "melonds"


def engine_for(mode, game, backend):
    """The emulator for a launch: DSperate only for the DSi Menu itself (the `dsi` home, no game). Any game, applet or cart stays on melonDS (the same backend as the DSi Menu would
    mean a mailbox, a Wi-Fi gate and a launch hook DSperate does not have: docs/dsperate-home.md "Launching from the DSi Menu")."""
    return "dsperate" if backend == "dsperate" and mode == "dsi" and game is None else None


def mode_def(modes):
    """The DSi mode entry with the working copies pointed at DSperate's own folder and no tiles (our Settings/Games tiles need melonDS' mailbox): what workcopy.py prepares."""
    d = dict(modes["modes"]["dsi"])
    d.update(workcopy=f"{WORK}/nand.bin", fwcopy=f"{WORK}/firmware.bin", tiles=[])
    return d


def home_plan(plan, backend, mode, game):
    """The return plan while the DSi home is DSperate and melonDS runs something else (the settings applet reached from HOME): HOME and Close must come back to DSperate, so the
    home is never `native` there (melonDS' own power-button reset would land in melonDS' DSi Menu)."""
    return dict(plan, native=False) if backend == "dsperate" and mode == "dsi" and game is not None and plan.get("native") else plan


def paths(modes, storage):
    root = f"{storage}/eternalos"
    return {"root": root, "work": f"{root}/{WORK}", "nand": f"{root}/{WORK}/nand.bin", "firmware": f"{root}/{WORK}/firmware.bin", "ini": f"{root}/{WORK}/dsperate.ini",
            "saves": f"{root}/{SAVES}", "states": f"{root}/{STATES}"}


def argv(modes, storage):
    """The command line: the DSi Menu from our private NAND, one Wayland window per panel. BIOS files are the user's own, read in place."""
    d, p, sec = modes["modes"]["dsi"], paths(modes, storage), modes["dsperate"]
    f = lambda role: modelib.file_path(storage, d, role)
    return [sec["binary"], "--dsi-mode", "--dual-window", "--config", p["ini"], "--bios9", f("bios9"), "--bios7", f("bios7"), "--bios9i", f("bios9i"), "--bios7i", f("bios7i"),
            "--firmware", p["firmware"], "--dsi-nand", p["nand"], "--saves", p["saves"], "--states", p["states"]]


def ini_text(base=""):
    """DSperate's settings file with our keys set and everything else kept."""
    frag = "".join(f"[{s}]\n" + "".join(f"{k} = {v}\n" for k, v in kv.items()) for s, kv in INI.items())
    return modelib.merge_ini(base if isinstance(base, str) else "", frag)


def launch_info(mode="dsi"):
    return {"mode": mode, "game": None, "title_id": "dsi-menu", "game_id": mode, "engine": "dsperate"}
