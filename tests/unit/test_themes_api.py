"""themes/api.py (themes.* commands), its sysbridge wiring and the USB bridge's THEMES verb (0x1F)."""
import json
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
from backends import FakeWifi  # noqa: E402
from sysbridge import Bridge as SysBridge  # noqa: E402
from themes import api as A, format as F  # noqa: E402
from themes.errors import ThemesError  # noqa: E402
from themeshelp import get, UserTree, make_bgm, make_body, make_smdh, sha, write_folder, write_zip  # noqa: E402
from usbbridge.files import FileService  # noqa: E402
from usbbridge.service import Bridge  # noqa: E402
from usbbridge.wire import CMD, ERR, REPLY_ERR, REPLY_OK, decode, encode  # noqa: E402

BIG = 1 << 40


def code(fn, *a):
    try:
        fn(*a)
    except ThemesError as e:
        return e.code, e.detail
    return None


class ApiCase(UserTree):
    def setUp(self):
        super().setUp()
        self.running = [False]
        self.free = [BIG]
        self.api = A.ThemesApi(self.user, self.lib, self.transfer, running_fn=lambda: self.running[0], free_fn=lambda p: self.free[0], now=lambda: 1700000000)

    def call(self, cmd, **req):
        return self.api.handle(cmd, req)

    def stage(self, name, body=None, **kw):
        write_folder(os.path.join(self.transfer, "themes-in", name), body or make_body(), **kw)
        return "themes-in/" + name

    def add(self, name, **kw):
        return self.call("themes.install", path=self.stage(name, **kw))["id"]


