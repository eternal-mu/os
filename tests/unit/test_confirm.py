"""SR-06: dangerous Settings changes need a physical confirmation that only the device's own buttons can give.

sysbridge holds a sensitive request (SSH password, SSH/adb turned on) as pending and applies it only when the chord is held on a
physical input device; the keys reach it from the root-only input socket (buttons.py), never through /run/sysbridge.sock."""
import json
import os
import socket
import sys
import tarfile
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge, make_server  # noqa: E402
from test_dev import make  # noqa: E402
from test_sysbridge import Client  # noqa: E402

import buttons  # noqa: E402
import confirm  # noqa: E402

L, R, B, ESC = 310, 311, 304, 1   # BTN_TL, BTN_TR, BTN_SOUTH (B on the 3DS layout), KEY_ESC


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def press(c, *codes):
    for k in codes:
        c.key(k, 1)


def release(c, *codes):
    for k in codes:
        c.key(k, 0)


class Rig:
    """A Confirm on a fake clock whose apply function records its calls."""

    def __init__(self, **kw):
        self.clk, self.applied = Clock(), []
        self.c = confirm.Confirm(now=self.clk, **kw)

    def ask(self, what="Turn on SSH over Wi-Fi?", res=None):
        return self.c.request({"cmd": "x"}, lambda: self.applied.append(1) or (res if res is not None else {"ok": 1}), what)

    def wait(self, s):
        self.clk.t += s
        self.c.poll()


