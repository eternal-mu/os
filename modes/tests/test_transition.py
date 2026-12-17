"""Unit tests for the mode-switch transition state machine (modes/common/transition.py), with an injected clock and a fake compositor.
Run: python3 -m unittest discover -s modes/tests"""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'common'))
import modelib, runtime, transition as tr


class Clock:
    def __init__(self): self.t = 100.0
    def now(self): return self.t
    def sleep(self, s): self.t += s


class Comp:
    """Fake overlay: a fade takes exactly its ms on the fake clock; every call is recorded with the time it happened."""
    def __init__(self, clock, up=True): self.c, self.up, self.ev = clock, up, []
    def _log(self, *e): self.ev.append((round(self.c.t - 100.0, 3),) + e)
    def open(self): self._log("open"); return self.up
    def fade(self, to, ms): self._log("fade", to, ms); self.c.t += ms / 1000
    def peep(self, on): self._log("peep", on)
    def close(self): self._log("close")
    def names(self): return [e[1:] for e in self.ev]


def make(**cfg):
    c = Clock(); comp = Comp(c); return c, comp, tr.Transition(comp, c, cfg)


def attempt_at(c, comp, ready_at=0.0, takes=0.0, log=None):
    """attempt(): the switch takes `takes` s, then the new system draws its first real frame `ready_at` s after the transition began (0 = at once)."""
    def attempt():
        if log is not None: log.append("attempt")
        c.t += takes
        return lambda: c.t - 100.0 >= ready_at
    return attempt


class StateMachine(unittest.TestCase):
    def test_order_fade_out_logo_fade_in(self):
        c, comp, t = make(); res = t.run(attempt_at(c, comp))
        self.assertEqual(comp.names(), [("open",), ("fade", 1, 250), ("peep", True), ("peep", False), ("fade", 0, 300), ("close",)])
        self.assertEqual(t.history, [tr.FADE_OUT, tr.LOGO, tr.FADE_IN, tr.DONE])
        self.assertTrue(res["ok"]); self.assertFalse(res["fell_back"])

    def test_fade_durations(self):
        c, comp, t = make(); res = t.run(attempt_at(c, comp))
        self.assertAlmostEqual(res["fade_out"], 0.25, 2); self.assertAlmostEqual(res["fade_in"], 0.30, 2)

    def test_fast_switch_still_holds_the_logo_the_minimum(self):
        c, comp, t = make(); res = t.run(attempt_at(c, comp, ready_at=0, takes=0.05))
        self.assertGreaterEqual(res["logo"], 0.6); self.assertLess(res["logo"], 0.9)
        out = [e for e in comp.ev if e[1] == "fade"]; self.assertGreaterEqual(out[1][0] - (out[0][0] + 0.25), 0.6 - 1e-6)

    def test_first_frame_is_probed_only_after_the_hold(self):
        c, comp, t = make(); calls = []
        def attempt(): return lambda: calls.append(c.t - 100.0) or True
        t.run(attempt)
        self.assertEqual(len(calls), 1); self.assertGreaterEqual(calls[0] - 0.25, 0.6 - 1e-6)

    def test_logo_waits_for_the_first_real_frame_not_a_fixed_time(self):
        c, comp, t = make(); res = t.run(attempt_at(c, comp, ready_at=7.0))
        fade_in = [e for e in comp.ev if e[1:] == ("fade", 0, 300)][0][0]
        self.assertGreaterEqual(fade_in, 7.0); self.assertLess(fade_in, 7.5)
        self.assertGreaterEqual(res["logo"], 6.7); self.assertTrue(res["ok"])

    def test_slow_switch_blocks_inside_the_logo(self):
        c, comp, t = make(); log = []
        res = t.run(attempt_at(c, comp, takes=4.0, log=log))
        fades = [e for e in comp.ev if e[1] == "fade"]
        self.assertGreaterEqual(fades[1][0], 0.25 + 4.0)           # nothing fades in before the emulator swap is done
        self.assertTrue(res["ok"])

    def test_peep_opens_after_the_hold_and_closes_before_fade_in(self):
        c, comp, t = make(); t.run(attempt_at(c, comp, ready_at=2.0))
        on = [e for e in comp.ev if e[1:] == ("peep", True)][0][0]; off = [e for e in comp.ev if e[1:] == ("peep", False)][0][0]
        fin = [e for e in comp.ev if e[1:] == ("fade", 0, 300)][0][0]
        self.assertGreaterEqual(on, 0.25 + 0.6 - 1e-6); self.assertLessEqual(off, fin)

    def test_timeout_falls_back_and_never_leaves_the_logo_up(self):
        c, comp, t = make(timeout_s=10); order = []
        def a1(): order.append("ds"); return lambda: False                      # never draws
        def a2(): order.append("3ds"); return lambda: True
        res = t.run(a1, a2)
        self.assertEqual(order, ["ds", "3ds"]); self.assertTrue(res["fell_back"]); self.assertFalse(res["ok"]); self.assertTrue(res["fallback_up"])
        self.assertEqual(t.history, [tr.FADE_OUT, tr.LOGO, tr.FALLBACK, tr.FADE_IN, tr.DONE])
        fin = [e for e in comp.ev if e[1:] == ("fade", 0, 300)][0][0]
        self.assertGreaterEqual(fin, 0.25 + 10); self.assertLess(fin, 0.25 + 10 + 2)       # fallback ready at once: fade-in follows the min hold
        self.assertEqual(comp.names()[-1], ("close",))

    def test_fallback_that_also_times_out_still_fades_in(self):
        c, comp, t = make(timeout_s=5)
        res = t.run(lambda: (lambda: False), lambda: (lambda: False))
        self.assertTrue(res["fell_back"]); self.assertFalse(res["fallback_up"])
        self.assertEqual(comp.names()[-2:], [("fade", 0, 300), ("close",)])
        self.assertLess(c.t - 100.0, 0.25 + 5 + 5 + 2 + 0.3)

    def test_timeout_without_a_fallback_fades_in_anyway(self):
        c, comp, t = make(timeout_s=5); res = t.run(lambda: (lambda: False))              # 3DS target: nothing to fall back to
        self.assertFalse(res["ok"]); self.assertFalse(res["fell_back"]); self.assertEqual(comp.names()[-2:], [("fade", 0, 300), ("close",)])

    def test_failed_switch_fades_in_and_re_raises(self):
        c, comp, t = make()
        def boom(): raise modelib.SwitchError("could not stop azahar")
        with self.assertRaises(modelib.SwitchError): t.run(boom)
        self.assertEqual(comp.names(), [("open",), ("fade", 1, 250), ("fade", 0, 300), ("close",)])

    def test_a_ready_check_that_raises_counts_as_not_ready(self):
        c, comp, t = make(timeout_s=3)
        def bad(): raise OSError("grim missing")
        res = t.run(lambda: bad, lambda: (lambda: True)); self.assertTrue(res["fell_back"]); self.assertTrue(res["fallback_up"])

    def test_no_overlay_means_a_plain_switch(self):
        c = Clock(); comp = Comp(c, up=False); t = tr.Transition(comp, c); log = []
        res = t.run(attempt_at(c, comp, log=log))
        self.assertEqual(log, ["attempt"]); self.assertEqual(comp.names(), [("open",)]); self.assertTrue(res["disabled"])


