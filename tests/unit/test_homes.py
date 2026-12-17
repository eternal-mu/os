"""Which homes are on (modes/common/homes.py, sysbridge `homes.status`, USB bridge HOMES, eternalos-mode's refusal). No home is required on
its own: setup needs at least one complete home (3DS, DS or DSi)."""
import json, os, subprocess, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(ROOT, "modes", "common")); sys.path.insert(0, os.path.join(ROOT, "sysbridge")); sys.path.insert(0, HERE); sys.path.insert(0, ROOT)
import homes, modelib  # noqa: E402
import firstboot as fb  # noqa: E402
from test_firstboot import put_3ds, put_ds, put_dsi, blob  # noqa: E402

MODES = homes.load_modes()
MODE_BIN = os.path.join(ROOT, "modes", "eternalos-mode")


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp(prefix="homes-"); self.sys = self.t + "/eternalos/system"; os.makedirs(self.sys)
        self.img = self.t + "/image"; self.put_pack()          # the image ships TWiLight Menu++; its home also needs the DSi files
        old = os.environ.get("ETERNALOS_IMAGE_ROOT"); os.environ["ETERNALOS_IMAGE_ROOT"] = self.img
        self.addCleanup(lambda: os.environ.__setitem__("ETERNALOS_IMAGE_ROOT", old) if old is not None else os.environ.pop("ETERNALOS_IMAGE_ROOT", None))

    def put_pack(self):
        for rel in MODES["modes"]["twilight"]["image_files"].values(): blob(self.img + rel, 1024)

    def st(self, roots=None):
        r = fb.scan([self.sys] if roots is None else roots, MODES)
        return {h["id"]: h for h in r["homes"]}, r