class StateMachine(unittest.TestCase):
    def test_pending_then_chord_held_applies(self):
        r = Rig()
        tok = r.ask()["token"]
        self.assertEqual(r.c.status()["state"], "pending")
        press(r.c, L, R)
        r.wait(1.9)
        self.assertEqual(r.applied, [])
        self.assertGreater(r.c.status()["hold"], 0.9)
        r.wait(0.2)
        self.assertEqual(r.applied, [1])
        s = r.c.status(tok)
        self.assertEqual((s["state"], s["ok"]), ("applied", 1))
        self.assertEqual(r.c.status(tok)["state"], "idle")   # the result is handed out once

    def test_a_change_that_fails_when_confirmed_says_why_and_never_leaks_the_exception(self):
        from backends import WifiError
        for exc, want in ((WifiError("no_space", "x"), "no_space"), (ValueError("bad_value"), "bad_value"), (ValueError("secret detail /etc/x"), "bad_request"),
                          (RuntimeError("secret detail /etc/x"), "internal")):
            r = Rig()
            def boom(exc=exc): raise exc
            tok = r.c.request({"cmd": "x"}, boom, "Show the SSH password?")["token"]
            press(r.c, L, R)
            r.wait(2.1)
            s = r.c.status(tok)
            self.assertEqual((s["state"], s["error"]), ("failed", want), repr(exc))
            self.assertNotIn("secret", json.dumps(s))
            self.assertEqual(r.c.status()["state"], "idle")   # the chord frees the slot even when the change failed

    def test_the_prompt_names_the_chord_and_cancel(self):
        r = Rig()
        p = r.ask("Turn on SSH over Wi-Fi?")["prompt"]
        self.assertIn("Turn on SSH over Wi-Fi?", p)
        self.assertIn("L + R", p)
        self.assertIn("2 seconds", p)
        self.assertIn("B", p)
        self.assertEqual(r.c.status()["prompt"], p)

    def test_a_short_press_does_not_apply_and_a_later_full_hold_does(self):
        r = Rig()
        r.ask()
        press(r.c, L, R)
        r.wait(1.5)
        release(r.c, R)
        r.wait(5)
        self.assertEqual(r.applied, [])
        press(r.c, R)
        r.wait(1.9)
        self.assertEqual(r.applied, [])
        r.wait(0.2)
        self.assertEqual(r.applied, [1])

    def test_one_key_alone_never_applies(self):
        r = Rig()
        r.ask()
        press(r.c, L)
        r.wait(10)
        self.assertEqual(r.applied, [])
        self.assertEqual(r.c.status()["state"], "pending")

    def test_key_repeat_is_not_a_press(self):
        r = Rig()
        r.ask()
        r.c.key(L, 2)
        r.c.key(R, 2)
        r.wait(10)
        self.assertEqual(r.applied, [])

    def test_b_refuses(self):
        r = Rig()
        tok = r.ask()["token"]
        press(r.c, B)
        self.assertEqual(r.applied, [])
        s = r.c.status(tok)
        self.assertEqual((s["state"], s["reason"]), ("refused", "cancelled"))
        self.assertEqual(r.c.status()["state"], "idle")
        press(r.c, L, R)
        r.wait(5)
        self.assertEqual(r.applied, [])   # a refused request never applies later

    def test_escape_and_back_also_cancel(self):
        for code in (ESC, 158):
            r = Rig()
            tok = r.ask()["token"]
            press(r.c, code)
            self.assertEqual(r.c.status(tok)["reason"], "cancelled")

    def test_timeout_refuses(self):
        r = Rig()
        tok = r.ask()["token"]
        r.wait(29)
        self.assertEqual(r.c.status()["state"], "pending")
        r.wait(2)
        s = r.c.status(tok)
        self.assertEqual((s["state"], s["reason"]), ("refused", "timeout"))
        self.assertEqual(r.applied, [])
        press(r.c, L, R)
        r.wait(5)
        self.assertEqual(r.applied, [])
        r.ask()   # the slot is free again

    def test_the_hold_cannot_straddle_the_timeout(self):
        r = Rig()
        r.ask()
        r.wait(28)
        press(r.c, L, R)
        r.wait(3)
        self.assertEqual(r.applied, [])

    def test_a_second_request_while_one_is_pending_is_busy(self):
        r = Rig()
        r.ask()
        with self.assertRaises(confirm.Busy):
            r.ask("Turn on USB debugging?")
        press(r.c, L, R)
        r.wait(2.1)
        self.assertEqual(r.applied, [1])   # the first one was untouched

    def test_the_chord_before_the_request_does_not_count(self):
        r = Rig()
        press(r.c, L, R)          # held down before anything was asked
        r.wait(1)
        r.ask()
        r.wait(5)
        self.assertEqual(r.applied, [])
        release(r.c, L, R)
        press(r.c, L, R)          # let go and press again: that is the answer
        r.wait(2.1)
        self.assertEqual(r.applied, [1])

    def test_one_key_held_from_before_is_not_enough(self):
        r = Rig()
        press(r.c, L)
        r.ask()
        press(r.c, R)
        r.wait(5)
        self.assertEqual(r.applied, [])

    def test_b_held_before_the_request_does_not_cancel(self):
        r = Rig()
        press(r.c, B)
        r.ask()
        r.wait(1)
        self.assertEqual(r.c.status()["state"], "pending")

    def test_keys_with_nothing_pending_are_ignored(self):
        r = Rig()
        press(r.c, L, R, B)
        r.wait(5)
        release(r.c, L, R, B)
        self.assertEqual(r.c.status()["state"], "idle")

    def test_only_the_asker_gets_the_result(self):
        r = Rig()
        tok = r.ask(res={"password": "abc"})["token"]
        press(r.c, L, R)
        r.wait(2.1)
        self.assertEqual(r.c.status("not-the-token")["state"], "idle")
        self.assertEqual(r.c.status(tok)["password"], "abc")

    def test_a_failing_apply_reports_its_code(self):
        r = Rig()

        def boom():
            raise confirm.WifiError("bad_value")
        tok = r.c.request({"cmd": "x"}, boom, "?")["token"]
        press(r.c, L, R)
        r.wait(2.1)
        s = r.c.status(tok)
        self.assertEqual((s["state"], s["error"]), ("failed", "bad_value"))

    def test_the_bench_bypass_applies_without_a_chord(self):
        r = Rig(bypass=lambda: True)
        self.assertIsNone(r.ask())   # None: the caller just does it
        self.assertEqual(r.applied, [])

    def test_a_configured_chord(self):
        r = Rig(chord=("KEY_F5", "KEY_F6"), label="F5 + F6", cancel=("KEY_F4",), cancel_label="F4")
        self.assertIn("F5 + F6", r.ask()["prompt"])
        press(r.c, 63, 64)   # KEY_F5, KEY_F6
        r.wait(2.1)
        self.assertEqual(r.applied, [1])