class Commands(ApiCase):
    def test_list_empty(self):
        r = self.call("themes.list")
        self.assertEqual((r["ready"], r["themes"], r["active"]), (True, [], {"mode": "default", "ids": []}))
        self.assertEqual(r["limits"], {"max_themes": 100, "shuffle_max": 10, "body_max": F.BODY_MAX, "bgm_max": F.BGM_MAX})
        self.assertEqual(r["free_bytes"], BIG)

    def test_install_list_activate_remove_flow(self):
        r = self.call("themes.install", path=self.stage("Mine", bgm=make_bgm(), smdh=make_smdh()))
        self.assertEqual((r["id"], r["name"], r["already"], r["warnings"], r["activated"]), ("cool-theme", "Cool Theme", False, [], False))
        row = self.call("themes.list")["themes"][0]
        self.assertEqual((row["id"], row["author"], row["has_bgm"], row["has_preview"], row["active"], row["added"]), ("cool-theme", "Tester", True, False, False, 1700000000))
        self.assertEqual(self.call("themes.activate", ids=["cool-theme"]), {"mode": "single", "ids": ["cool-theme"]})
        lst = self.call("themes.list")
        self.assertEqual((lst["active"], lst["themes"][0]["active"]), ({"mode": "single", "ids": ["cool-theme"]}, True))
        self.assertEqual(self.call("themes.remove", id="cool-theme"), {"removed": "cool-theme", "was_active": True})
        lst = self.call("themes.list")
        self.assertEqual((lst["themes"], lst["active"]["mode"], lst["active"]["ids"]), ([], "single", []))   # HOME keeps its copy
        self.assertEqual(self.call("themes.reset"), {"mode": "default"})
        self.assertEqual(self.call("themes.list")["active"]["mode"], "default")

    def test_install_from_zip_and_already(self):
        write_zip(os.path.join(self.transfer, "T.zip"), {"body_LZ.bin": make_body()})
        a = self.call("themes.install", path="T.zip")
        b = self.call("themes.install", path="T.zip")
        self.assertEqual((a["already"], b["already"], a["id"], b["id"]), (False, True, "t", "t"))

    def test_install_with_activate(self):
        r = self.call("themes.install", path=self.stage("x"), activate=True)
        self.assertEqual((r["activated"], self.call("themes.list")["active"]), (True, {"mode": "single", "ids": [r["id"]]}))

    def test_install_with_activate_while_running_keeps_the_install(self):
        self.running[0] = True
        r = self.call("themes.install", path=self.stage("x"), activate=True)
        self.assertEqual((r["activated"], r["activate_error"]), (False, "busy"))
        self.assertEqual(len(self.call("themes.list")["themes"]), 1)

    def test_shuffle(self):
        ids = [self.add("t%d" % i, body=make_body(fill=10 + i)) for i in range(3)]
        self.assertEqual(self.call("themes.activate", ids=ids), {"mode": "shuffle", "ids": ids})
        self.assertEqual(self.call("themes.list")["active"], {"mode": "shuffle", "ids": ids})

    def test_activation_with_the_bgm_flag_fixed_is_still_recognised(self):
        i = self.add("f", body=make_body(bgm_flag=0), bgm=make_bgm())
        self.call("themes.activate", ids=[i])
        self.assertEqual(self.call("themes.list")["active"], {"mode": "single", "ids": [i]})
        self.assertEqual(F.lz11_decompress(self.rd(self.theme_user, "BodyCache.bin")[:u32len(self.rd(self.theme_user, "ThemeManage.bin"))])[5], 1)

    def test_activate_refusals_write_nothing(self):
        i, j = self.add("a", body=make_body(fill=1)), self.add("b", body=make_body(fill=2))
        before = self.tree()
        for ids, want in (([], "bad_request"), (None, "bad_request"), ("a", "bad_request"), ([i, i], "bad_request"), ([i, "nope"], "not_found"),
                          (["../x"], "bad_request"), ([5], "bad_request"), ([i] * 11, "bad_request"), ([i, j, ""], "bad_request")):
            self.assertEqual((code(self.api.handle, "themes.activate", {"ids": ids}) or ("",))[0], want, repr(ids))
        self.running[0] = True
        self.assertEqual(code(self.api.handle, "themes.activate", {"ids": [i]})[0], "busy")
        self.assertEqual(code(self.api.handle, "themes.reset", {})[0], "busy")
        self.assertEqual(self.tree(), before)

    def test_list_flags_why_activation_is_not_possible(self):
        self.add("a")
        self.running[0] = True
        r = self.call("themes.list")
        self.assertEqual((r["ready"], r["reason"], len(r["themes"])), (False, "busy", 1))
        self.running[0] = False
        os.remove(os.path.join(self.home_user, "SaveData.dat"))
        r = self.call("themes.list")
        self.assertEqual((r["ready"], r["reason"], len(r["themes"]), r["active"]["mode"]), (False, "no_home", 1, "default"))

    def test_rg_ds_profile_lists_ready_once_azahar_is_stopped(self):
        """e2e 12-17: themes.list answered ready:false on the RG DS with no reason found. From the device's own `themes` block: the reason is `busy` exactly while the
        `azahar` process runs (HOME is that process, so it is busy for as long as the 3DS home is up), and ready once it is gone."""
        prof = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "devices", "rgds", "device.json")))
        prof["themes"] = dict(prof["themes"], azahar=self.user, library_dir=self.lib, transfer_dir=self.transfer)
        seen, up = [], [True]
        real = A.process_running
        A.process_running = lambda prefix: (seen.append(prefix), up[0])[1]
        try:
            api = A.from_profile(prof)
            r = api.handle("themes.list", {})
            self.assertEqual((r["ready"], r["reason"]), (False, "busy"))
            up[0] = False
            r = api.handle("themes.list", {})
            self.assertEqual(r["ready"], True); self.assertNotIn("reason", r)
        finally:
            A.process_running = real
        self.assertEqual(set(seen), {"azahar"})

    def test_remove_works_while_running_and_without_extdata(self):
        i = self.add("a")
        self.running[0] = True
        os.remove(os.path.join(self.home_user, "SaveData.dat"))
        self.assertEqual(self.call("themes.remove", id=i)["removed"], i)

    def test_space_is_checked_before_anything_is_written(self):
        self.free[0] = 100
        before = self.tree()
        self.assertEqual(code(self.api.handle, "themes.install", {"path": self.stage("x")})[0], "no_space")
        self.assertFalse(os.path.exists(self.lib) and os.listdir(self.lib))
        self.free[0] = BIG
        i = self.add("y")
        self.free[0] = 1 << 20
        self.assertEqual(code(self.api.handle, "themes.activate", {"ids": [i]})[0], "no_space")
        self.assertEqual(self.tree(), before)

    def test_preview(self):
        i = self.add("p", preview=b"\x89PNG\r\n\x1a\n" + bytes(30))
        r = self.call("themes.preview", id=i)
        self.assertEqual((r["root"], r["path"], r["size"]), ("transfer", "theme-preview.png", 38))
        self.assertEqual(get(os.path.join(self.transfer, "theme-preview.png")), b"\x89PNG\r\n\x1a\n" + bytes(30))
        j = self.add("q", body=make_body(fill=9))
        self.assertEqual(code(self.api.handle, "themes.preview", {"id": j})[0], "not_found")

    def test_bad_requests(self):
        for cmd, req in (("themes.nope", {}), ("themes.install", {}), ("themes.install", {"path": 5}), ("themes.install", {"path": "x", "activate": "yes"}),
                         ("themes.remove", {}), ("themes.preview", {"id": ""})):
            self.assertEqual((code(self.api.handle, cmd, req) or ("",))[0], "bad_request", (cmd, req))

    def test_without_transfer_dir(self):
        a = A.ThemesApi(self.user, self.lib, None)
        self.assertEqual(code(a.handle, "themes.install", {"path": "x"})[0], "bad_request")

    def test_from_profile(self):
        self.assertIsNone(A.from_profile({}))
        self.assertIsNone(A.from_profile({"themes": {}}))
        a = A.from_profile({"themes": {"azahar": self.user, "library_dir": self.lib, "transfer_dir": self.transfer}})
        self.assertEqual((a.user_dir, a.library_dir, a.transfer_dir), (self.user, self.lib, self.transfer))
        b = A.from_profile({"saves": {"transfer_dir": self.transfer, "roots": {"azahar": {"path": self.user}}}, "themes": {"library_dir": self.lib}})
        self.assertEqual(b.user_dir, self.user)

    def test_process_check_matches_a_prefix_only(self):
        self.assertFalse(A.process_running("no-such-process-xyz"))