class Status(Base):
    def test_shape_has_no_required_flag(self):
        h, r = self.st()
        self.assertEqual(sorted(r), ["homes", "items", "modes", "ready"])
        self.assertEqual([x["id"] for x in r["homes"]], ["3ds", "ds", "dsi", "hb", "twilight", "psp"])
        self.assertEqual(sorted(r["homes"][0]), ["enabled", "id", "label", "missing"])

    def test_none_present(self):
        h, r = self.st()
        self.assertFalse(r["ready"]); self.assertFalse(any(x["enabled"] for x in h.values()))
        self.assertEqual(h["ds"]["missing"], ["bios9", "bios7", "firmware"])
        self.assertEqual(h["dsi"]["missing"], ["bios9", "bios7", "bios9i", "bios7i", "firmware", "nand"])

    def test_all_present(self):
        put_3ds(self.sys); put_ds(self.sys); put_dsi(self.sys)
        h, r = self.st()
        self.assertTrue(r["ready"]); self.assertTrue(all(x["enabled"] and not x["missing"] for k, x in h.items() if k not in ("hb", "psp")))   # psp is opt-in and never needed; hb needs the image's launcher (test_hb_home.py)

    def test_only_3ds(self):
        put_3ds(self.sys); h, r = self.st()
        self.assertTrue(r["ready"]); self.assertEqual({k: v["enabled"] for k, v in h.items()}, {"3ds": True, "ds": False, "dsi": False, "hb": False, "twilight": False, "psp": False})

    def test_only_ds(self):
        put_ds(self.sys); h, r = self.st()
        self.assertTrue(r["ready"]); self.assertEqual({k: v["enabled"] for k, v in h.items()}, {"3ds": False, "ds": True, "dsi": False, "hb": False, "twilight": False, "psp": False})
        self.assertEqual(h["dsi"]["missing"], ["bios9i", "bios7i", "firmware", "nand"])   # the DS BIOS is shared

    def test_only_dsi_files_is_not_enough_without_the_ds_bios(self):
        put_dsi(self.sys); h, r = self.st()                                               # put_dsi has no ds/ files
        self.assertEqual(h["dsi"]["missing"], ["bios9", "bios7"]); self.assertFalse(r["ready"])

    def test_only_dsi_with_the_ds_bios_it_shares(self):
        put_dsi(self.sys); blob(self.sys + "/ds/bios7.bin", 16384); blob(self.sys + "/ds/bios9.bin", 4096)
        h, r = self.st()
        self.assertTrue(h["dsi"]["enabled"]); self.assertFalse(h["ds"]["enabled"]);
        self.assertTrue(r["ready"])

    def test_each_single_file_missing_turns_only_its_homes_off(self):
        files = MODES["modes"]["dsi"]["files"]
        for role, rel in files.items():
            put_3ds(self.sys); put_ds(self.sys); put_dsi(self.sys); blob(self.sys + "/" + MODES["modes"]["ds"]["files"]["firmware"], 262144)
            os.remove(self.sys + "/" + rel)
            h, r = self.st()
            self.assertFalse(h["dsi"]["enabled"], role); self.assertEqual(h["dsi"]["missing"], [role]); self.assertTrue(h["3ds"]["enabled"], role)
            self.assertEqual(h["ds"]["enabled"], role not in ("bios9", "bios7"), role)
            self.assertTrue(r["ready"])
            blob(self.sys + "/" + rel, 262144 if role == "firmware" else {"bios9": 4096, "bios7": 16384, "bios9i": 65536, "bios7i": 65536, "nand": 240 * 1024 * 1024}[role])

    def test_wrong_size_is_missing(self):
        put_ds(self.sys); blob(self.sys + "/ds/bios9.bin", 10)
        self.assertEqual(self.st()[0]["ds"]["missing"], ["bios9"])

    def test_absent_unreadable_or_odd_storage_is_off_not_a_crash(self):
        for roots in ([self.t + "/nope"], [""], [None], [], [self.t + "/eternalos/system/ds/bios9.bin"]):
            h, r = self.st(roots)
            self.assertFalse(r["ready"], roots); self.assertFalse(any(x["enabled"] for x in h.values()))
        os.makedirs(self.sys + "/ds"); os.chmod(self.sys + "/ds", 0)
        try: self.assertFalse(self.st()[0]["ds"]["enabled"])
        finally: os.chmod(self.sys + "/ds", 0o755)

    def test_unreadable_modes_json_leaves_3ds_only(self):
        self.assertEqual([h["id"] for h in homes.load_modes(self.t + "/none.json")["modes"] and homes.status(homes.load_modes(self.t + "/none.json"), [self.sys])], ["3ds"])
        self.assertEqual([h["id"] for h in homes.status({"modes": {}}, [self.sys])], [])

    def test_symlinked_file_does_not_count(self):
        put_ds(self.sys); os.remove(self.sys + "/ds/bios9.bin"); blob(self.t + "/x.bin", 4096); os.symlink(self.t + "/x.bin", self.sys + "/ds/bios9.bin")
        self.assertEqual(self.st()[0]["ds"]["missing"], ["bios9"])

    def test_first_enabled_is_modes_json_order(self):
        put_ds(self.sys); put_3ds(self.sys)
        self.assertEqual(modelib.first_enabled(MODES, self.t), "3ds")
        for f in os.listdir(self.sys + "/3ds/sysdata"): os.remove(self.sys + "/3ds/sysdata/" + f)
        self.assertEqual(modelib.first_enabled(MODES, self.t), "ds")


class Phase(Base):
    def test_ds_only_card_goes_straight_home_and_no_files_means_missing(self):
        self.assertEqual(fb.phase(True, False, False, False), "missing")
        put_ds(self.sys); r = fb.scan([self.sys], MODES)
        self.assertEqual(fb.phase(True, False, r["ready"], r["modes"]["3ds"]["ok"]), "home")

    def test_homes_method_and_bridge_verb_agree(self):
        put_ds(self.sys)
        f = fb.FirstBoot(self.t + "/fb.json", roots=[self.sys], storage=self.t + "/eternalos", need_mount=False)
        h = f.homes()
        self.assertEqual(sorted(h), ["homes", "ready"]); self.assertTrue(h["ready"])
        self.assertEqual({x["id"]: x["enabled"] for x in h["homes"]}, {"3ds": False, "ds": True, "dsi": False, "hb": False, "twilight": False, "psp": False})
        put_3ds(self.sys); self.assertTrue(f.homes()["homes"][0]["enabled"])           # recomputed each call: no reboot
        from usbbridge import usbd
        fn = usbd.homes_from_profile({"system": {"path": self.sys}})
        self.assertEqual(fn(), f.homes()); self.assertIsNone(usbd.homes_from_profile({}))