class Policy(unittest.TestCase):
    def store(self, **vals):
        d = {"dev.ssh.usb": True, "dev.ssh.wifi": False, "dev.adb.usb": False}
        d.update(vals)
        return type("S", (), {"get": lambda self, k: d.get(k)})()

    def need(self, req, **vals):
        return confirm.needs_confirm(req, self.store(**vals))

    def test_the_password_commands(self):
        self.assertIn("password", self.need({"cmd": "dev.password"}).lower())
        self.assertIn("password", self.need({"cmd": "dev.password.new"}).lower())

    def test_turning_remote_access_on(self):
        self.assertIn("Wi-Fi", self.need({"cmd": "settings.set", "key": "dev.ssh.wifi", "value": True}))
        self.assertIn("USB", self.need({"cmd": "settings.set", "key": "dev.adb.usb", "value": True}))
        self.assertTrue(self.need({"cmd": "settings.set", "key": "dev.ssh.usb", "value": True}, **{"dev.ssh.usb": False}))

    def test_odd_values_count_as_on(self):
        for v in ("yes", 1, None, "false"):
            self.assertTrue(self.need({"cmd": "settings.set", "key": "dev.ssh.wifi", "value": v}), v)
        self.assertTrue(self.need({"cmd": "settings.set", "key": "dev.ssh.wifi"}))
        self.assertIsNone(self.need({"cmd": "settings.set", "key": ["dev.ssh.wifi"], "value": True}))   # the dispatcher rejects it

    def test_turning_off_needs_none(self):
        for key in ("dev.ssh.usb", "dev.ssh.wifi", "dev.adb.usb"):
            self.assertIsNone(self.need({"cmd": "settings.set", "key": key, "value": False}, **{key: True}))

    def test_setting_what_is_already_on_needs_none(self):
        self.assertIsNone(self.need({"cmd": "settings.set", "key": "dev.ssh.usb", "value": True}))   # on out of the box

    def test_everything_else_is_free(self):
        for req in ({"cmd": "settings.set", "key": "audio.volume", "value": 5}, {"cmd": "dev.status"}, {"cmd": "dev.adb"},
                    {"cmd": "settings.all"}, {"cmd": "ping"}, {"cmd": "ota.channel", "channel": "beta"}, {"cmd": "connect.status"}):
            self.assertIsNone(self.need(req), req)


def wire(test, with_confirm=True, bypass=False):
    test.dv, test.store, test.sys, test.d = make()
    os.makedirs(test.d + "/logs")
    test.clk = Clock()
    test.cf = confirm.Confirm(now=test.clk, bypass=lambda: bypass) if with_confirm else None
    test.bridge = Bridge(FakeWifi({}), store=test.store, dev=test.dv, confirm=test.cf, profile={"name": "t"},
                         report={"dir": test.d + "/reports", "units": [], "files": []})
    test.path = test.d + "/s.sock"
    test.srv = make_server(test.path, test.bridge)
    threading.Thread(target=test.srv.serve_forever, daemon=True).start()
    test.c = Client(test.path)


