"""A mode switch disarms sysbridge's hang watchdog once the old emulator is stopped, before the next one starts.
Without it the old emulator's last beat stays on the clock while the next one loads: Azahar's first beat comes only once HOME runs (30 s and more
on a slow host), so a DS or DSi session followed by a switch to 3DS was restarted by the watchdog as "no heartbeat from the frontend" and never drew.
Run: python3 -m unittest discover -s modes/tests"""
import os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'common'))
import modelib as ml, runtime, sbclient

MODES = ml.load_modes()


def controller(log, running):
    class C_(ml.Controller):
        def current_running(s): return running
        def stop(s, k): log.append(("stop", k)); return True
        def prepare(s, m): pass
        def write_config(s, m, g): pass
        def start(s, m, g): log.append(("start", m))
        def set_mode(s, m): pass
        def agent(s, on): pass
        def disarm(s): log.append(("disarm",))
    return C_()


class SwitchDisarm(unittest.TestCase):
    def test_disarmed_between_the_old_stop_and_the_new_start(self):
        for target, running in (("3ds", "melonds"), ("ds", "azahar"), ("dsi", "melonds")):
            log = []
            ml.switch(target, MODES, controller(log, running))
            self.assertEqual(log, [("stop", running), ("disarm",), ("start", target)], target)

    def test_a_switch_with_nothing_running_still_disarms(self):
        log = []
        ml.switch("3ds", MODES, controller(log, None))
        self.assertEqual(log, [("disarm",), ("start", "3ds")])

    def test_a_controller_without_disarm_still_switches(self):
        log = []
        class C_(ml.Controller):
            def current_running(s): return None
            def write_config(s, m, g): pass
            def start(s, m, g): log.append(("start", m))
            def set_mode(s, m): pass
            def agent(s, on): pass
        ml.switch("3ds", MODES, C_())
        self.assertEqual(log, [("start", "3ds")])


class RealDisarm(unittest.TestCase):
    def test_the_real_controller_asks_sysbridge_and_never_fails_the_switch(self):
        calls = []
        saved = sbclient.call
        try:
            sbclient.call = lambda cmd, **kw: calls.append(cmd)         # no sysbridge: call() returns None
            runtime.Real.disarm(object.__new__(runtime.Real))
        finally:
            sbclient.call = saved
        self.assertEqual(calls, ["app.disarm"])


if __name__ == "__main__":
    unittest.main()