class Probe(unittest.TestCase):
    def ppm(self, px): return b"P6\n%d 1\n255\n" % len(px) + b"".join(bytes(p) for p in px)
    def test_black_strip_is_not_lit(self): self.assertFalse(runtime.lit_strip(self.ppm([(0, 0, 0)] * 64)))
    def test_void_colour_is_not_lit(self): self.assertFalse(runtime.lit_strip(self.ppm([(12, 12, 18)] * 64)))
    def test_a_third_of_the_strip_lit_is_enough(self): self.assertTrue(runtime.lit_strip(self.ppm([(200, 10, 10)] * 16 + [(0, 0, 0)] * 48)))
    def test_fifteen_lit_pixels_are_not(self): self.assertFalse(runtime.lit_strip(self.ppm([(200, 10, 10)] * 15 + [(0, 0, 0)] * 49)))
    def test_garbage_is_unknown(self): self.assertIsNone(runtime.lit_strip(b"nope"))
    # our own dark-theme carts (RG DS night sweep 2026-12-17): the dark applet background IS the logo's void colour (0x0C0C12), so the usual test never saw
    # a frame: 60 s of logo, then the fall back to 3DS killed the applet. For them "lit" is "not black".
    def test_dark_ok_accepts_the_dark_theme_background(self): self.assertTrue(runtime.lit_strip(self.ppm([(12, 12, 18)] * 64), dark_ok=True))
    def test_dark_ok_still_rejects_black(self): self.assertFalse(runtime.lit_strip(self.ppm([(0, 0, 0)] * 64), dark_ok=True))
    def test_dark_ok_rejects_near_black_noise(self): self.assertFalse(runtime.lit_strip(self.ppm([(3, 2, 4)] * 64), dark_ok=True))
    def test_dark_ok_still_needs_a_third_of_the_strip(self): self.assertFalse(runtime.lit_strip(self.ppm([(12, 12, 18)] * 15 + [(0, 0, 0)] * 49), dark_ok=True))