class Wire(unittest.TestCase):
    def setUp(self):
        wire(self)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def hold(self):
        press(self.cf, L, R)
        self.clk.t += 2.1
        self.cf.poll()

    def test_ssh_on_is_held_until_the_chord(self):
        r = self.c.call(id=1, cmd="settings.set", key="dev.ssh.wifi", value=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "confirm_pending")
        self.assertIn("Wi-Fi", r["message"])
        self.assertTrue(r["token"])
        self.assertEqual(r["expires_s"], 30)
        self.assertIs(self.store.get("dev.ssh.wifi"), False)   # nothing changed yet
        self.hold()
        self.assertIs(self.store.get("dev.ssh.wifi"), True)
        s = self.c.call(id=2, cmd="confirm.status", token=r["token"])
        self.assertEqual((s["ok"], s["result"]["state"]), (True, "applied"))

    def test_the_password_comes_back_only_after_the_chord(self):
        r = self.c.call(id=1, cmd="dev.password")
        self.assertEqual(r["error"], "confirm_pending")
        self.assertNotIn(self.dv.password(), json.dumps(r))
        self.assertNotIn(self.dv.password(), json.dumps(self.c.call(id=2, cmd="confirm.status", token=r["token"])))
        self.hold()
        s = self.c.call(id=3, cmd="confirm.status", token=r["token"])
        self.assertEqual(s["result"]["password"], self.dv.password())

    def test_a_new_password_is_not_made_without_the_chord(self):
        old = self.dv.password()
        r = self.c.call(id=1, cmd="dev.password.new")
        self.assertEqual(r["error"], "confirm_pending")
        self.assertEqual(self.dv.password(), old)
        press(self.cf, B)
        self.assertEqual(self.dv.password(), old)
        self.assertEqual(self.c.call(id=2, cmd="confirm.status", token=r["token"])["result"]["reason"], "cancelled")

    def test_b_refuses_and_the_setting_stays_off(self):
        r = self.c.call(id=1, cmd="settings.set", key="dev.adb.usb", value=True)
        press(self.cf, B)
        s = self.c.call(id=2, cmd="confirm.status", token=r["token"])
        self.assertEqual((s["result"]["state"], s["result"]["reason"]), ("refused", "cancelled"))
        self.assertIs(self.store.get("dev.adb.usb"), False)

    def test_timeout_refuses(self):
        r = self.c.call(id=1, cmd="settings.set", key="dev.ssh.wifi", value=True)
        self.clk.t += 31
        s = self.c.call(id=2, cmd="confirm.status", token=r["token"])
        self.assertEqual(s["result"]["reason"], "timeout")
        self.assertIs(self.store.get("dev.ssh.wifi"), False)

    def test_a_second_request_is_busy(self):
        self.c.call(id=1, cmd="settings.set", key="dev.ssh.wifi", value=True)
        r = self.c.call(id=2, cmd="dev.password")
        self.assertEqual((r["ok"], r["error"]), (False, "confirm_busy"))
        self.assertNotIn("token", r)

    def test_status_without_a_token_shows_the_prompt_but_never_a_result(self):
        r = self.c.call(id=1, cmd="dev.password")
        s = self.c.call(id=2, cmd="confirm.status")["result"]
        self.assertEqual(s["state"], "pending")
        self.assertEqual(s["prompt"], r["message"])
        self.hold()
        s = self.c.call(id=3, cmd="confirm.status")["result"]
        self.assertEqual(s["state"], "idle")
        self.assertNotIn("password", s)

    def test_turning_off_and_ordinary_settings_need_nothing(self):
        self.assertTrue(self.c.call(id=1, cmd="settings.set", key="dev.ssh.usb", value=False)["ok"])
        self.assertTrue(self.c.call(id=2, cmd="settings.set", key="audio.volume", value=30)["ok"])
        self.assertTrue(self.c.call(id=3, cmd="dev.status")["ok"])

    def test_the_socket_cannot_confirm(self):
        r = self.c.call(id=1, cmd="settings.set", key="dev.ssh.wifi", value=True)
        for extra in ({"confirmed": True}, {"confirm": True}, {"token": r["token"]}, {"chord": True}):
            self.c.call(id=2, cmd="confirm.press", **extra)
            self.c.call(id=3, cmd="confirm.key", code=L, value=1, **extra)
        self.assertEqual(self.c.call(id=4, cmd="confirm.status")["result"]["state"], "pending")
        self.assertIs(self.store.get("dev.ssh.wifi"), False)
        r2 = self.c.call(id=5, cmd="settings.set", key="dev.ssh.wifi", value=True, confirmed=True)
        self.assertEqual(r2["error"], "confirm_busy")

    def test_a_guest_line_waits_for_the_chord_like_any_other(self):
        # our own Settings applets reach sysbridge wrapped (SR-04/SR-05): they get the prompt, not a refusal, and not the password
        r = self.c.call(via="ds", line=json.dumps({"id": 1, "cmd": "dev.password"}))
        self.assertEqual((r["error"], r["id"]), ("confirm_pending", 1))
        self.assertNotIn(self.dv.password(), json.dumps(r))
        r2 = self.c.call(via="3ds", line=json.dumps({"id": 2, "cmd": "settings.set", "key": "dev.ssh.wifi", "value": True}))
        self.assertEqual(r2["error"], "confirm_busy")
        self.assertIs(self.store.get("dev.ssh.wifi"), False)
        self.hold()
        s = self.c.call(via="ds", line=json.dumps({"id": 3, "cmd": "confirm.status", "token": r["token"]}))
        self.assertEqual(s["result"]["password"], self.dv.password())

    def test_a_guest_odd_shape_is_still_refused(self):
        r = self.c.call(via="3ds", line=json.dumps({"id": 1, "cmd": "settings.set", "key": ["dev.ssh.wifi"], "value": True}))
        self.assertEqual(r["error"], "not_from_guest")


