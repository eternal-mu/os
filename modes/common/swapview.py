"""One screen at a time for the DS family homes on a one-screen device (Retroid Pocket 5): the policy, as plain functions.

The DS family homes (3DS HOME Menu, DSi Menu, DS menu) have two screens. A device with one panel shows ONE of them full size (4:3, centered, pillarboxed) and a
button flips top and bottom. No stacked layout. The screen shown at start is always the top one. Touch counts for the bottom screen only while it is shown.
Single-screen homes (PSP) never come here: they use the panel directly.

The gate (`active`) is three things that must all hold: the device profile says `swap_one_screen`, the screen map has no bottom panel (`one_screen`), and the
compositor has at most one output. The RG DS has two panels in its screen map, so it is never gated in, whatever its outputs report.

State is `screen.swap` in the settings store (False = top shown, True = bottom shown). The same key already drives Azahar's live swap (azahar/overlay display.cpp
polls it). melonDS does not poll settings, so the flip also taps its HK_SwapScreens key (`SWAP_QT_KEY`, `SWAP_EVDEV_KEY`).
Emulator-side facts marked UNVERIFIED are checked on the first device run (docs/rp5.md)."""

TOP, BOTTOM = "top", "bottom"
SWAP_KEY = "swap_screens"      # the system-key daemon's action name (sysbridge/buttons.py)
SWAP_EVDEV_KEY = 49            # KEY_N: what the daemon taps
SWAP_QT_KEY = 78               # Qt::Key_N: melonDS Keyboard.HK_SwapScreens (UNVERIFIED that HK_SwapScreens swaps a TopOnly view)
DS_TOP = (256, 192)            # DS screen size; the 3DS bottom screen is 320x240 (also 4:3): pass `size` to route_touch
N3DS_BOTTOM = (320, 240)
MELON_SIZING = {TOP: 4, BOTTOM: 5}   # melonDS ScreenSizing_TopOnly / BotOnly (modelib.SIZING)
AZAHAR_SINGLE_SCREEN = 1       # Azahar LayoutOption::SingleScreen (UNVERIFIED for the shipped Azahar version)


def active(screens, n_outputs, profile=None):
    """True when the one-screen swap behavior applies. `screens` = /etc/eternalos/screens.json, `n_outputs` = active compositor outputs, `profile` = device.json
    (None = not asked, the profile check is skipped). Anything unknown is False: a two-panel device (RG DS) and a bare VM output both stay as they were."""
    if not isinstance(screens, dict) or not isinstance(screens.get("top"), dict): return False
    if screens.get("bottom") or screens.get("one_screen") is not True: return False
    if profile is not None and not (isinstance(profile, dict) and profile.get("swap_one_screen") is True): return False
    return isinstance(n_outputs, int) and n_outputs <= 1


def other(shown): return BOTTOM if shown == TOP else TOP


def shown_from(settings):
    """The screen shown now, from the settings store's `screen.swap`."""
    return BOTTOM if (settings or {}).get("screen.swap") is True else TOP


def start_view():
    """The screen shown when a home starts: always the top one, whatever was left shown last time."""
    return TOP


def reset_swap_value():
    """The value `screen.swap` is set to when a home starts on a gated device (so Azahar's live poll and melonDS agree on the top screen)."""
    return False


def flip(shown): return other(shown)


def flip_swap_value(settings):
    """The new `screen.swap` after a flip."""
    return shown_from(settings) == TOP


def fit_rect(pw, ph, aspect=(4, 3)):
    """The picture rectangle (x, y, w, h) of the 4:3 screen on a pw x ph panel: as large as fits, centered (pillarbox on a 16:9 panel)."""
    aw, ah = aspect
    if pw * ah <= ph * aw: w, h = pw, pw * ah // aw
    else: w, h = ph * aw // ah, ph
    return ((pw - w) // 2, (ph - h) // 2, w, h)


def route_touch(shown, px, py, pw, ph, size=N3DS_BOTTOM):
    """A touch at panel pixel (px, py) -> the bottom screen's own coordinates (0..size-1), or None. Only while the bottom screen is shown, and only inside its picture:
    the pillarbox bars and everything while the top screen shows are not touches for the game."""
    if shown != BOTTOM: return None
    x, y, w, h = fit_rect(pw, ph, (size[0], size[1]))
    if not (x <= px < x + w and y <= py < y + h): return None
    return (min(size[0] - 1, (px - x) * size[0] // w), min(size[1] - 1, (py - y) * size[1] // h))


def melonds_keys(shown, window="Window0", instance="Instance0."):
    """The melonDS config keys for the one-window view: that screen only (TopOnly / BotOnly), native 4:3 aspect, no integer scaling forced, no second window,
    HK_SwapScreens bound. Merged over modelib.build_config's keys."""
    w = f"{instance}{window}."
    return {w + "ScreenSizing": MELON_SIZING[shown], w + "ScreenLayout": 0, w + "ScreenSwap": False,
            w + "ScreenAspectTop": 0, w + "ScreenAspectBot": 0,
            instance + "Window1.Enabled": False, instance + "Keyboard.HK_SwapScreens": SWAP_QT_KEY}


def azahar_ini(shown):
    """qt-config.ini fragment for Azahar: SingleScreen layout, top shown unless `shown` is the bottom. Azahar then letterboxes the 4:3 screen on the 16:9 panel."""
    return ("[Layout]\nlayout_option\\default=false\n"
            f"layout_option=@Variant(\\0\\0\\0\\x84\\0\\0\\0\\0\\0\\0\\0\\x{AZAHAR_SINGLE_SCREEN:x})\n"
            f"swap_screen\\default=false\nswap_screen={'true' if shown == BOTTOM else 'false'}\n")
