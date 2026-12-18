"""The settings schema: one table that the store validates against, `settings.schema` reports to clients, and
tools/gen-pages.py turns into the settings app's page model (settings-app/shared/pages_gen.h).
A frontend for another emulator (a DS/DSi build) reads the same table; nothing here names an emulator type.

KEYS   key -> (type, lo, hi, default)    ranges inclusive; types int | bool | str. A str key with `choices` in META takes only those.
META   key -> {label, page, quick?, restart? (read only when a game starts: the overlay offers "Restart game to apply"), choices?, choices_from?, help?}   `quick` = the quick overlay shows it.
PAGES  the v1 settings-app pages, in order; rows are setting keys or actions (a sysbridge command the app calls).
ACTIONS quick-overlay actions that are commands, not stored values."""

VOLUME_STEP = 5
SCREEN_MODES = ["fit", "fill", "matched"]

def screen_coupling(values, key, v):
    """Matched is one choice for both screens: setting either row to Matched sets both; moving one row off Matched sets the other to Fit.
    Returns the extra {key: value} changes `key = v` brings with it (applied by the store, so every frontend gets them)."""
    pair = ("screen.top.mode", "screen.bottom.mode")
    if key not in pair:
        return {}
    other = pair[1 - pair.index(key)]
    if v == "matched":
        return {other: "matched"}
    if values.get(key) == "matched" and values.get(other) == "matched":
        return {other: "fit"}
    return {}


MODES = ["3ds", "ds", "dsi", "hb", "twilight", "psp", "other"]
SETTING_REQUIRES = {"dsi.home_backend": ["dsperate-dsi"]}   # a settings row only a device with these capabilities shows (tools/gen-pages.py; the setting itself is stored everywhere, modes/common/dsperatehome.py ignores it without the capability)
MODE_REQUIRES = {"psp": ["psp-home"], "other": ["other-home"]}   # the device capabilities a home needs (modes/modes.json `requires`; tests/unit/test_homes_gate.py checks they agree): without them it is not listed, stored or started, and its row is left out of the committed pages
SWITCH_HELP = ("Its system files are not on the card yet. Add its files in Connect.", "Restart as this system. Your games and saves stay where they are.")   # the 3DS applet's Switch System line: (home missing, home present)
GAME_MODES = ["retro"]   # modes that only run one game and are no home (older consoles, docs/classic-consoles.md): `mode.switch {mode, game}` takes them, MODES (the homes) does not
CLASSIC_SCREENS = ["fit", "fill"]
USER_LANGUAGES = ["ja", "en", "fr", "de", "it", "es"]
RESOLUTIONS = ["auto", "1x", "2x", "3x", "4x"]
GFX_FILTERS = ["nearest", "smooth"]
SCREEN_MODE_HELP = ("Fit keeps the system's shape with bars around it. Fill stretches to the panel. Matched shows both screens at the same "
                    "physical size, as on the original console; choosing it on one screen sets both.")
INTEGER_HELP = ("Rounds the size down to a whole number of pixels per game pixel, for sharp edges. With Fill on one screen it applies to the "
                "other screen only.")
AUDIO_INTERPS = ["none", "linear", "cosine", "cubic"]
MIC_INPUTS = ["device", "blow", "off"]
FF_SPEEDS = ["2x", "3x", "unlimited"]
ONLINE_DS = ["off", "wiimmfi", "wiilink"]   # modes/common/wfc.py SERVICES
DSI_HOME_BACKENDS = ["melonds", "dsperate"]   # modes/common/dsperatehome.py BACKENDS (a test keeps them equal)