class OwnCart(unittest.TestCase):
    def test_the_applets_and_games_carts_are_ours(self):
        self.assertTrue(runtime.own_cart("/usr/share/eternalos/applets/eternalos-settings-dsi.nds", "/usr/share/eternalos/applets"))
        self.assertTrue(runtime.own_cart("/usr/share/eternalos/applets/../applets/x.nds", "/usr/share/eternalos/applets/"))
    def test_a_users_game_is_not(self):
        self.assertFalse(runtime.own_cart("/storage/eternalos/games/ds/pictochat.nds", "/usr/share/eternalos/applets"))
        self.assertFalse(runtime.own_cart("/storage/eternalos/games/ds/applets/x.nds", "/usr/share/eternalos/applets"))
    def test_nothing_is_not(self):
        self.assertFalse(runtime.own_cart(None, "/usr/share/eternalos/applets")); self.assertFalse(runtime.own_cart("", "/a")); self.assertFalse(runtime.own_cart("/a/b.nds", None))


class Validate(unittest.TestCase):
    def test_refusals_come_before_anything_starts(self):
        m = modelib.load_modes()
        with self.assertRaises(modelib.SwitchError): modelib.validate("gba", m)
        with self.assertRaises(modelib.SwitchError): modelib.validate("ds", m, missing=lambda mo: ["bios9"])
        with self.assertRaises(modelib.SwitchError): modelib.validate("3ds", m, game="x.nds")
        modelib.validate("ds", m, missing=lambda mo: [])

    def test_transition_defaults_in_modes_json(self):
        c = modelib.load_modes()["transition"]
        self.assertEqual((c["fade_out_ms"], c["fade_in_ms"], c["min_hold_ms"]), (250, 300, 600))


if __name__ == "__main__": unittest.main()


class WindowReady(unittest.TestCase):
    """Classic consoles (found on the RG DS, 2026-12-16): the lit-strip probe held the Fold logo for 23 s (a game that opens on black or a dark logo, 60 s and then a
    fall back to the 3DS home that killed the game) although RetroArch's window had been up since 1 s after it started. A retro launch is ready when its window is mapped."""
    APP = "com.libretro.RetroArch"
    def tree(self, *apps, floating=False):
        wins = [{"type": "con", "app_id": a, "nodes": [], "floating_nodes": []} for a in apps]
        ws = {"type": "workspace", "nodes": [] if floating else wins, "floating_nodes": wins if floating else []}
        return {"type": "root", "nodes": [{"type": "output", "name": "DSI-2", "nodes": [ws], "floating_nodes": []}], "floating_nodes": []}
    def test_the_window_is_found_in_the_tree(self): self.assertTrue(runtime.window_mapped(self.tree(self.APP), self.APP))
    def test_a_floating_window_counts(self): self.assertTrue(runtime.window_mapped(self.tree(self.APP, floating=True), self.APP))
    def test_other_windows_do_not(self): self.assertFalse(runtime.window_mapped(self.tree("azahar", "foot"), self.APP))
    def test_an_empty_or_broken_tree_is_not_ready(self):
        self.assertFalse(runtime.window_mapped({}, self.APP)); self.assertFalse(runtime.window_mapped(None, self.APP)); self.assertFalse(runtime.window_mapped([], self.APP))

    def overlay(self, tree, windows):
        o = runtime.Overlay({}, windows=windows); o.probes = []            # no lit-strip probes: the old test could never pass here
        o._tree = lambda: tree
        return o
    def test_a_retro_game_is_ready_once_its_window_is_up_even_when_it_draws_black(self):
        self.assertTrue(self.overlay(self.tree(self.APP), {"retro": self.APP}).first_frame("retro", 0))
    def test_a_retro_game_is_not_ready_before_its_window(self):
        self.assertFalse(self.overlay(self.tree("azahar"), {"retro": self.APP}).first_frame("retro", 0))
    def test_dark_ok_reaches_the_pixel_probe(self):
        o = self.overlay(self.tree(), {}); o.probes = [("DSI-2", 0, 0, 64, 1)]; o._rects = lambda: {"DSI-2": {"x": 0, "y": 0}}
        ppm = b"P6\n64 1\n255\n" + bytes((12, 12, 18)) * 64
        import unittest.mock as m
        with m.patch.object(runtime.subprocess, "run", return_value=m.Mock(stdout=ppm)), m.patch.object(runtime, "user_argv", lambda a: a):
            self.assertFalse(o.first_frame("dsi", 0))
            self.assertTrue(o.first_frame("dsi", 0, dark_ok=True))
    def test_other_modes_keep_the_pixel_probe(self):
        self.assertFalse(self.overlay(self.tree(self.APP), {"retro": self.APP}).first_frame("ds", 0))     # no probes: not ready
