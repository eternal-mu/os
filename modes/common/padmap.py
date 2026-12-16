"""A handheld's built-in pad -> the emulators' controller settings, generated at mode start (Azahar, melonDS, RetroArch).

Why it exists: on the RG DS the pad is `gpio-keys-control` (keys only), grabbed by buttons.py and re-emitted as the uinput clone
`eternalos-clone gpio-keys-control` so a held HOME never reaches the game; the stick is `adc-joystick`. None of the emulators knows these by default
(device check 2, 2026-12-16: Azahar only had the keyboard profile). All three read the clone through SDL's joystick API, so everything here
reproduces SDL's own view of the nodes, from the device profile's `pad` block and /sys/class/input:
  - GUID   = bus, CRC-16 of the name, vendor, product, version (SDL_CreateJoystickGUID; the name part is `crc16`)
  - button = rank of the key code among the node's keys, codes from BTN_JOYSTICK (0x120) up first, then the lower ones (SDL linux joystick driver)
  - axis   = rank of the ABS code among the node's non-hat axes
  - joystick index = rank among the joystick-like nodes, sorted by sysfs path (udev's enumeration order); the clone is a virtual device, so it sorts last
Read live because the profile cannot know the codes the kernel really exposes; the profile's `keys` are only the answer when the node is missing.
Nothing here is verified on the device (needs a card rebuild and a press): `devices/rgds.md` STATUS says so."""
import os

KEY = {"BTN_SOUTH": 0x130, "BTN_EAST": 0x131, "BTN_C": 0x132, "BTN_NORTH": 0x133, "BTN_WEST": 0x134, "BTN_Z": 0x135, "BTN_TL": 0x136, "BTN_TR": 0x137,
       "BTN_TL2": 0x138, "BTN_TR2": 0x139, "BTN_SELECT": 0x13a, "BTN_START": 0x13b, "BTN_MODE": 0x13c, "BTN_THUMBL": 0x13d, "BTN_THUMBR": 0x13e,
       "BTN_DPAD_UP": 0x220, "BTN_DPAD_DOWN": 0x221, "BTN_DPAD_LEFT": 0x222, "BTN_DPAD_RIGHT": 0x223}
ABS = {"ABS_X": 0, "ABS_Y": 1, "ABS_Z": 2, "ABS_RX": 3, "ABS_RY": 4, "ABS_RZ": 5}
BTN_JOYSTICK, BTN_DIGI, BTN_TOUCH = 0x120, 0x140, 0x14a
HAT0X, HAT3Y = 0x10, 0x17
WORD = 64   # capabilities/* are unsigned-long words: 64 bit on the arm64 devices


def crc16(data):
    """SDL_crc16(0, data): CRC-16/ARC (reflected 0xA001, start 0)."""
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8): crc = (crc >> 1) ^ (0xA001 if crc & 1 else 0)
    return crc


def sdl_guid(bus, vendor, product, version, name):
    """SDL2's joystick GUID of an evdev node, as the 32 hex digits Azahar stores."""
    le = lambda v: (v & 0xFFFF).to_bytes(2, "little")
    crc = crc16(name.encode("utf-8", "replace"))
    if vendor and product:
        raw = le(bus) + le(crc) + le(vendor) + b"\0\0" + le(product) + b"\0\0" + le(version) + b"\0\0"
    else:   # no ids: SDL puts the start of the name where they would be
        raw = (le(bus) + le(crc) + name.encode("utf-8", "replace")[:11]).ljust(16, b"\0")
    return raw.hex()


def _bits(text):
    out, words = set(), text.split()
    for i, w in enumerate(reversed(words)):
        try: v = int(w, 16)
        except ValueError: continue
        out.update(i * WORD + b for b in range(WORD) if v >> b & 1)
    return out


def _read(path, default=""):
    try:
        with open(path) as f: return f.read().strip()
    except OSError: return default


def read_inputs(sysfs="/sys/class/input"):
    """Every input node: {name, ident (bus, vendor, product, version), keys (set), abs (list, ascending), path (real sysfs path, the sort key)}."""
    try: names = sorted(n for n in os.listdir(sysfs) if n.startswith("input"))
    except OSError: return []
    base = os.path.realpath(os.path.join(sysfs, "..", ".."))
    out = []
    for n in names:
        d = os.path.join(sysfs, n)
        try: ident = tuple(int(_read(os.path.join(d, "id", k), "0"), 16) for k in ("bustype", "vendor", "product", "version"))
        except ValueError: ident = (0, 0, 0, 0)
        out.append({"name": _read(os.path.join(d, "name")), "ident": ident, "keys": _bits(_read(os.path.join(d, "capabilities", "key"))),
                    "abs": sorted(_bits(_read(os.path.join(d, "capabilities", "abs")))), "path": os.path.relpath(os.path.realpath(d), base)})
    return out


def joystick_like(n):
    """Does SDL (via udev's ID_INPUT_JOYSTICK) list the node as a joystick: a gamepad/joystick key, or an X/Y axis pair that is not a touch device."""
    if any(BTN_JOYSTICK <= k < BTN_DIGI for k in n["keys"]): return True
    return 0 in n["abs"] and 1 in n["abs"] and BTN_TOUCH not in n["keys"]


def button_order(keys):
    """SDL's button numbering: key codes from BTN_JOYSTICK up, then the codes below it."""
    ks = sorted(keys)
    return [k for k in ks if k >= BTN_JOYSTICK] + [k for k in ks if k < BTN_JOYSTICK]


def axis_order(absb): return [a for a in sorted(absb) if not HAT0X <= a <= HAT3Y]


def pad_for(profile, sysfs="/sys/class/input"):
    """The profile's `pad` block resolved against the live nodes -> {guid, joy_index, buttons {A,B,...: SDL button index}, stick {guid, axis_x, axis_y} | None},
    or None (no `pad` block, or neither the clone nor the physical node exists). Never raises."""
    p = (profile or {}).get("pad") if isinstance(profile, dict) else None
    if not isinstance(p, dict): return None
    try:
        nodes = read_inputs(sysfs)
        phys = next((n for n in nodes if n["name"] == p["evdev"]), None)
        clone = next((n for n in nodes if n["name"] == p["clone"]), None)
        src = clone or phys
        if not src: return None
        keys = src["keys"] or {KEY[k] for k in p.get("keys", [])}
        order = button_order(keys)
        buttons = {role: order.index(KEY[k]) for role, k in p["buttons"].items() if KEY[k] in order}
        joys = sorted([n["path"] for n in nodes if joystick_like(n)] + ([] if clone else ["virtual/input/input~"]))   # a clone not up yet sorts last
        mine = clone["path"] if clone else "virtual/input/input~"
        st = None
        s = p.get("stick")
        sn = next((n for n in nodes if s and n["name"] == s["evdev"]), None)
        if sn:
            ax = axis_order(sn["abs"]); x, y = ABS[s["x"]], ABS[s["y"]]
            if x in ax and y in ax:
                st = {"guid": sdl_guid(*sn["ident"], sn["name"]), "axis_x": ax.index(x), "axis_y": ax.index(y)}
        return {"guid": sdl_guid(*src["ident"], p["clone"]), "joy_index": joys.index(mine), "buttons": buttons, "stick": st}
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