KEYS = {
    "display.brightness": (int, 1, 100, 100),
    "audio.volume": (int, 0, 100, 50),
    "audio.mute": (bool, None, None, False),
    "audio.volume.speaker": (int, 0, 100, 50),  # per-output levels; audio.volume is the active output's
    "audio.volume.headphones": (int, 0, 100, 30),
    "audio.mic": (bool, None, None, True),      # microphone available to 3DS games
    "dev.ssh.usb": (bool, None, None, True),    # dropbear on the USB gadget network (needs the cable): on out of the box
    "dev.ssh.wifi": (bool, None, None, False),  # also on the Wi-Fi address: off until the user turns it on
    "dev.adb.usb": (bool, None, None, False),   # adb over the USB cable (ewdbd; no adb AUTH, so off until the user turns it on)
    "connect.wifi": (bool, None, None, False),  # Connect over Wi-Fi (sysbridge/connectwifi.py): a web page served by the device, password-protected; off until the user turns it on
    "time.zone": (str, None, None, "UTC"),
    "time.format": (str, None, None, "12h"),         # 12 or 24 hour clock: no 3DS, DS or DSi screen has it; the PSP home does (docs/home-settings.md)
    "time.dateformat": (str, None, None, "mdy"),     # month-day-year, day-month-year or year-month-day: same
    # overlay (read by the quick overlay, written by the settings app)
    "overlay.enabled": (bool, None, None, True),
    "overlay.lid.close": (bool, None, None, True),    # RG DS: closing the lid closes the DS/3DS lid in the game (sleep mode); off = the system's own lid behavior
    "overlay.hotkey": (str, None, None, "default"),  # "default" = the device profile's first reserved key
    "ui.appearance": (str, None, None, "dark"),
    # screen layout and render resolution, applied live by the emulator
    "screen.top.mode": (str, None, None, "fit"),
    "screen.bottom.mode": (str, None, None, "fit"),
    "screen.integer": (bool, None, None, False),     # Integer scale: round the chosen scale down to a whole number, one switch for both screens
    "screen.swap": (bool, None, None, False),
    "gfx.resolution": (str, None, None, "auto"),
    # DS/DSi applets (docs/ds-dsi-applets.md 2); ff.* apply to every system (one shared setting)
    "gfx.filter": (str, None, None, "nearest"),
    "audio.interp": (str, None, None, "cubic"),
    "audio.mic.input": (str, None, None, "device"),  # what a game hears when audio.mic is on: every system (3DS, DS, DSi)
    "input.motion": (bool, None, None, True),        # 3DS motion controls from the device's IMU (no effect on a device whose profile has no `motion.iio`)
    "ff.key": (str, None, None, "default"),          # "default" = the device's last reserved key; never the overlay's
    "ff.speed": (str, None, None, "2x"),
    # hybrid sleep (docs/sleep.md): after this long asleep, or below this battery %, save a state and power off
    "sleep.deep_after_h": (int, 0, 72, 3),  # 0 = never
    "sleep.deep_on_battery_pct": (int, 0, 50, 10),  # 0 = never
    # which system runs (3DS or a melonDS mode) and the DS/DSi user fields (the guest firmware is written from these, never the other way round)
    "session.mode": (str, None, None, "3ds"),
    "user.language": (str, None, None, "en"),
    "user.nickname": (str, None, None, "EternalOS"),
    "user.birthday": (str, None, None, "1-1"),   # month-day, "M-D"
    "user.colour": (int, -1, 15, -1),            # the DS/DSi favorite colour 0..15; -1 = never set (the homes keep their own). Read back from the DS and DSi homes (docs/home-settings.md)
    # RetroAchievements for DS/DSi games (docs/retroachievements.md): read by modelib into the melonDS launch environment. The account token is
    # never a setting: melonDS keeps it in its own 0600 file on the data partition
    "ra.enabled": (bool, None, None, True),
    "ra.hardcore": (bool, None, None, False),
    # hardcore for the older consoles only (RetroArch's own rules, docs/classic-consoles.md); the DS/DSi/3DS rule above is a separate decision
    "ra.classic.hardcore": (bool, None, None, False),
    # crash and error reports (docs/crash-reports.md): automatic = send now, ask = keep them for the Reports page, never = keep the last 5 to read
    "reports.auto": (str, None, None, "ask"),
    # online and wireless (advanced; docs/online-play.md, docs/local-play.md). online.ds = the DS online service whose DNS goes into the guest's Wi-Fi slots
    # (modes/common/wfc.py; choices = its SERVICES, kept equal by tests/unit/test_wfc.py); localplay.enabled = discovery and sessions between EternalOS devices
    "online.ds": (str, None, None, "off"),
    "localplay.enabled": (bool, None, None, False),
    # which emulator runs the DSi Menu (docs/dsperate-home.md): melonds, or dsperate on a device that lists `dsperate-dsi`; the default is modes.json modes.dsi.home_backend
    "dsi.home_backend": (str, None, None, "melonds"),
    # older consoles (docs/classic-consoles.md): the four basic settings, applied to every console's game at launch (modes/common/retro.py)
    "classic.screen.mode": (str, None, None, "fit"),
    "classic.screen.integer": (bool, None, None, True),
    "classic.smooth": (bool, None, None, False),
    "classic.lcd": (bool, None, None, False),
    "classic.resume": (bool, None, None, True),
}

# RetroAchievements hardcore for DS and DSi (option a of docs/ra-hardcore.md): a DS or DSi game started with `ra.hardcore` on and a signed-in
# account runs in RetroArch with the RA-approved libretro melonDS DS core (modes/common/dshardcore.py); our patched melonDS stays softcore. `ra.hardcore_allowed`
# (this constant, mirrored in modes/common/modelib.py; a test keeps them equal): False removes the row and makes eternalos-mode ignore a stored `ra.hardcore`.
# 3DS has no RetroAchievements hardcore (the console is unsupported), so the 3DS applet only carries the setting for the DS and DSi games it can launch.
RA_HARDCORE_ALLOWED = True

REPORT_AUTO = ["automatic", "ask", "never"]

