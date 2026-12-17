"""Apply a theme now (themes.apply): the decision per home, the confirmed HOME restart, the write while the system is stopped."""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge as SysBridge  # noqa: E402
from themes import api as A  # noqa: E402
from themes.apply import decide  # noqa: E402
from themes.errors import ThemesError  # noqa: E402
from themeshelp import UserTree, make_body, write_folder  # noqa: E402

BIG = 1 << 40


class Decide(unittest.TestCase):
    def test_3ds_home_idle_restarts_home(self):
        self.assertEqual(decide("3ds", game_running=False), "restart")

    def test_3ds_with_a_game_running_refuses(self):
        self.assertEqual(decide("3ds", game_running=True), "game_running")

    def test_ds_and_dsi_homes_write_now_for_the_next_3ds_start(self):
        for m in ("ds", "dsi", "twilight"):
            self.assertEqual(decide(m, game_running=True), "write", m)
            self.assertEqual(decide(m, game_running=False), "write", m)

    def test_other_azahar_modes_refuse(self):
        for m in ("hb", "retro", "", None, "weird"):
            self.assertEqual(decide(m, game_running=False), "game_running", repr(m))


class Base(UserTree):
    def setUp(self):
        super().setUp()
        self.running, self.ctx, self.restarts = [False], {"mode": "3ds", "game_running": False}, []
        self.api = A.ThemesApi(self.user, self.lib, self.transfer, running_fn=lambda: self.running[0], free_fn=lambda p: BIG, now=lambda: 1700000000,
                               context_fn=lambda: dict(self.ctx), restart_fn=lambda: self.restarts.append(1))

    def call(self, cmd, **req):
        return self.api.handle(cmd, req)

    def add(self, name, fill=7):
        write_folder(os.path.join(self.transfer, "themes-in", name), make_body(fill=fill))
        return self.call("themes.install", path="themes-in/" + name)["id"]

    def active(self):
        return self.call("themes.list")["active"]


class ApplyOnHome(Base):
    def test_without_confirmation_nothing_happens_and_the_question_is_returned(self):
        i = self.add("a")
        before = self.tree()
        r = self.call("themes.apply", ids=[i])
        self.assertEqual((r["needs_confirm"], r["action"]), (True, "restart_home"))
        self.assertIn("HOME restarts", r["message"])
        self.assertEqual((self.restarts, self.tree(), self.api.pending), ([], before, None))

    def test_confirmed_on_idle_home_restarts_and_holds_the_request(self):
        i = self.add("a")
        r = self.call("themes.apply", ids=[i], confirm=True)
        self.assertEqual((r["restarting"], self.restarts), (True, [1]))
        self.assertEqual(self.active()["mode"], "default")   # HOME still runs: the files are written while it is stopped, by apply_pending

    def test_pending_is_written_once_the_system_is_stopped(self):
        i = self.add("a")
        self.call("themes.apply", ids=[i], confirm=True)
        r = self.call("themes.apply_pending")
        self.assertEqual((r["applied"], self.active()), (True, {"mode": "single", "ids": [i]}))
        self.assertEqual(self.call("themes.apply_pending"), {"applied": False})   # one shot

    def test_a_stale_request_is_dropped(self):
        i = self.add("a")
        self.call("themes.apply", ids=[i], confirm=True)
        self.api.pending["at"] -= A.PENDING_TTL_S + 1
        self.assertEqual(self.call("themes.apply_pending"), {"applied": False})
        self.assertEqual(self.active()["mode"], "default")

    def test_reset_is_applied_the_same_way(self):
        i = self.add("a")
        self.call("themes.activate", ids=[i])
        self.call("themes.apply", reset=True, confirm=True)
        self.assertEqual(self.call("themes.apply_pending")["applied"], True)
        self.assertEqual(self.active()["mode"], "default")

    def test_game_running_refuses_and_changes_nothing(self):
        i = self.add("a")
        self.ctx["game_running"] = True
        before = self.tree()
        with self.assertRaises(ThemesError) as c:
            self.call("themes.apply", ids=[i], confirm=True)
        self.assertEqual((c.exception.code, self.restarts, self.tree(), self.api.pending), ("game_running", [], before, None))
        self.assertIn("game", c.exception.detail.lower())
        self.assertNotIn("3DS", c.exception.detail)   # plain message, no system name

    def test_a_refused_restart_drops_the_request(self):
        i = self.add("a")
        def busy():
            raise ThemesError("busy", "a switch is running")
        self.api.restart_fn = busy
        with self.assertRaises(ThemesError):
            self.call("themes.apply", ids=[i], confirm=True)
        self.assertEqual(self.call("themes.apply_pending"), {"applied": False})

    def test_a_failed_write_never_stops_the_start(self):
        i = self.add("a")
        self.call("themes.apply", ids=[i], confirm=True)
        self.call("themes.remove", id=i)
        r = self.call("themes.apply_pending")
        self.assertEqual((r["applied"], r["error"]), (False, "not_found"))

    def test_bad_requests(self):
        i = self.add("a")
        for req in ({}, {"ids": []}, {"ids": [i], "reset": True}, {"ids": ["nope"]}, {"ids": "a"}, {"reset": "yes"}, {"ids": [i], "confirm": "yes"}):
            with self.assertRaises(ThemesError, msg=repr(req)):
                self.call("themes.apply", **req)
        self.assertEqual(self.restarts, [])


class ApplyOnDs(Base):
    def test_ds_writes_now_without_a_restart_or_a_question(self):
        i = self.add("a")
        for m in ("ds", "dsi"):
            self.ctx.update(mode=m, game_running=True)
            self.call("themes.reset")
            r = self.call("themes.apply", ids=[i])
            self.assertEqual((r, self.active()), ({"applied": True, "restarting": False, "mode": "single", "ids": [i]}, {"mode": "single", "ids": [i]}))
        self.assertEqual(self.restarts, [])


class Wiring(Base):
    def test_sysbridge_decides_from_its_own_state(self):
        i = self.add("a")
        b = SysBridge(FakeWifi({}), themes=self.api, mode_file=os.path.join(self.t, "mode"))
        self.assertIsNotNone(b.themes.context_fn)
        self.assertIsNotNone(b.themes.restart_fn)
        open(os.path.join(self.t, "mode"), "w").write("ds")
        r = b.handle({"cmd": "themes.apply", "ids": [i]})
        self.assertEqual((r["applied"], r["restarting"]), (True, False))


if __name__ == "__main__":
    unittest.main()