class Bench(unittest.TestCase):
    def test_bypass_applies_at_once(self):
        wire(self, bypass=True)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        r = self.c.call(id=1, cmd="settings.set", key="dev.ssh.wifi", value=True)
        self.assertTrue(r["ok"], r)
        self.assertIs(self.store.get("dev.ssh.wifi"), True)
        self.assertIn("password", self.c.call(id=2, cmd="dev.password")["result"])

    def test_without_confirm_wired_the_bridge_is_unchanged(self):
        wire(self, with_confirm=False)
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)
        self.assertTrue(self.c.call(id=1, cmd="dev.password")["ok"])


class BypassFile(unittest.TestCase):
    """The bench switch is a root-owned marker file under /run (tmpfs: never in an image); a release image has no bypass."""

    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.f = os.path.join(self.d, "bypass")

    def test_missing_is_off(self):
        self.assertFalse(confirm.Bypass(self.f, uid=os.getuid())())

    def test_a_file_owned_by_the_trusted_uid_is_on(self):
        open(self.f, "w").close()
        os.chmod(self.f, 0o600)
        self.assertTrue(confirm.Bypass(self.f, uid=os.getuid())())

    def test_a_file_owned_by_anyone_else_is_off(self):
        open(self.f, "w").close()
        self.assertFalse(confirm.Bypass(self.f, uid=os.getuid() + 1)())   # kiosk can create files, but not as root

    def test_a_group_or_world_writable_file_is_off(self):
        open(self.f, "w").close()
        os.chmod(self.f, 0o666)
        self.assertFalse(confirm.Bypass(self.f, uid=os.getuid())())

    def test_a_symlink_is_off(self):
        open(self.f + ".t", "w").close()
        os.symlink(self.f + ".t", self.f)
        self.assertFalse(confirm.Bypass(self.f, uid=os.getuid())())

    def test_the_default_path_is_on_tmpfs_and_root_only(self):
        self.assertEqual(confirm.BYPASS_PATH, "/run/eternalos-confirm-bypass")
        self.assertEqual(confirm.Bypass().uid, 0)

    def test_a_release_image_check_refuses_the_marker(self):
        sys.path.insert(0, os.path.join(HERE, "..", ".."))
        from ota import publish  # noqa: E402
        for name in ("run/eternalos-confirm-bypass", "etc/eternalos/confirm-bypass"):
            tar = os.path.join(self.d, "i.tar")
            with tarfile.open(tar, "w") as t:
                src = os.path.join(self.d, "x")
                open(src, "w").close()
                t.add(src, arcname=name)
            self.assertTrue(any("bypass" in p or "dev tool" in p for p in publish.check_artifact(tar)), name)
            self.assertEqual(publish.check_artifact(tar, allow_dev_tools=True), [], name)

    def test_the_marker_is_named_nowhere_that_ships(self):
        root = os.path.abspath(os.path.join(HERE, "..", ".."))
        hits = []
        for top in ("stage", "image", "devices", "profiles", "sysbridge", "usbbridge", "modes", "ota", "firstboot", "tools", "build.sh"):
            p = os.path.join(root, top)
            for dp, dns, fns in os.walk(p) if os.path.isdir(p) else [(os.path.dirname(p), [], [os.path.basename(p)])]:
                dns[:] = [d for d in dns if d not in ("tests", "__pycache__")]
                for fn in fns:
                    fp = os.path.join(dp, fn)
                    try:
                        text = open(fp, errors="ignore").read()
                    except OSError:
                        continue
                    if "confirm-bypass" in text:
                        hits.append(os.path.relpath(fp, root))
        self.assertEqual(sorted(hits), ["ota/publish.py", "sysbridge/confirm.py"])