META = {
    "display.brightness": {"label": "Brightness", "page": None, "quick": True},
    "audio.volume": {"label": "Volume", "page": None, "quick": True},
    "audio.mute": {"label": "Mute", "page": None, "quick": True},
    "audio.mic": {"label": "Microphone", "page": None, "help": "Let 3DS games use the microphone."},
    "time.zone": {"label": "Time zone", "page": None},
    "time.format": {"label": "Clock", "page": None, "choices": ["12h", "24h"]},
    "time.dateformat": {"label": "Date order", "page": None, "choices": ["mdy", "dmy", "ymd"]},
    "dev.ssh.usb": {"label": "SSH over USB", "page": "developer", "help": "Listens only on the USB cable's network. On by default."},
    "dev.ssh.wifi": {"label": "SSH over Wi-Fi", "page": "developer", "help": "Also listens on the Wi-Fi address. Off by default."},
    "dev.adb.usb": {"label": "USB debugging (adb)", "page": "developer", "help": "Lets adb on a computer use this device over the cable. No sign-in: only for a computer you trust. Off by default."},
    "connect.wifi": {"label": "Connect over Wi-Fi", "page": "connect",
                     "help": "Open the address below in a browser on the same Wi-Fi and enter the password. The connection is not encrypted: use it only on a network you trust. Off by default."},
    "overlay.enabled": {"label": "Quick overlay", "page": "overlay", "help": "On by default."},
    "overlay.lid.close": {"label": "Sleep on lid close", "page": "overlay",
                          "help": "Closing the handheld's lid puts the game to sleep, as on a real DS or 3DS. On by default."},
    "overlay.hotkey": {"label": "Hotkey", "page": "overlay", "choices_from": "profile.reserved_keys",
                       "help": "One of this device's reserved keys."},
    "screen.top.mode": {"label": "Top screen", "page": "screen", "choices": SCREEN_MODES, "help": SCREEN_MODE_HELP},
    "screen.bottom.mode": {"label": "Bottom screen", "page": "screen", "choices": SCREEN_MODES, "help": SCREEN_MODE_HELP},
    "screen.integer": {"label": "Integer scale", "page": "screen", "help": INTEGER_HELP,
                       "gate": {"keys": ["screen.top.mode", "screen.bottom.mode"], "value": "fill", "text": "Not with Fill"}},
    "ui.appearance": {"label": "Appearance", "page": "screen", "choices": ["dark", "light"]},
    "screen.swap": {"label": "Swap screens", "page": None, "quick": True},
    "gfx.resolution": {"label": "Internal resolution", "page": "resolution", "choices": RESOLUTIONS,
                       "help": "Auto picks 1x-4x from live frame times."},
    "classic.screen.mode": {"label": "Screen", "page": "classic", "choices": CLASSIC_SCREENS,
                            "help": "Fit keeps the console's shape with black bars. Fill stretches the picture to the whole screen."},
    "classic.screen.integer": {"label": "Integer scale", "page": "classic",
                             "help": "Scale the picture by whole numbers so pixels stay square. Works with Fit. Not with Fill."},
    "classic.smooth": {"label": "Smoothing", "page": "classic", "help": "Soften the picture when it is scaled up. Off keeps hard pixels."},
    "classic.lcd": {"label": "Handheld LCD look", "page": "classic", "help": "A faint pixel grid like the original Game Boy and Game Boy Advance screens. Other consoles are not changed."},
    "classic.resume": {"label": "Save on exit", "page": "classic", "help": "Keep your place when you leave a game and pick it up again next time. Off starts every game fresh."},
    "gfx.filter": {"label": "Filter", "page": "display", "choices": GFX_FILTERS,
                   "help": "Nearest keeps hard pixels. Smooth softens scaled pictures."},
    "audio.interp": {"label": "Sound quality", "page": "audio", "choices": AUDIO_INTERPS,
                     "help": "Smoothing for the original sound chip. Cubic sounds best; None is the original."},
    "input.motion": {"label": "Motion controls", "page": "overlay", "help": "Tilt and turn the console in games that use motion. Off holds the console still."},
    "audio.mic.input": {"label": "Microphone", "page": "audio", "choices": MIC_INPUTS,
                        "help": "What games hear when they use the microphone: the device's, a steady blow noise, or silence."},
    "ff.key": {"label": "Fast forward key", "page": "controls", "choices_from": "profile.reserved_keys",
               "help": "Hold to speed up. One of this device's reserved keys, not the overlay's."},
    "ff.speed": {"label": "Fast forward speed", "page": "controls", "choices": FF_SPEEDS,
                 "help": "How fast the game runs while the key is held."},
    "sleep.deep_after_h": {"label": "Deep sleep after (hours)", "page": None, "help": "0 = never. Then the game state is saved and the console powers off."},
    "sleep.deep_on_battery_pct": {"label": "Deep sleep below battery %", "page": None, "help": "0 = never."},
    "session.mode": {"label": "System", "page": None, "choices": MODES, "help": "The system that starts at power-on: the last one used."},
    "user.language": {"label": "Language", "page": None, "choices": USER_LANGUAGES},
    "user.nickname": {"label": "Nickname", "page": None, "help": "Up to 10 characters."},
    "user.birthday": {"label": "Birthday", "page": None, "help": "Month-day, e.g. 3-14."},
    "user.colour": {"label": "Favorite color", "page": None, "help": "The color the DS and DSi menus use. Set from those menus."},
    "ra.enabled": {"label": "Achievements", "page": None, "restart": True, "help": "Track RetroAchievements in DS, DSi, PSP and classic console games. Takes effect when the game starts."},
    "reports.auto": {"label": "Send crash reports", "page": "crashes", "choices": REPORT_AUTO,
                     "help": "When EternalOS or an emulator crashes, or an install fails. Names, paths and addresses are removed first. Ask each time keeps reports here until you choose."},
    "online.ds": {"label": "Online service", "page": None, "restart": True, "choices": ONLINE_DS,
                  "help": "Where DS games go online. Off keeps them offline. Takes effect when the game starts. Community servers have their own rules; use at your own risk."},
    "dsi.home_backend": {"label": "DSi home emulator", "page": None, "choices": DSI_HOME_BACKENDS,
                         "help": "Experimental. Which emulator runs the DSi Menu: melonDS, or DSperate, which is faster but a prototype. Games, DS mode and these pages stay on melonDS. Takes effect when the DSi Menu next starts. DSi settings and DSiWare saves are kept separately for each."},
    "localplay.enabled": {"label": "Local wireless", "page": None,
                          "help": "Find other EternalOS devices on the same Wi-Fi and play DS or 3DS games together. Off by default; opens network ports only while a session runs."},
    "ra.classic.hardcore": {"label": "Hardcore (classic)", "page": None,
                            "help": "For classic console games: no loading saved states, cheats, rewind or slow motion while you play. Turning it on restarts the game. Off by default."},
    "ra.hardcore": {"label": "Hardcore", "page": None,
                    "help": "DS and DSi games from the Games list and PSP games: no loading states, cheats, rewind or slow motion, and points count as hardcore. Games started from a DS or DSi menu stay normal. Off by default."},
}
CHOICE_LABELS = {"melonds": "melonDS", "dsperate": "DSperate", "bug": "Bug", "display": "Screens or picture", "controller": "Controller", "wont_start": "Game won't start",
                 "crash": "Crash", "other": "Something else",
                 "fit": "Fit", "fill": "Fill", "matched": "Matched", "auto": "Auto",
                 "1x": "1x", "2x": "2x", "3x": "3x", "4x": "4x",
                 "nearest": "Nearest", "smooth": "Smooth", "none": "None", "linear": "Linear", "cosine": "Cosine", "cubic": "Cubic",
                 "automatic": "Automatically", "ask": "Ask each time", "never": "Never",
                 "device": "Device mic", "blow": "Blow", "wiimmfi": "Wiimmfi", "wiilink": "WiiLink WFC", "off": "Off", "unlimited": "Unlimited", "stable": "Stable", "beta": "Beta"}

