"""The mode-switch transition: fade the running system out to the animated Fold logo, switch behind it, fade the logo out into the
next system once that has drawn a real frame. One path for 3DS, DS and DSi, in both directions.

This is only the state machine. It talks to two things it is handed, so tests run it with a fake clock and a fake compositor:
  comp   (the layer-shell overlay, runtime.Overlay):  open() -> bool   fade(to, ms)   peep(on)   close()
  clock  now() -> seconds, sleep(seconds)
States, in order: FADE_OUT (the old system dims to the logo, ~250 ms) -> LOGO (opaque; the old emulator stops, the next starts; at least
~600 ms so a fast switch does not flash; waits for the first real frame, not a fixed time) -> FADE_IN (the logo fades into the new
system, ~300 ms) -> DONE. If the first frame does not come within timeout_s, FALLBACK: the default system (3DS) starts under the same
logo, with a fresh timeout. Whatever happens the logo then fades out: the run never ends with it up (and the overlay client itself fades
out on stdin EOF or after 150 s without a command)."""
import time

IDLE, FADE_OUT, LOGO, FALLBACK, FADE_IN, DONE = "idle", "fade_out", "logo", "fallback", "fade_in", "done"
DEFAULTS = {"fade_out_ms": 250, "fade_in_ms": 300, "min_hold_ms": 600, "timeout_s": 60, "poll_s": 0.2}


class RealClock:
    def now(self): return time.monotonic()
    def sleep(self, s): time.sleep(s)


class Transition:
    def __init__(self, comp, clock=None, cfg=None, log=None):
        self.comp, self.clock, self.log = comp, clock or RealClock(), log or (lambda *a: None)
        self.cfg = dict(DEFAULTS, **{k: v for k, v in (cfg or {}).items() if k in DEFAULTS})
        self.state = IDLE
        self.t = {}                                   # state name -> (start, end) on the clock
        self.history = []

    def _enter(self, state):
        now = self.clock.now()
        if self.history: self.t[self.history[-1]] = (self.t[self.history[-1]][0], now)
        self.state = state; self.history.append(state); self.t[state] = (now, None)
        self.log("state", state, now)

    def _wait_ready(self, ready, logo_since):
        """Poll until the minimum hold has passed and ready() says the new system drew a real frame. False on timeout."""
        c = self.cfg; deadline = self.clock.now() + c["timeout_s"]; peeping = False
        while True:
            held = self.clock.now() - logo_since >= c["min_hold_ms"] / 1000
            if held:
                if not peeping: self.comp.peep(True); peeping = True
                try: ok = bool(ready())
                except Exception as e: self.log("ready-error", repr(e)); ok = False
                if ok: self.comp.peep(False); return True
            if self.clock.now() >= deadline: self.comp.peep(False); return False
            self.clock.sleep(c["poll_s"])

    def run(self, attempt, fallback=None):
        """attempt() stops the old system, starts the new one and returns ready() -> bool (has the new system drawn its first real frame?).
        fallback() does the same for the default system. Both may raise; the logo still fades out and the error goes on up.
        Returns the timings: seconds per phase, and whether the target came up or the fallback ran."""
        c = self.cfg
        res = {"ok": False, "fell_back": False, "disabled": False}
        if not self.comp.open():                      # no layer shell (cage), no client binary, no session: switch without a transition
            res["disabled"] = True
            ready = attempt()
            res["ok"] = True; return res
        try:
            self._enter(FADE_OUT); self.comp.fade(1, c["fade_out_ms"])
            self._enter(LOGO); logo_since = self.clock.now()
            ready = attempt()
            if self._wait_ready(ready, logo_since): res["ok"] = True
            elif fallback:
                self._enter(FALLBACK); res["fell_back"] = True
                ready = fallback()
                res["ok"] = False                     # the target did not come up, even if the fallback did
                res["fallback_up"] = self._wait_ready(ready, self.clock.now())
        finally:
            self._enter(FADE_IN)
            try: self.comp.fade(0, c["fade_in_ms"])
            finally:
                self.comp.close(); self._enter(DONE)
        span = lambda s: round(self.t[s][1] - self.t[s][0], 3) if s in self.t and self.t[s][1] else 0.0
        res.update(fade_out=span(FADE_OUT), logo=round(span(LOGO) + span(FALLBACK), 3), fade_in=span(FADE_IN))
        return res