def u32len(manage):
    return struct.unpack_from("<I", manage, 8)[0]


class SysbridgeWiring(ApiCase):
    def test_commands_and_errors_over_handle(self):
        b = SysBridge(FakeWifi({}), themes=self.api)
        r = b.handle({"cmd": "themes.install", "path": self.stage("w")})
        self.assertEqual(r["id"], "w")
        self.assertEqual(b.handle({"cmd": "themes.list"})["themes"][0]["id"], "w")
        self.running[0] = True
        with self.assertRaises(Exception) as c:
            b.handle({"cmd": "themes.activate", "ids": ["w"]})
        self.assertEqual(str(c.exception.code if hasattr(c.exception, "code") else c.exception), "busy")

    def test_unavailable(self):
        with self.assertRaises(Exception) as c:
            SysBridge(FakeWifi({})).handle({"cmd": "themes.list"})
        self.assertEqual(str(getattr(c.exception, "code", c.exception)), "themes_unavailable")


class UsbVerb(ApiCase):
    def setUp(self):
        super().setUp()
        self.fs = FileService({"transfer": {"path": self.transfer}})
        self.br = Bridge(self.fs, lambda: {"model": "t"}, themes=self.api)

    def ask(self, cmd, o, bridge=None):
        msg = (bridge or self.br).process(encode(CMD["THEMES"], 7, json.dumps(dict(o, cmd=cmd)).encode()))
        c, seq, p = decode(msg)
        self.assertEqual(seq, 7)
        return (c, json.loads(p)) if c == REPLY_OK | CMD["THEMES"] else (c, struct.unpack_from("<II", p) + (p[8:].decode(),))

    def test_verb_number_and_info(self):
        self.assertEqual(CMD["THEMES"], 0x1F)
        info = json.loads(decode(self.br.process(encode(CMD["INFO"], 1)))[2])
        self.assertTrue(info["themes"])
        self.assertFalse(json.loads(decode(Bridge(self.fs, lambda: {}).process(encode(CMD["INFO"], 1)))[2])["themes"])

    def test_round_trip(self):
        self.stage("rt")
        c, r = self.ask("themes.install", {"path": "themes-in/rt"})
        self.assertEqual((c, r["id"]), (REPLY_OK | CMD["THEMES"], "rt"))
        self.assertEqual(self.ask("themes.list", {})[1]["themes"][0]["id"], "rt")
        self.assertEqual(self.ask("themes.activate", {"ids": ["rt"]})[1], {"mode": "single", "ids": ["rt"]})
        self.assertEqual(self.ask("themes.reset", {})[1], {"mode": "default"})
        self.assertEqual(self.ask("themes.remove", {"id": "rt"})[1]["removed"], "rt")

    def test_error_mapping(self):
        self.stage("rt")
        self.ask("themes.install", {"path": "themes-in/rt"})
        for cmd, req, err, prefix in (("themes.remove", {"id": "zz"}, "NOT_FOUND", "not_found"), ("themes.remove", {"id": ""}, "BAD_REQUEST", "bad_request"),
                                      ("themes.install", {"path": "themes-in/none"}, "NOT_FOUND", "not_found"), ("themes.bogus", {}, "BAD_REQUEST", "bad_request")):
            c, (code_, _aux, msg) = self.ask(cmd, req)
            self.assertEqual((c, code_), (REPLY_ERR, ERR[err]), cmd)
            self.assertTrue(msg.startswith(prefix), msg)
        write_folder(os.path.join(self.transfer, "bad"), b"nope")
        c, (code_, _a, msg) = self.ask("themes.install", {"path": "bad"})
        self.assertEqual((code_, msg.split(":")[0]), (ERR["BAD_REQUEST"], "bad_package"))
        self.assertIn("bad_body", msg)
        self.running[0] = True
        c, (code_, _a, msg) = self.ask("themes.activate", {"ids": ["rt"]})
        self.assertEqual((code_, msg.split(":")[0]), (ERR["BAD_STATE"], "busy"))
        self.free[0] = 10
        self.running[0] = False
        c, (code_, _a, msg) = self.ask("themes.activate", {"ids": ["rt"]})
        self.assertEqual(code_, ERR["NO_SPACE"])

    def test_unsupported_and_bad_payload(self):
        b = Bridge(self.fs, lambda: {})
        self.assertEqual(self.ask("themes.list", {}, b)[1][0], ERR["UNSUPPORTED"])
        for payload in (b"not json", b"[]", json.dumps({"cmd": 5}).encode(), json.dumps({"cmd": "saves.list"}).encode()):
            c, p = decode(self.br.process(encode(CMD["THEMES"], 1, payload)))[0], None
            self.assertEqual(c, REPLY_ERR)