# RetroAchievements rows (docs/retroachievements.md): one definition for the DS and DSi applets' Controls page and the 3DS applet's Overlay page.
# ra.* is answered by melonDS's mailbox in the DS applets and by sysbridge (ra.py) in the 3DS applet; the password never reaches a log either way.
RA_ROWS = [
        {"kind": "info", "cmd": "ra.status", "field": "text", "label": "Account", "help": "Your RetroAchievements account and progress in the running game. One sign-in covers DS, DSi and classic console games."},
        {"kind": "action", "cmd": "ra.login", "label": "Sign in", "prompt": ["user", "password"],
         "help": "Sign in once with your RetroAchievements username and password. Only a login token is kept, never the password."},
        {"kind": "action", "cmd": "ra.logout", "label": "Sign out", "confirm": True, "help": "Forget this account on this card."},
        {"kind": "setting", "key": "ra.enabled"},
        {"kind": "setting", "key": "ra.hardcore"},
        {"kind": "setting", "key": "ra.classic.hardcore"},
]


def ra_rows(allowed=None):
    """RA_ROWS with the DS/DSi Hardcore row only while hardcore is allowed (`ra.hardcore_allowed`)."""
    on = RA_HARDCORE_ALLOWED if allowed is None else allowed
    return [r for r in RA_ROWS if on or r.get("key") != "ra.hardcore"]