class ModeCli(Base):
    def run_mode(self, *a):
        env = dict(os.environ, ETERNALOS_NO_TRANSITION="1", PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, MODE_BIN, *a, "--storage", self.t], capture_output=True, text=True, env=env, timeout=30)

    def test_switch_to_a_disabled_home_refuses_and_starts_nothing(self):
        for m in ("ds", "dsi"):
            r = self.run_mode(m)
            self.assertNotEqual(r.returncode, 0, m); self.assertIn("off", r.stderr); self.assertIn("EternalOS Connect", r.stderr)
            self.assertNotIn("melonDS", r.stdout)

    def test_status_lists_homes(self):
        put_ds(self.sys)
        hs = modelib.homes_status(MODES, self.t)    # what `eternalos-mode status` prints under "homes"
        self.assertEqual([h["enabled"] for h in hs], [False, True, False, False, False, False])     # 3DS apps is off here: no launcher in the test image

    def test_validate_refuses_with_the_roles(self):
        with self.assertRaises(modelib.SwitchError) as e: modelib.validate("dsi", MODES, None, lambda m: ["nand"])
        self.assertIn("nand", str(e.exception)); self.assertIn("Connect", str(e.exception))

    def test_boot_with_3ds_missing_and_ds_present_starts_ds(self):
        put_ds(self.sys)
        self.assertEqual(modelib.first_enabled(MODES, self.t), "ds")

    def test_boot_with_nothing_starts_nothing(self):
        r = self.run_mode("--boot")
        self.assertEqual(r.returncode, 4); self.assertIn("no home", r.stderr)


if __name__ == "__main__":
    unittest.main()


class BridgeVerb(Base):
    def test_homes_request_is_read_only_and_follows_a_copy(self):
        from usbbridge.files import FileService
        from usbbridge.service import Bridge
        from usbbridge.wire import CMD
        from usbbridge import usbd
        svc = FileService({"system": {"path": self.sys}})
        b = Bridge(svc, lambda: {}, homes_fn=usbd.homes_from_profile({"system": {"path": self.sys}}))
        r = json.loads(b.handle(CMD["HOMES"], b"{}"))
        self.assertEqual((r["ready"], [h["enabled"] for h in r["homes"]]), (False, [False, False, False, False, False, False]))
        put_ds(self.sys)                                    # what a bridge copy into the `system` root leaves behind
        r = json.loads(b.handle(CMD["HOMES"], b"{}"))
        self.assertEqual((r["ready"], [h["enabled"] for h in r["homes"]]), (True, [False, True, False, False, False, False]))
        from usbbridge.wire import ProtocolError
        with self.assertRaises(ProtocolError): Bridge(svc, lambda: {}).handle(CMD["HOMES"], b"{}")


class TwilightHome(Base):
    def test_enabled_with_the_dsi_files_and_the_pack(self):
        put_dsi(self.sys); blob(self.sys + "/ds/bios7.bin", 16384); blob(self.sys + "/ds/bios9.bin", 4096)
        h, r = self.st(); self.assertTrue(h["twilight"]["enabled"]); self.assertEqual(h["twilight"]["missing"], [])

    def test_needs_the_dsi_files(self):
        put_ds(self.sys); h, r = self.st()
        self.assertFalse(h["twilight"]["enabled"]); self.assertEqual(h["twilight"]["missing"], ["bios9i", "bios7i", "firmware", "nand"])

    def test_off_without_its_pack_in_the_image(self):
        put_dsi(self.sys); blob(self.sys + "/ds/bios7.bin", 16384); blob(self.sys + "/ds/bios9.bin", 4096)
        os.remove(self.img + MODES["modes"]["twilight"]["image_files"]["twilight"])
        h, r = self.st(); self.assertFalse(h["twilight"]["enabled"]); self.assertEqual(h["twilight"]["missing"], ["twilight"])
        self.assertTrue(h["dsi"]["enabled"])                                  # the DSi home does not need the pack

    def test_a_symlinked_pack_file_does_not_count(self):
        put_dsi(self.sys); blob(self.sys + "/ds/bios7.bin", 16384); blob(self.sys + "/ds/bios9.bin", 4096)
        p = self.img + MODES["modes"]["twilight"]["image_files"]["twilight_menu"]; blob(self.t + "/real", 10); os.remove(p); os.symlink(self.t + "/real", p)
        h, r = self.st(); self.assertEqual(h["twilight"]["missing"], ["twilight_menu"])
