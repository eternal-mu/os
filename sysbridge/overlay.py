"""Rows of the quick overlay, built from the settings schema (`quick` flags and ACTIONS) so a frontend never hard-codes them.
`overlay.rows` returns them in the approved order; any extra `quick` key or action the schema gains shows up before "Return to HOME".
The rows carry everything a frontend needs to draw and drive them, so Azahar's overlay and a later melonDS one share one model.

Row fields: id, kind (primary|slots|cheats|toggle|action|slider|choice), label, icon, help, src (setting|cmd|native), and per src:
  setting: key (or keys, written together; the first is read), min/max/steps (slider), choices [{value,label,help?}]
  cmd:     cmd, arg (toggle: the bool field it sets), read [cmd, field] (current value), confirm (ask first)
  native:  handled by the emulator frontend itself (resume, save/load/delete state, cheats, fast forward, screenshot, return to HOME)."""

from schema import VOLUME_STEP

# Screen mode and resolution are shown in the overlay (Kyle 12-15 approved list) although the schema does not flag them `quick`.
# Drop this set once schema.py flags them.
EXTRA_QUICK = ("screen.top.mode", "screen.bottom.mode", "gfx.resolution")

SLIDER_STEPS = 5
HIDDEN = ("audio.mute",)  # flagged quick in the schema, but the approved row list has no Mute (volume 0 is the same)
ICONS = {"display.brightness": "light", "display.brightness.top": "light", "display.brightness.bottom": "light",
         "audio.volume": "volume", "audio.mute": "volume", "screen.swap": "swap", "gfx.resolution": "res",
         "wifi.enable": "wifi", "power.sleep": "sleep", "home.return": "home"}
HELP = {"screen.mode": "Choose how both pictures fit.", "gfx.resolution": "Change the rendering resolution.",
        "display.brightness": "Adjust the screen brightness now.", "display.brightness.top": "Adjust the upper screen now.",
        "display.brightness.bottom": "Adjust the lower screen now.", "audio.volume": "Adjust the volume now.",
        "audio.mute": "Silence the sound.", "screen.swap": "Switch the upper and lower pictures.",
        "wifi.enable": "Turn the wireless connection on or off.", "power.sleep": "Suspend the system until you wake it.",
        "home.return": "Close the game and return to the HOME Menu."}
LABELS = {"display.brightness.top": "Upper brightness", "display.brightness.bottom": "Lower brightness"}

NATIVE_FIRST = [
    {"id": "resume", "kind": "primary", "label": "Resume", "icon": "resume", "help": "Close the overlay and continue.", "src": "native"},
    {"id": "state.save", "kind": "slots", "label": "Save state", "icon": "states", "help": "Save this moment so you can return to it later.", "src": "native"},
    {"id": "state.load", "kind": "slots", "label": "Load state", "icon": "load", "help": "Continue from a saved moment.", "src": "native"},
    {"id": "state.delete", "kind": "slots", "label": "Delete state", "icon": "states", "help": "Erase a saved state.", "src": "native"},
    {"id": "cheats", "kind": "cheats", "label": "Cheats", "icon": "settings", "help": "Turn this game's cheat codes on or off.", "src": "native"},
    {"id": "fast.forward", "kind": "toggle", "label": "Fast forward", "icon": "fast", "src": "native",
     "help": "Run faster until you turn it off."},
    {"id": "screenshot", "kind": "action", "label": "Screenshot", "icon": "shot", "help": "Capture both screens.", "src": "native"},
]
# schema keys, in the approved order (a key missing from the schema is skipped; brightness may be one key or one per screen)
SETTING_ORDER = ["display.brightness.top", "display.brightness.bottom", "display.brightness", "audio.volume", "screen.mode",
                 "gfx.resolution", "screen.swap"]
ACTION_ORDER = ["wifi.enable", "power.sleep"]


# RetroArch's hardcore rules (libretro/RetroArch, the commit in retroarch/PIN): command.c refuses loading a state (entry, auto and manual), runloop.c refuses rewind,
# slow motion and frame advance, cheat_manager.c drops hardcore when a cheat is applied. Fast forward (a ratio of 1x or more) and saving a state stay allowed.
# Rows we do not offer today (rewind, slow motion, frame advance) are listed so a future row is blocked by default.
HARDCORE_BLOCKED = {"state.load", "cheats", "rewind", "slow.motion", "frame.advance"}
HARDCORE_TEXT = "Off in hardcore"