if __name__ == "__main__":
    unittest.main()


class OverWifi(ApiCase):
    """The same THEMES verb through the Wi-Fi WebSocket transport (usbbridge/wifi.py): logged in only, real dispatch."""
    def setUp(self):
        super().setUp()
        from test_wifi_server import Rig
        self.r = Rig()
        self.r.bridge.themes = self.api

    def tearDown(self):
        self.r.close()

    def test_needs_login_then_flow(self):
        from usbbridge.wificlient import BridgeError
        c = self.r.client(login=False)
        with self.assertRaises(BridgeError) as e:
            c.call(CMD["THEMES"], {"cmd": "themes.list"})
        self.assertEqual(e.exception.code, ERR["AUTH_REQUIRED"])
        c = self.r.client()
        self.assertTrue(c.call(CMD["INFO"])["themes"])
        self.stage("w")
        self.assertEqual(c.call(CMD["THEMES"], {"cmd": "themes.install", "path": "themes-in/w"})["id"], "w")
        self.assertEqual(c.call(CMD["THEMES"], {"cmd": "themes.activate", "ids": ["w"]}), {"mode": "single", "ids": ["w"]})
        self.assertEqual(c.call(CMD["THEMES"], {"cmd": "themes.list"})["active"], {"mode": "single", "ids": ["w"]})
        with self.assertRaises(BridgeError) as e:
            c.call(CMD["THEMES"], {"cmd": "themes.remove", "id": "nope"})
        self.assertEqual(e.exception.code, ERR["NOT_FOUND"])
        self.assertEqual(c.call(CMD["THEMES"], {"cmd": "themes.remove", "id": "w"})["was_active"], True)
