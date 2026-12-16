"""saves/api.py (the command layer shared by sysbridge and the USB bridge), its sysbridge wiring (saves.* commands), the settings
schema's Saves page and the USB bridge's SAVES verb. The destructive parts (restore, import) are covered in test_saves*.py first."""
import json
import os
import struct
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
from saves import api as sapi, store  # noqa: E402
from saves.errors import SavesError  # noqa: E402
from saveshelp import DS_SAV, SAVE, DeviceCase, rd  # noqa: E402
from test_saves_archive import code, make_zip  # noqa: E402
from saveshelp import sha  # noqa: E402


class ApiCase(DeviceCase):
    def setUp(self):
        super().setUp()
        self.populate()
        self.ver = ["0.3.1"]
        self.api = sapi.SavesApi(self.roots, self.backups, self.transfer, version_fn=lambda: self.ver[0], free_fn=self.free_fn, now=self.now)


class Commands(ApiCase):
    def test_list_empty_then_summary_lines_newest_first(self):
        r = self.api.handle("saves.list", {})
        self.assertEqual((r["backups"], r["count"]), ([], 0))
        self.assertEqual(r["summary"], "No backups yet.")
        self.api.handle("saves.backup", {}); self.clock[0] += 3600; self.ver[0] = "0.4.0"; self.api.handle("saves.backup", {})
        r = self.api.handle("saves.list", {})
        self.assertEqual(r["count"], 2)
        lines = r["summary"].split("\n")
        self.assertRegex(lines[0], r"^1\s+2027-01-15 09:00\s+0\.4\.0\s+\d+(\.\d+)? (B|KB|MB)$")
        self.assertRegex(lines[1], r"^2\s+2027-01-15 08:00\s+0\.3\.1\s")

    def test_backup_command_reports_and_refuses_for_space(self):
        r = self.api.handle("saves.backup", {})
        self.assertEqual(r["status"], "created"); self.assertIn("6", r["message"])
        self.free[0] = 1
        self.assertEqual(code(self.api.handle, "saves.backup", {}), "no_space")

    def test_restore_by_number_one_is_the_newest_listed(self):
        self.api.handle("saves.backup", {}); self.clock[0] += 60
        self.put("azahar", SAVE, b"later"); self.api.handle("saves.backup", {}); self.clock[0] += 60
        self.put("azahar", SAVE, b"latest")
        r = self.api.handle("saves.restore", {"number": "2"})            # the older backup (the original saves)
        self.assertEqual(self.get("azahar", SAVE), b"save-one" * 100)
        self.assertTrue(r["safety"])

    def test_restore_bad_number_or_id_changes_nothing(self):
        self.api.handle("saves.backup", {})
        before = self.saves_state()
        for req in ({}, {"number": "0"}, {"number": "9"}, {"number": "x"}, {"number": ""}, {"number": "-1"}, {"id": "../x"}, {"id": ""}, {"number": None}):
            self.assertIn(code(self.api.handle, "saves.restore", req), ("bad_request", "not_found"), req)
        self.assertEqual(self.saves_state(), before)

    def test_export_writes_the_zip_into_the_transfer_dir(self):
        r = self.api.handle("saves.export", {})
        self.assertEqual((r["root"], r["path"]), ("transfer", "saves-export.zip"))
        self.assertEqual(r["size"], os.path.getsize(os.path.join(self.transfer, "saves-export.zip")))
        self.api.handle("saves.backup", {})
        self.put("azahar", SAVE, b"changed")
        bid = store.list_backups(self.backups)[0]["id"]
        self.api.handle("saves.export", {"id": bid})
        import zipfile
        self.assertEqual(zipfile.ZipFile(os.path.join(self.transfer, "saves-export.zip")).read("azahar/" + SAVE), b"save-one" * 100)

    def test_export_and_import_from_the_card_for_the_settings_app(self):
        """No WebUSB: the settings app's 'Export to card' leaves transfer/saves-export.zip on the card; renamed to saves-import.zip
        (or an export from another device put there) it is what 'Import from card' takes when no path is given."""
        r = self.api.handle("saves.export", {})
        self.assertIn("transfer", r["message"]); self.assertIn("saves-export.zip", r["message"])
        os.rename(os.path.join(self.transfer, "saves-export.zip"), os.path.join(self.transfer, "saves-import.zip"))
        self.put("azahar", SAVE, b"changed")
        r = self.api.handle("saves.import", {})
        self.assertEqual(self.get("azahar", SAVE), b"save-one" * 100)
        self.assertEqual(r["imported"], 6)
        self.assertEqual(code(self.api.handle, "saves.import", {}), "not_found")               # nothing there now

    def test_import_takes_a_zip_from_the_transfer_dir_and_removes_it(self):
        make_zip(os.path.join(self.transfer, "saves-import.zip"), {"azahar/" + SAVE: b"IMPORTED"})
        r = self.api.handle("saves.import", {"path": "saves-import.zip"})
        self.assertEqual(self.get("azahar", SAVE), b"IMPORTED")
        self.assertEqual(r["imported"], 1)
        self.assertFalse(os.path.exists(os.path.join(self.transfer, "saves-import.zip")))
        self.assertTrue(store.list_backups(self.backups))               # the old saves were backed up first

    def test_import_refuses_paths_outside_the_transfer_dir_and_non_zips(self):
        before = self.saves_state()
        make_zip(os.path.join(self.tmp.name, "elsewhere.zip"), {"azahar/" + SAVE: b"X"})
        for p in ("../elsewhere.zip", os.path.join(self.tmp.name, "elsewhere.zip"), "", "a/b.zip", "x.txt", None, 5):
            self.assertIn(code(self.api.handle, "saves.import", {"path": p}), ("bad_request", "not_found"), p)
        self.assertEqual(self.saves_state(), before)

    def test_invalid_zip_is_removed_after_refusal_valid_data_is_not_touched(self):
        before = self.saves_state()
        make_zip(os.path.join(self.transfer, "saves-import.zip"), {"azahar/../x": b"x"})
        self.assertEqual(code(self.api.handle, "saves.import", {"path": "saves-import.zip"}), "bad_archive")
        self.assertEqual(self.saves_state(), before)
        self.assertEqual(os.listdir(self.transfer), [])

    def test_unknown_command(self):
        self.assertEqual(code(self.api.handle, "saves.nope", {}), "bad_request")

    def test_busy_when_another_operation_holds_the_lock(self):
        import fcntl
        self.api.handle("saves.backup", {})
        fd = os.open(os.path.join(self.backups, ".lock"), os.O_CREAT | os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            self.assertEqual(code(self.api.handle, "saves.backup", {}), "busy")
            self.assertEqual(code(self.api.handle, "saves.restore", {"number": "1"}), "busy")
        finally:
            os.close(fd)
        self.assertEqual(self.api.handle("saves.backup", {})["status"], "created")



class UpdateHook(ApiCase):
    def test_created_and_empty_let_the_update_go_on(self):
        self.assertEqual(self.api.backup_for_update("0.3.1")["status"], "created")
        import shutil
        shutil.rmtree(os.path.join(self.azahar, "sdmc")); shutil.rmtree(os.path.join(self.azahar, "nand")); shutil.rmtree(self.ms)
        self.assertEqual(self.api.backup_for_update("0.3.1")["status"], "empty")

    def test_no_space_names_the_megabytes_to_free(self):
        self.free[0] = 40                                                 # saves are 830 bytes: short by a hair -> 1 MB
        r = self.api.backup_for_update("0.3.1")
        self.assertEqual((r["status"], r["reason"], r["free_mb"]), ("skipped", "no_space", 1))
        self.free[0] = 0
        self.assertEqual(self.api.backup_for_update("0.3.1")["free_mb"], 1)

    def test_free_mb_rounds_up_from_the_shortfall(self):
        self.put("azahar", SAVE, b"\0" * (5 << 20))                      # a 5 MB save -> needs ~10 MB free
        self.free[0] = 1 << 20
        r = self.api.backup_for_update("1")
        need = r["need_bytes"]
        self.assertEqual(r["free_mb"], -(-(need - (1 << 20)) // (1 << 20)))
        self.assertGreaterEqual(r["free_mb"], 9)


class Wiring(unittest.TestCase):
    def test_from_profile(self):
        self.assertIsNone(sapi.from_profile({}))
        self.assertIsNone(sapi.from_profile({"saves": {}}))
        p = {"saves": {"backups_dir": "/b", "transfer_dir": "/t", "roots": {"a": {"path": "/a", "include": ["**"]}}}}
        a = sapi.from_profile(p, lambda: "1")
        self.assertEqual((a.backups_dir, a.transfer_dir), ("/b", "/t"))

    def test_profiles_ship_a_saves_block_that_loads(self):
        root = os.path.join(HERE, "..", "..")
        for f, key in (("stage/overlay/etc/eternalos/device.json", None), ("devices/rgds/usb-bridge.json", None)):
            d = json.load(open(os.path.join(root, f)))
            self.assertIsNotNone(sapi.from_profile(d), f)
            self.assertIn("transfer", d["usb_bridge"]["roots"], f)
            self.assertEqual(d["usb_bridge"]["roots"]["transfer"]["path"], d["saves"]["transfer_dir"], f)


class SysbridgeWiring(ApiCase):
    def bridge(self, saves=True):
        from backends import FakeWifi
        from sysbridge import Bridge
        return Bridge(FakeWifi({}), saves=self.api if saves else None)

    def test_commands_reach_the_api_and_errors_become_codes(self):
        b = self.bridge()
        self.assertEqual(b.handle({"cmd": "saves.list"})["count"], 0)
        self.assertEqual(b.handle({"cmd": "saves.backup"})["status"], "created")
        self.assertEqual(b.handle({"cmd": "saves.list"})["count"], 1)
        from backends import WifiError
        with self.assertRaises(WifiError) as e:
            b.handle({"cmd": "saves.restore", "number": "7"})
        self.assertIn(e.exception.code, ("not_found", "bad_request"))

    def test_without_saves_it_is_unavailable(self):
        from backends import WifiError
        with self.assertRaises(WifiError) as e:
            self.bridge(False).handle({"cmd": "saves.list"})
        self.assertEqual(e.exception.code, "saves_unavailable")

    def test_the_update_glue_gets_the_saves_api(self):
        b = self.bridge()
        self.assertIs(b.saves, self.api)


class SchemaPage(unittest.TestCase):
    def test_saves_rows_under_about_in_both_applets(self):   # no Saves page or home tile: the rows are the end of About
        from schema import DS_PAGES, PAGES
        for pages in (PAGES, DS_PAGES):
            self.assertNotIn("saves", [q["id"] for q in pages]); (p,) = [p for p in pages if p["id"] == "about"]
            cmds = [(r["kind"], r.get("cmd")) for r in p["rows"]]
            self.assertIn(("info", "saves.list"), cmds)
            self.assertIn(("action", "saves.backup"), cmds)
            (ex,) = [r for r in p["rows"] if r.get("cmd") == "saves.export"]
            self.assertEqual((ex["kind"], ex["show"]), ("action", "message"))
            (im,) = [r for r in p["rows"] if r.get("cmd") == "saves.import"]
            self.assertEqual((im["kind"], im["confirm"], im["show"]), ("action", True, "message"))
            (rest,) = [r for r in p["rows"] if r.get("cmd") == "saves.restore"]
            self.assertTrue(rest["confirm"])
            self.assertEqual(rest["prompt"], ["number"])
            self.assertEqual(rest["show"], "message")
            (lst,) = [r for r in p["rows"] if r.get("cmd") == "saves.list"]
            self.assertEqual(lst["field"], "summary")

    def test_generated_pages_are_current(self):
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, "..", "..", "tools", "gen-pages.py"), "--check"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


class UsbVerb(ApiCase):
    def setUp(self):
        super().setUp()
        from usbbridge.files import FileService
        from usbbridge.service import Bridge as UBridge
        self.files = FileService({"transfer": {"path": self.transfer}})
        self.ub = UBridge(self.files, lambda: {"model": "t"}, max_chunk=4096, saves=self.api)

    def call(self, cmd, o):
        from usbbridge.wire import decode, encode
        c, _, p = decode(self.ub.process(encode(cmd, 3, json.dumps(o).encode())))
        return c, p

    def test_saves_verb_runs_export_then_the_files_verbs_read_it(self):
        from usbbridge.wire import CMD, REPLY_OK
        c, p = self.call(CMD["SAVES"], {"cmd": "saves.export"})
        self.assertEqual(c, CMD["SAVES"] | REPLY_OK, p)
        r = json.loads(p)
        self.assertEqual((r["root"], r["path"]), ("transfer", "saves-export.zip"))
        c, p = self.call(CMD["GET"], {"root": "transfer", "path": "saves-export.zip", "offset": 0, "length": 4096})
        self.assertEqual(c, CMD["GET"] | REPLY_OK)
        self.assertEqual(struct.unpack_from("<Q", p)[0], r["size"])
        self.assertEqual(p[8:10], b"PK")

    def test_import_through_put_then_the_verb(self):
        from usbbridge.wire import CMD, REPLY_OK
        zp = make_zip(os.path.join(self.tmp.name, "up.zip"), {"azahar/" + SAVE: b"VIA USB"})
        data = rd(zp)
        from usbbridge.wire import crc32
        c, p = self.call(CMD["PUT_BEGIN"], {"root": "transfer", "path": "saves-import.zip", "size": len(data), "crc": crc32(data), "overwrite": True})
        h = struct.unpack("<IQ", p)[0]
        from usbbridge.wire import encode, decode
        c, _, p = decode(self.ub.process(encode(CMD["PUT_CHUNK"], 4, struct.pack("<IQ", h, 0) + data)))
        c, _, p = decode(self.ub.process(encode(CMD["PUT_END"], 5, struct.pack("<I", h))))
        self.assertEqual(c, CMD["PUT_END"] | REPLY_OK)
        c, p = self.call(CMD["SAVES"], {"cmd": "saves.import", "path": "saves-import.zip"})
        self.assertEqual(c, CMD["SAVES"] | REPLY_OK, p)
        self.assertEqual(self.get("azahar", SAVE), b"VIA USB")

    def test_errors_are_protocol_errors_with_the_saves_code_in_the_message(self):
        from usbbridge.wire import CMD, ERR, REPLY_ERR
        c, p = self.call(CMD["SAVES"], {"cmd": "saves.import", "path": "nope.zip"})
        self.assertEqual(c, REPLY_ERR)
        self.assertIn(struct.unpack_from("<I", p)[0], (ERR["NOT_FOUND"], ERR["BAD_REQUEST"]))
        c, p = self.call(CMD["SAVES"], {"cmd": "ota.apply"})            # only saves.* is served by this verb
        self.assertEqual(c, REPLY_ERR)
        self.assertEqual(struct.unpack_from("<I", p)[0], ERR["BAD_REQUEST"])

    def test_without_a_saves_service_the_verb_is_unsupported(self):
        from usbbridge.service import Bridge as UBridge
        from usbbridge.wire import CMD, ERR, REPLY_ERR, decode, encode
        ub = UBridge(self.files, lambda: {}, max_chunk=4096)
        c, _, p = decode(ub.process(encode(CMD["SAVES"], 1, b"{}")))
        self.assertEqual((c, struct.unpack_from("<I", p)[0]), (REPLY_ERR, ERR["UNSUPPORTED"]))

    def test_info_says_whether_saves_are_served(self):
        from usbbridge.wire import CMD
        c, p = self.call(CMD["INFO"], {})
        self.assertTrue(json.loads(p)["saves"])


if __name__ == "__main__":
    unittest.main()


class ReleaseVersion(unittest.TestCase):
    """The from-version in a backup name comes from the release file ota.json points at (found wrong in the VM: ota.json's
    "release" is a path, not a dict)."""
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(self.d, ignore_errors=True))

    def w(self, name, obj):
        p = os.path.join(self.d, name)
        open(p, "w").write(obj if isinstance(obj, str) else json.dumps(obj))
        return p

    def test_follows_the_release_path(self):
        rel = self.w("rel.json", {"version": "0.4.2", "build": 7})
        self.assertEqual(sapi.release_version(self.w("ota.json", {"release": rel})), "0.4.2")

    def test_inline_release_dict(self):
        self.assertEqual(sapi.release_version(self.w("ota.json", {"release": {"version": "1.0"}})), "1.0")

    def test_missing_or_bad_files_say_unknown(self):
        self.assertEqual(sapi.release_version(os.path.join(self.d, "none.json")), "unknown")
        self.assertEqual(sapi.release_version(self.w("bad.json", "{not json")), "unknown")
        self.assertEqual(sapi.release_version(self.w("o.json", {"release": os.path.join(self.d, "gone.json")})), "unknown")
        self.assertEqual(sapi.release_version(self.w("p.json", {"release": 5})), "unknown")
        self.assertEqual(sapi.release_version(self.w("q.json", {"release": {"version": ["x"]}})), "unknown")