class InputSocket(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.path = os.path.join(self.d, "in.sock")
        self.got = []

    def serve(self, uid):
        class Sink:
            def key(s, code, value):
                self.got.append((code, value))
        self.srv = confirm.serve_input(self.path, Sink(), uid=uid)
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(self.srv.server_close)

    def send(self, data):
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(self.path)
            s.sendall(data)
            time.sleep(0.3)

    def test_the_socket_is_private(self):
        self.serve(os.getuid())
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_keys_from_the_trusted_uid_arrive(self):
        self.serve(os.getuid())
        self.send(b"310 1\n311 1\n310 0\n")
        self.assertEqual(self.got, [(310, 1), (311, 1), (310, 0)])

    def test_another_uid_is_ignored(self):
        self.serve(os.getuid() + 1)
        try:
            self.send(b"310 1\n")
        except OSError:
            pass
        self.assertEqual(self.got, [])

    def test_junk_lines_are_skipped(self):
        self.serve(os.getuid())
        self.send(b"hello\n310\n99999999999999999999 1\n-1 1\n311 7\n311 1\n")
        self.assertEqual(self.got, [(311, 1)])


class ButtonsFeed(unittest.TestCase):
    def test_a_uinput_device_is_not_physical(self):
        d = tempfile.mkdtemp()
        os.makedirs(d + "/devices/virtual/input/input9/event9")
        os.makedirs(d + "/devices/platform/gpio-keys/input/input2/event2")
        os.makedirs(d + "/class/input")
        os.symlink(d + "/devices/virtual/input/input9/event9", d + "/class/input/event9")
        os.symlink(d + "/devices/platform/gpio-keys/input/input2/event2", d + "/class/input/event2")
        self.assertFalse(buttons.physical_input("/dev/input/event9", sysroot=d))
        self.assertTrue(buttons.physical_input("/dev/input/event2", sysroot=d))
        self.assertFalse(buttons.physical_input("/dev/input/event77", sysroot=d))   # unknown: fail closed

    def test_the_feed_sends_one_line_per_key_and_survives_no_listener(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "in.sock")
        feed = buttons.ConfirmFeed(path)
        feed.send(310, 1)                       # nobody listening: no error
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
        srv.settimeout(3)
        feed.retry_at = 0
        feed.send(310, 1)
        feed.send(311, 0)
        c, _ = srv.accept()
        c.settimeout(2)
        self.assertEqual(c.recv(64), b"310 1\n311 0\n")
        c.close()
        srv.close()


class Wiring(unittest.TestCase):
    def test_main_wires_confirm_and_the_input_socket(self):
        src = open(os.path.join(HERE, "..", "..", "sysbridge", "sysbridge.py")).read()
        self.assertRegex(src, r"confirm=\w+")
        self.assertIn("serve_input", src)
        self.assertIn("confirm_mod.from_profile(prof", src)

    def test_the_default_chord_is_l_and_r(self):
        c = confirm.from_profile({}, bypass=lambda: False)
        self.assertEqual((c.label, c.chord), ("L + R", (L, R)))

    def test_a_profile_can_name_its_own_keys(self):
        c = confirm.from_profile({"confirm": {"chord": ["KEY_F5", "KEY_F6"], "label": "F5 + F6"}}, bypass=lambda: False)
        self.assertEqual((c.chord, c.label), ((63, 64), "F5 + F6"))


if __name__ == "__main__":
    unittest.main()