# Page keys for the 3DS applet (settings-app/shared/applet.c, tools/gen-pages.py -> applet_text_gen.h): `tile` + `help` make the page a home tile (the tile name may break its line with \n),
# `menu` lists the page's rows in display order (a row index, or [index, name] when the applet names the row differently): each shows the row's label in Title Case and its `help`
# (the row's own, else its setting key's in META). A row left out of `menu` is not listed (the info rows that feed the hero row).
# row kinds: setting (a KEYS key; its type and range come from KEYS/META) | info (a read-only field of a command's reply; `lazy` =
# only filled by an action's reply, never fetched on its own) | choice / toggle (a command that sets `arg`, current value read from
# `read` = [command, field]) | action (a command; `confirm` asks first, `prompt` asks for those fields, `show` = reply field to display)
PAGES = [
    {"id": "updates", "title": "Updates", "tile": "Updates", "help": "Check for updates, install one or go back a version.", "menu": [5, 3, 4, [2, "What's New"], 7, 8, 9], "rows": [
        {"kind": "info", "cmd": "ota.status", "field": "version", "label": "EternalOS version"},
        {"kind": "info", "cmd": "ota.status", "field": "state", "label": "State"},
        {"kind": "info", "cmd": "ota.check", "field": "notes", "label": "Changelog", "lazy": True, "help": "See what changed in the latest update."},
        {"kind": "choice", "cmd": "ota.channel", "arg": "channel", "read": ["ota.status", "channel"],
         "choices": ["stable", "beta"], "label": "Update channel", "help": "Stable gets tested releases. Beta gets new features sooner and may have bugs."},
        {"kind": "toggle", "cmd": "ota.auto", "arg": "enabled", "read": ["ota.status", "auto"], "label": "Automatic updates", "help": "Download updates while the system is charging. You are always asked before one is applied."},
        {"kind": "action", "cmd": "ota.check", "label": "Check for updates", "help": "Look for a newer version of EternalOS. This won't install it."},
        {"kind": "action", "cmd": "update.start", "label": "Install update", "help": "Save and close your game and plug in power before installing."},
        {"kind": "action", "cmd": "ota.rollback", "label": "Roll back", "confirm": True, "help": "Go back to the version installed before the last update. Games and save data are kept."},
        {"kind": "info", "cmd": "hbmenu.status", "field": "summary", "label": "Homebrew Launcher", "help": "The launcher in the 3DS apps home. A newer version shows here once it has been checked to work."},
        {"kind": "action", "cmd": "hbmenu.update", "label": "Update Homebrew Launcher", "show": "message", "help": "Install the newer Homebrew Launcher. The 3DS apps home cannot be open. The old one is kept."},
    ]},
    {"id": "overlay", "title": "Overlay", "tile": "Overlay", "help": "Save states, screenshots and quick options during a game.", "menu": [[0, "Overlay"], 1, 2, 3, 4, 5, 6, 7, 8, 11], "rows": [
        {"kind": "setting", "key": "overlay.enabled", "help": "Allow the overlay to open during games."},
        {"kind": "setting", "key": "overlay.hotkey", "help": "Press these buttons together during a game to open the overlay."},
        {"kind": "setting", "key": "overlay.lid.close"},
        *ra_rows(),
        # Microphone for 3DS games (the DS applets list the same key on their Audio page) and motion controls (no effect on a device without an IMU: the page
        # model is compiled into the applet, so a row cannot be hidden per device yet).
        # The 3DS home stays at seven tiles, so these live on the Overlay page (the only controls-like page) instead of a page of their own.
        {"kind": "setting", "key": "audio.mic.input"},
        {"kind": "setting", "key": "input.motion"},
        {"kind": "action", "cmd": "@page", "arg": "classic", "label": "Classic consoles", "help": "Settings for older console games: screen, smoothing and saving."},   # a sub-page, not a home tile
    ]},
    {"id": "screen", "title": "Screen", "tile": "Screen", "help": "How each screen's picture fits the panel.", "menu": [[0, "Upper Screen"], [1, "Lower Screen"], 2, 3], "rows": [
        {"kind": "setting", "key": "screen.top.mode"},
        {"kind": "setting", "key": "screen.bottom.mode"},
        {"kind": "setting", "key": "screen.integer"},
        {"kind": "setting", "key": "ui.appearance", "help": "Choose a color theme for Settings and the overlay."},
    ]},
    {"id": "resolution", "title": "Internal resolution", "tile": "Internal\nResolution", "help": "Render 3D games at a higher resolution than the original hardware.", "menu": [0], "rows": [
        {"kind": "setting", "key": "gfx.resolution", "help": "How sharp 3D games look. Auto picks 1x to 4x from live frame times."},
    ]},
    {"id": "report", "title": "Report a problem", "open": "report.begin", "tile": "Report a\nProblem", "help": "Send a report to the developers. You can leave out screenshots.", "menu": [0, 1, 2, 3], "rows": [   # `open`: sent when the page opens (screenshots)
        {"kind": "action", "cmd": "report.send", "label": "Send report", "prompt": ["note"], "show": "message", "help": "Describe the problem and send the report. Game names, Wi-Fi names and addresses are removed first."},
        {"kind": "choice", "cmd": "report.category", "arg": "category", "read": ["report.status", "category"],
         "choices": ["bug", "display", "controller", "wont_start", "crash", "other"], "label": "Category", "help": "What kind of problem this is."},
        {"kind": "toggle", "cmd": "report.screenshots", "arg": "enabled", "read": ["report.status", "screenshots"], "label": "Include screenshots", "help": "Attach a picture of both screens from when this page opened."},
        {"kind": "info", "cmd": "report.status", "field": "queued_text", "label": "Waiting to send", "help": "Reports saved until Wi-Fi is on."},
    ]},
    {"id": "developer", "title": "Developer", "tile": "Developer", "help": "Advanced tools for connecting a computer to this device.", "menu": [0, 1, 2, [3, "adb Status"], 4, 5, 6, 7, 8, 9], "rows": [
        {"kind": "setting", "key": "dev.ssh.usb"},
        {"kind": "setting", "key": "dev.ssh.wifi"},
        {"kind": "setting", "key": "dev.adb.usb"},
        {"kind": "info", "cmd": "dev.adb", "field": "state", "label": "adb", "help": "Whether adb is running. It has no sign-in, so turn it off when you are done."},
        {"kind": "info", "cmd": "dev.status", "field": "addresses", "label": "Addresses", "help": "Addresses for SSH. Connect as root to one of these."},
        {"kind": "action", "cmd": "dev.password", "label": "Show password", "show": "password", "help": "Reveal this device's SSH password. Keys in /storage/.ssh also work."},
        {"kind": "action", "cmd": "dev.password.new", "label": "New password", "confirm": True, "show": "password", "help": "Make a new random password. The old one stops working."},
        {"kind": "info", "cmd": "dev.status", "field": "fingerprint", "label": "Host key", "help": "Check this fingerprint the first time you connect."},
        {"kind": "setting", "key": "localplay.enabled"},
        {"kind": "action", "cmd": "@page", "arg": "connect", "label": "Connect over Wi-Fi", "help": "Manage this device from a browser on the same Wi-Fi, with a password."},   # a sub-page, not a home tile
    ]},
    {"id": "about", "title": "About", "tile": "About", "help": "Version, device, software licenses, and your save backups.", "menu": [[0, "System Version"], 1, 2, 3, 4, 5, 6, 7, 8, 9], "rows": [
        {"kind": "info", "cmd": "about.get", "field": "version", "label": "EternalOS version", "help": "Installed system version."},
        {"kind": "info", "cmd": "about.get", "field": "device", "label": "Device", "help": "Device running EternalOS."},
        {"kind": "action", "cmd": "about.licences", "label": "Open-source licenses", "show": "text", "help": "Open-source software in this system and its licenses."},
        {"kind": "info", "cmd": "saves.list", "field": "summary", "label": "Backups", "help": "The last 5 backups, newest first: number, date, version, size."},
        {"kind": "action", "cmd": "saves.backup", "label": "Back up now", "show": "message", "help": "Copy all your saves into a new backup."},
        {"kind": "action", "cmd": "saves.restore", "label": "Restore backup", "confirm": True, "prompt": ["number"], "show": "message", "help": "Put a backup's saves back. Type its number from the list. Your current saves are kept in a backup first."},
        {"kind": "action", "cmd": "saves.export", "label": "Export to card", "show": "message", "help": "Write all your saves to transfer/saves-export.zip on the card."},
        {"kind": "action", "cmd": "saves.import", "label": "Import from card", "confirm": True, "show": "message", "help": "Load saves from transfer/saves-import.zip on the card. Your current saves are kept in a backup first."},
        {"kind": "action", "cmd": "@page", "arg": "crashes", "label": "Crash reports", "help": "Choose whether crashes and install errors are sent to the developers, and look at the ones waiting."},   # `@page`: open the page whose id is `arg` (a sub-page, not a home tile)
        {"kind": "action", "cmd": "@page", "arg": "switch", "label": "Switch System", "help": "Choose another system. Save your game before switching."},
    ]},
    {"id": "crashes", "title": "Crash reports", "menu": [[0, "Crash Reports"], 1, 2, 3, 4, 5, 6, 7], "rows": [
        {"kind": "setting", "key": "reports.auto"},
        {"kind": "info", "cmd": "crashes.status", "field": "waiting_text", "label": "Waiting for you", "help": "How many reports are waiting for you to send or delete."},
        {"kind": "info", "cmd": "crashes.status", "field": "next", "label": "Next report", "help": "What the oldest waiting report is about."},
        {"kind": "action", "cmd": "crashes.show", "label": "View details", "show": "text", "help": "What the next report says. Names, paths and addresses are already removed."},
        {"kind": "action", "cmd": "crashes.send", "label": "Send it", "show": "message", "help": "Send the next report to the developers."},
        {"kind": "action", "cmd": "crashes.delete", "label": "Delete it", "confirm": True, "help": "Delete the next report without sending it."},
        {"kind": "action", "cmd": "crashes.send_all", "label": "Send all", "confirm": True, "show": "message", "help": "Send every waiting report."},
        {"kind": "action", "cmd": "crashes.delete_all", "label": "Delete all", "confirm": True, "help": "Delete every waiting report."},
    ]},
    # One row per home, in MODES order. `val` is the value of request field `arg`. The applet leaves out the running home and greys a home that
    # `homes.status` says is off (settings-app/shared/applet.c); the DS and DSi applets build the same list natively (DS_PAGES note below).
    {"id": "switch", "title": "Switch System", "rows": [
        {"kind": "action", "cmd": "mode.switch", "arg": "mode", "val": m, "label": label, "confirm": True}
        for m, label in (("3ds", "3DS"), ("ds", "DS"), ("dsi", "DSi"), ("hb", "3DS apps"), ("twilight", "TWiLight Menu++"), ("psp", "PSP"), ("other", "Other"))
    ]},
    # Connect over Wi-Fi (docs/connect-wifi.md): reached from Developer; the address rows show the .local name and the IP, the password is shown once.
    {"id": "connect", "title": "Connect over Wi-Fi", "menu": [0, 1, 2, 3, 4], "rows": [
        {"kind": "setting", "key": "connect.wifi"},
        {"kind": "info", "cmd": "connect.status", "field": "address_name", "label": "Address", "help": "Open this in a browser on the same Wi-Fi."},
        {"kind": "info", "cmd": "connect.status", "field": "address_ip", "label": "Address by IP", "help": "Use this one if the name above does not open."},
        {"kind": "action", "cmd": "connect.password", "label": "Show password", "show": "password", "help": "Shown once after the first time you turn this on. Choose New Password to get another."},
        {"kind": "action", "cmd": "connect.password.new", "label": "New password", "confirm": True, "show": "password", "help": "Make a new random password. The old one stops working and open sessions end."},
    ]},
    # Older consoles (docs/classic-consoles.md): reached from the controls-like page (3DS: Overlay, DS/DSi: Controls); a sub-page, not a home tile.
    {"id": "classic", "title": "Classic consoles", "menu": [0, 1, 2, 3, 4, 5, 6], "rows": [
        {"kind": "setting", "key": "classic.screen.mode"},
        {"kind": "setting", "key": "classic.screen.integer"},
        {"kind": "setting", "key": "classic.smooth"},
        {"kind": "setting", "key": "classic.lcd"},
        {"kind": "setting", "key": "classic.resume"},
        {"kind": "info", "cmd": "classic.status", "field": "found", "label": "Games found", "help": "How many games each older console has on the card."},
        {"kind": "info", "cmd": "classic.status", "field": "bios", "label": "Needs BIOS", "help": "Consoles whose games need a BIOS file you have not added yet. Add it with EternalOS Connect."},
    ]},
]

