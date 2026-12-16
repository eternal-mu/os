"""The settings schema: one table that the store validates against, `settings.schema` reports to clients, and
tools/gen-pages.py turns into the settings app's page model (settings-app/shared/pages_gen.h).
A frontend for another emulator (a DS/DSi build) reads the same table; nothing here names an emulator type.

KEYS   key -> (type, lo, hi, default)    ranges inclusive; types int | bool | str. A str key with `choices` in META takes only those.
META   key -> {label, page, quick?, choices?, choices_from?, help?}   `quick` = the quick overlay shows it.
PAGES  the v1 settings-app pages, in order; rows are setting keys or actions (a sysbridge command the app calls).
ACTIONS quick-overlay actions that are commands, not stored values."""

SCREEN_MODES = ["original", "fill", "integer"]
RESOLUTIONS = ["auto", "1x", "2x", "3x", "4x"]

KEYS = {
    "display.brightness": (int, 1, 100, 100),
    "audio.volume": (int, 0, 100, 50),
    "audio.mute": (bool, None, None, False),
    "time.zone": (str, None, None, "UTC"),
    # overlay (read by the quick overlay, written by the settings app)
    "overlay.enabled": (bool, None, None, False),
    "overlay.hotkey": (str, None, None, "default"),  # "default" = the device profile's first reserved key
    "ui.appearance": (str, None, None, "dark"),
    # screen layout and render resolution, applied live by the emulator
    "screen.top.mode": (str, None, None, "original"),
    "screen.bottom.mode": (str, None, None, "original"),
    "screen.swap": (bool, None, None, False),
    "gfx.resolution": (str, None, None, "auto"),
    # RetroAchievements (the token is not a setting: ra.* commands keep it in its own 0600 file)
    "ra.hardcore": (bool, None, None, False),
}

META = {
    "display.brightness": {"label": "Brightness", "page": None, "quick": True},
    "audio.volume": {"label": "Volume", "page": None, "quick": True},
    "audio.mute": {"label": "Mute", "page": None, "quick": True},
    "time.zone": {"label": "Time zone", "page": None},
    "overlay.enabled": {"label": "Quick overlay", "page": "overlay", "help": "Off by default."},
    "overlay.hotkey": {"label": "Hotkey", "page": "overlay", "choices_from": "profile.reserved_keys",
                       "help": "One of this device's reserved keys."},
    "screen.top.mode": {"label": "Top screen", "page": "screen", "choices": SCREEN_MODES,
                        "help": "Original keeps the 3DS aspect (letterboxed), Fill stretches, Integer uses whole-number scaling."},
    "screen.bottom.mode": {"label": "Bottom screen", "page": "screen", "choices": SCREEN_MODES},
    "ui.appearance": {"label": "Appearance", "page": "screen", "choices": ["dark", "light"]},
    "screen.swap": {"label": "Swap screens", "page": None, "quick": True},
    "gfx.resolution": {"label": "Internal resolution", "page": "resolution", "choices": RESOLUTIONS,
                       "help": "Auto picks 1x-4x from live frame times."},
    "ra.hardcore": {"label": "Hardcore mode", "page": "ra"},
}
CHOICE_LABELS = {"original": "Original", "fill": "Fill", "integer": "Integer", "auto": "Auto",
                 "1x": "1x", "2x": "2x", "3x": "3x", "4x": "4x"}

# row kinds: setting (a KEYS key; its type and range come from KEYS/META) | info (a read-only field of a command's reply; `lazy` =
# only filled by an action's reply, never fetched on its own) | choice / toggle (a command that sets `arg`, current value read from
# `read` = [command, field]) | action (a command; `confirm` asks first, `prompt` asks for those fields, `show` = reply field to display)
PAGES = [
    {"id": "updates", "title": "Updates", "rows": [
        {"kind": "info", "cmd": "ota.status", "field": "version", "label": "ds-os version"},
        {"kind": "info", "cmd": "ota.status", "field": "state", "label": "State"},
        {"kind": "info", "cmd": "ota.check", "field": "notes", "label": "Changelog", "lazy": True},
        {"kind": "choice", "cmd": "ota.channel", "arg": "channel", "read": ["ota.status", "channel"],
         "choices": ["stable", "beta"], "label": "Channel"},
        {"kind": "toggle", "cmd": "ota.auto", "arg": "enabled", "read": ["ota.status", "auto"], "label": "Automatic updates"},
        {"kind": "action", "cmd": "ota.check", "label": "Check for update"},
        {"kind": "action", "cmd": "ota.apply", "label": "Install update"},
        {"kind": "action", "cmd": "ota.rollback", "label": "Roll back", "confirm": True},
    ]},
    {"id": "overlay", "title": "Overlay", "rows": [
        {"kind": "setting", "key": "overlay.enabled"},
        {"kind": "setting", "key": "overlay.hotkey"},
    ]},
    {"id": "ra", "title": "RetroAchievements", "rows": [
        {"kind": "info", "cmd": "ra.status", "field": "user", "label": "Signed in as"},
        {"kind": "action", "cmd": "ra.login", "label": "Sign in", "prompt": ["user", "password"]},
        {"kind": "action", "cmd": "ra.logout", "label": "Sign out"},
        {"kind": "setting", "key": "ra.hardcore"},
    ]},
    {"id": "screen", "title": "Screen", "rows": [
        {"kind": "setting", "key": "screen.top.mode"},
        {"kind": "setting", "key": "screen.bottom.mode"},
        {"kind": "setting", "key": "ui.appearance"},
    ]},
    {"id": "resolution", "title": "Internal resolution", "rows": [
        {"kind": "setting", "key": "gfx.resolution"},
    ]},
    {"id": "report", "title": "Report a problem", "rows": [
        {"kind": "action", "cmd": "report.collect", "label": "Collect logs", "show": "path"},
    ]},
    {"id": "about", "title": "About", "rows": [
        {"kind": "info", "cmd": "about.get", "field": "version", "label": "ds-os version"},
        {"kind": "info", "cmd": "about.get", "field": "device", "label": "Device"},
        {"kind": "action", "cmd": "about.licences", "label": "Open-source licences", "show": "text"},
    ]},
]

# quick overlay: commands (not stored values) it offers beside the `quick` settings
ACTIONS = [
    {"id": "wifi.enable", "label": "Wi-Fi", "kind": "toggle", "quick": True},
    {"id": "power.sleep", "label": "Sleep", "kind": "action", "quick": True},
    {"id": "home.return", "label": "Return to HOME", "kind": "action", "quick": True, "handled_by": "overlay"},
]
