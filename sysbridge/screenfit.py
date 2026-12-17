"""Screen sizing for the Matched mode, pure math (docs/settings-app.md "Screen modes").

Matched gives both screens ONE physical scale (mm per emulated pixel): the largest that fits both panels, so the two pictures keep the
original console's relative size. Integer scale rounds the limiting screen to a whole number of panel pixels per emulated pixel; the other
screen then matches its physical size. The Azahar overlay (azahar/overlay/src/core/eternalos/layout_fit.h) has the same math in C++; the numbers
in tests/unit/test_screen_modes.py and tests/azahar/eternalos_test.cpp must agree.

A panel is {"w_px", "h_px", "w_mm", "h_mm"} as installed (after any rotation); a native screen size is (w, h) in emulated pixels."""
import math

EPS = 1e-9


def panels_from_screens(d):
    """The two panels from the device's screens.json (devices/*.screens.toml: `mode`, `transform`, `size_mm`). {} when either is missing or bad:
    Matched then behaves as Fit. A one-screen map (`one_screen`, no bottom panel) gives the top panel alone; Matched needs both, so it stays Fit there."""
    out = {}
    try:
        for k in (("top",) if d.get("one_screen") is True and "bottom" not in d else ("top", "bottom")):
            s = d[k]
            w, h = (int(x) for x in s["mode"].split("x"))
            mw, mh = (float(x) for x in s["size_mm"])
            if min(w, h) <= 0 or min(mw, mh) <= 0:
                return {}
            if s.get("transform", "normal") in ("90", "270"):
                w, h = h, w
            out[k] = {"w_px": w, "h_px": h, "w_mm": mw, "h_mm": mh}
    except (TypeError, KeyError, ValueError, AttributeError):
        return {}
    return out


def _limit(panel, n):
    """(largest mm per emulated pixel the screen fits at, mm per panel pixel along the limiting axis)."""
    sw, sh = panel["w_mm"] / n[0], panel["h_mm"] / n[1]
    return (sw, panel["w_mm"] / panel["w_px"]) if sw <= sh else (sh, panel["h_mm"] / panel["h_px"])


def matched_scale(a, na, b, nb, integer=False):
    """The shared mm per emulated pixel for screen `na` on panel `a` and `nb` on `b`."""
    (sa, da), (sb, db) = _limit(a, na), _limit(b, nb)
    s, d = (sa, da) if sa <= sb else (sb, db)
    if integer:
        k = math.floor(s / d + EPS)
        if k >= 1:
            return k * d
    return s


def picture_px(panel, n, s_mm):
    """The picture's size in panel pixels (float) at s_mm per emulated pixel."""
    return (n[0] * s_mm * panel["w_px"] / panel["w_mm"], n[1] * s_mm * panel["h_px"] / panel["h_mm"])


def matched_pair_px(top, bottom, ntop, nbottom, integer=False):
    """(top picture, bottom picture) sizes in panel pixels, rounded to whole pixels."""
    s = matched_scale(top, ntop, bottom, nbottom, integer)
    return tuple(tuple(int(round(v)) for v in picture_px(p, n, s)) for p, n in ((top, ntop), (bottom, nbottom)))


def stacked_scale(w_px, h_px, ntop, nbottom, integer=False):
    """One panel, screens stacked: one pixel scale for both, the largest that fits the pair (whole number when `integer` and at least 1)."""
    k = min(w_px / max(ntop[0], nbottom[0]), h_px / (ntop[1] + nbottom[1]))
    return math.floor(k + EPS) if integer and k >= 1 else k


def fit_px(w_px, h_px, n, integer=False):
    """Fit in a slot of w_px x h_px: the largest picture of the screen's shape that fits (whole-number scale when `integer` and at least 1).
    The emulators do this themselves; this is the reference the tests hold their results against."""
    k = min(w_px / n[0], h_px / n[1])
    if integer and k >= 1:
        k = math.floor(k + EPS)
    return (int(round(n[0] * k)), int(round(n[1] * k)))