# The DS and DSi applets' pages (docs/ds-dsi-applets.md 2); one table for both modes. Switch System is not here: it is native UI over
# mode.current / mode.switch. Same row kinds as PAGES. tools/gen-pages.py -> settings-app/nds/source/pages_ds_gen.c.
DS_PAGES = [
    {"id": "display", "title": "Display", "rows": [
        {"kind": "setting", "key": "screen.top.mode", "label": "Upper Screen",
         "help": SCREEN_MODE_HELP},
        {"kind": "setting", "key": "screen.bottom.mode", "label": "Lower Screen", "help": SCREEN_MODE_HELP},
        {"kind": "setting", "key": "screen.integer"},
        {"kind": "setting", "key": "gfx.resolution", "label": "3D Resolution",
         "help": "Draw 3D at a higher resolution than the original hardware. Auto picks 1x-4x from live frame times."},
        {"kind": "setting", "key": "gfx.filter"},
        {"kind": "setting", "key": "ui.appearance", "help": "Color theme for Settings and the overlay, in every system."},
    ]},
    {"id": "audio", "title": "Audio", "rows": [
        {"kind": "setting", "key": "audio.interp"},
        {"kind": "setting", "key": "audio.mic.input"},
    ]},
    {"id": "controls", "title": "Controls", "rows": [
        {"kind": "setting", "key": "overlay.enabled", "label": "Overlay", "help": "Allow the overlay to open during games."},
        {"kind": "setting", "key": "overlay.hotkey", "label": "Overlay Hotkey", "help": "Press these together to open the overlay."},
        {"kind": "setting", "key": "ff.key"},
        {"kind": "setting", "key": "ff.speed"},
        *ra_rows(),
        {"kind": "action", "cmd": "@page", "arg": "classic", "label": "Classic consoles", "help": "Settings for NES, SNES, Game Boy, GBA, Genesis, PlayStation and other older consoles."},
    ]},
    {"id": "updates", "title": "Updates", "rows": [
        {"kind": "action", "cmd": "ota.check", "label": "Check for updates", "help": "Look for a newer version of EternalOS. This won't install it."},
        {"kind": "action", "cmd": "update.start", "label": "Install update", "confirm": True, "help": "Choose Check for updates first. Save and close your game and plug in power before installing."},
        {"kind": "choice", "cmd": "ota.channel", "arg": "channel", "read": ["ota.status", "channel"],
         "choices": ["stable", "beta"], "label": "Update channel",
         "help": "Stable gets tested releases. Beta gets new features sooner and may have bugs."},
        {"kind": "toggle", "cmd": "ota.auto", "arg": "enabled", "read": ["ota.status", "auto"], "label": "Automatic updates", "help": "Download while charging. You are always asked before one is applied."},
        {"kind": "info", "cmd": "ota.check", "field": "notes", "label": "What's new", "lazy": True, "help": "What changed in the latest version. Choose Check for updates first."},
        {"kind": "action", "cmd": "ota.rollback", "label": "Roll back", "confirm": True, "help": "Go back to the version before the last update. Games and saves are kept."},
    ]},
    {"id": "report", "title": "Report a problem", "rows": [
        {"kind": "action", "cmd": "report.collect", "label": "Collect logs", "confirm": True, "show": "path",
         "help": "Save logs and settings to one file. Review it before sharing."},
        {"kind": "action", "cmd": "report.last", "label": "Where is my report?", "show": "path", "help": "Shows where the latest report file is."},
    ]},
    {"id": "developer", "title": "Developer", "rows": [
        {"kind": "setting", "key": "dev.ssh.usb"},
        {"kind": "setting", "key": "dev.ssh.wifi"},
        {"kind": "setting", "key": "dev.adb.usb"},
        {"kind": "setting", "key": "online.ds"},
        {"kind": "setting", "key": "dsi.home_backend"},
        {"kind": "setting", "key": "localplay.enabled"},
        {"kind": "info", "cmd": "localplay.status", "field": "text", "label": "Nearby", "help": "Other EternalOS devices on this Wi-Fi that are hosting."},
        {"kind": "info", "cmd": "dev.status", "field": "addresses", "label": "Addresses", "help": "Addresses for SSH. Connect as root to one of these."},
        {"kind": "action", "cmd": "dev.password", "label": "Show password", "show": "password", "help": "Reveal this device's SSH password."},
        {"kind": "action", "cmd": "dev.password.new", "label": "New password", "confirm": True, "show": "password",
         "help": "Make a new random password. The old one stops working."},
        {"kind": "action", "cmd": "@page", "arg": "connect", "label": "Connect over Wi-Fi", "help": "Manage this device from a browser on the same Wi-Fi."},
    ]},
    {"id": "about", "title": "About", "rows": [
        {"kind": "info", "cmd": "about.get", "field": "version", "label": "EternalOS version", "help": "The installed EternalOS release."},
        {"kind": "info", "cmd": "about.get", "field": "system", "label": "System", "help": "Name, language and the other settings of this system are in its own Settings."},
        {"kind": "info", "cmd": "about.get", "field": "files", "label": "System files", "help": "See whether this system uses your own files or the built-in ones."},
        {"kind": "action", "cmd": "about.licences", "label": "Open-source licenses", "show": "text", "help": "Open-source software and its licenses."},
        {"kind": "info", "cmd": "saves.list", "field": "summary", "label": "Backups",
         "help": "Saves are copied here before every update. Newest first: number, date, version, size. The last 5 are kept."},
        {"kind": "action", "cmd": "saves.backup", "label": "Back up now", "show": "message", "help": "Copy all your saves into a new backup."},
        {"kind": "action", "cmd": "saves.restore", "label": "Restore backup", "confirm": True, "prompt": ["number"], "show": "message",
         "help": "Put a backup's saves back. Enter its number from the list. Your current saves are kept in a backup first."},
        {"kind": "action", "cmd": "saves.export", "label": "Export to card", "show": "message",
         "help": "Write all your saves to one file, transfer/saves-export.zip on the card, to copy to a computer."},
        {"kind": "action", "cmd": "saves.import", "label": "Import from card", "confirm": True, "show": "message",
         "help": "Load saves from transfer/saves-import.zip on the card. Your current saves are kept in a backup first."},
        {"kind": "action", "cmd": "@page", "arg": "crashes", "label": "Crash reports", "help": "Choose whether crashes and install errors are sent to the developers, and look at the ones waiting."},
    ]},
    {"id": "crashes", "title": "Crash reports", "rows": [
        {"kind": "setting", "key": "reports.auto"},
        {"kind": "info", "cmd": "crashes.status", "field": "waiting_text", "label": "Waiting for you"},
        {"kind": "info", "cmd": "crashes.status", "field": "next", "label": "Next report"},
        {"kind": "action", "cmd": "crashes.show", "label": "View details", "show": "text", "help": "What the next report says. Names, paths and addresses are already removed."},
        {"kind": "action", "cmd": "crashes.send", "label": "Send it", "show": "message"},
        {"kind": "action", "cmd": "crashes.delete", "label": "Delete it", "confirm": True},
        {"kind": "action", "cmd": "crashes.send_all", "label": "Send all", "confirm": True, "show": "message"},
        {"kind": "action", "cmd": "crashes.delete_all", "label": "Delete all", "confirm": True},
    ]},
    {"id": "connect", "title": "Connect over Wi-Fi", "rows": [
        {"kind": "setting", "key": "connect.wifi"},
        {"kind": "info", "cmd": "connect.status", "field": "address_name", "label": "Address", "help": "Open this in a browser on the same Wi-Fi."},
        {"kind": "info", "cmd": "connect.status", "field": "address_ip", "label": "Address by IP", "help": "Use this one if the name above does not open."},
        {"kind": "action", "cmd": "connect.password", "label": "Show password", "show": "password",
         "help": "Shown once after the first time you turn this on. Choose New password to get another."},
        {"kind": "action", "cmd": "connect.password.new", "label": "New password", "confirm": True, "show": "password",
         "help": "Make a new random password. The old one stops working and open sessions end."},
    ]},
    # Older consoles (docs/classic-consoles.md): reached from the controls-like page (3DS: Overlay, DS/DSi: Controls); a sub-page, not a home tile.
    {"id": "classic", "title": "Classic consoles", "rows": [
        {"kind": "setting", "key": "classic.screen.mode"},
        {"kind": "setting", "key": "classic.screen.integer"},
        {"kind": "setting", "key": "classic.smooth"},
        {"kind": "setting", "key": "classic.lcd"},
        {"kind": "setting", "key": "classic.resume"},
        {"kind": "info", "cmd": "classic.status", "field": "found", "label": "Games found", "help": "How many games each older console has on the card."},
        {"kind": "info", "cmd": "classic.status", "field": "bios", "label": "Needs BIOS", "help": "Consoles whose games need a BIOS file you have not added yet. Add it with EternalOS Connect."},
    ]},
]

# quick overlay: commands (not stored values) it offers beside the `quick` settings
ACTIONS = [
    {"id": "wifi.enable", "label": "Wi-Fi", "kind": "toggle", "quick": True},
    {"id": "power.sleep", "label": "Sleep", "kind": "action", "quick": True},
    {"id": "home.return", "label": "Return to HOME", "kind": "action", "quick": True, "handled_by": "overlay"},
]