HARDCORE_BADGE = "Hardcore"   # shown while a hardcore session runs (RA: the state must be visible in play)


def badge(hardcore):
    """The overlay's hardcore indicator text, or None."""
    return HARDCORE_BADGE if hardcore else None


def blocked(row_id, hardcore):
    """HARDCORE_TEXT when `row_id` is forbidden while hardcore is on, else None."""
    return HARDCORE_TEXT if hardcore and row_id in HARDCORE_BLOCKED else None


def _label(choice_labels, v):
    return choice_labels.get(v) or ("Default" if v == "default" else v.upper() if v.endswith("x") else v[:1].upper() + v[1:])


def _setting_row(key, ent, labels, keys=None):
    """One row for a settings key; `keys` = the keys a combined row writes (the first is read), `ent` = the first key's schema entry."""
    row = {"id": key, "label": LABELS.get(key) or ent["label"], "icon": ICONS.get(key, "screen"),
           "help": HELP.get(key) or ent.get("help") or "", "src": "setting"}
    row.update(keys=keys, label="Screen mode") if keys else row.update(key=ent["key"])
    if ent.get("restart"): row["restart"] = True
    t = ent["type"]
    if t == "int":
        steps = (ent["max"] - ent["min"]) // VOLUME_STEP if key == "audio.volume" else SLIDER_STEPS
        row.update(kind="slider", min=ent["min"], max=ent["max"], steps=steps)
    elif t == "bool":
        row["kind"] = "toggle"
    else:
        row["kind"] = "choice"
        row["choices"] = [{"value": c, "label": _label(labels, c)} for c in (ent.get("choices") or [])]
    return row


def rows(schema, hardcore=False):
    """`schema` is Bridge.schema(): {keys, actions, choice_labels, ...}. Returns the ordered row list. `hardcore`: a classic-console game under RetroArch's hardcore
    rules; the rows it forbids come back with `disabled: "Off in hardcore"` (the frontend greys them and says why)."""
    out = _rows(schema)
    for r in out:
        why = blocked(r["id"], hardcore)
        if why: r["disabled"] = why
    return out


def _rows(schema):
    by_key = {e["key"]: e for e in schema["keys"]}
    labels = schema.get("choice_labels") or {}
    actions = {a["id"]: a for a in schema.get("actions", [])}
    quick = {k for k, e in by_key.items() if (e.get("quick") or k in EXTRA_QUICK) and k not in HIDDEN}
    if quick & {"display.brightness.top", "display.brightness.bottom"}:
        quick.discard("display.brightness")  # per-screen keys win over the single one
    out, used = [dict(r) for r in NATIVE_FIRST], set()
    for sid in SETTING_ORDER:
        if sid == "screen.mode":
            ks = [k for k in ("screen.top.mode", "screen.bottom.mode") if k in quick]
            if len(ks) == 2:
                used.update(ks)
                out.append(_setting_row(sid, by_key[ks[0]], labels, keys=ks))
        elif sid in quick:
            used.add(sid)
            out.append(_setting_row(sid, by_key[sid], labels))
    # whatever else the schema flags quick (data, not hard-coded) sits between the settings and the actions
    out += [_setting_row(k, by_key[k], labels) for k in sorted(quick - used)]
    for aid in ACTION_ORDER:
        if actions.get(aid, {}).get("quick"):
            out.append(_action_row(actions[aid]))
    out += [_action_row(a) for aid, a in actions.items() if a.get("quick") and aid not in ACTION_ORDER and aid != "home.return"]
    home = actions.get("home.return") or {}
    out.append({"id": "home.return", "kind": "action", "label": home.get("label", "Return to HOME"), "icon": "home",
                "help": HELP["home.return"], "src": "native", "confirm": "Return to the HOME Menu?\nUnsaved progress will be lost."})
    return out


def _action_row(a):
    aid = a["id"]
    r = {"id": aid, "label": a["label"], "icon": ICONS.get(aid, "settings"), "help": HELP.get(aid, ""), "src": "cmd",
         "kind": "toggle" if a.get("kind") == "toggle" else "action", "cmd": aid}
    if r["kind"] == "toggle":
        r.update(arg="enabled", read=[aid.split(".")[0] + ".status", "enabled"])
    return r
