"""USB debugging (adb): the dev.adb.usb setting, the gadget function add/remove against a fake configfs, the service toggle, the ewdbd config."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "sysbridge"))
sys.path.insert(0, os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
from adb import Adb, conf_text, key_lines  # noqa: E402
from backends import FakeWifi  # noqa: E402
from store import Store  # noqa: E402
from sysbridge import Bridge  # noqa: E402
from usbbridge import gadget as G  # noqa: E402

PROFILE = {"name": "Test Device", "device": "testdev", "usb_bridge": {"gadget": {"name": "eternalos", "serial": "ser1"}}}


class Rig:
    """A temp configfs with the gadget the way usbd leaves it (NCM + bridge function, UDC bound), a fake systemctl and mount."""
    def __init__(self, test, profile=PROFILE, udc="fake.udc"):
        self.tmp = tempfile.TemporaryDirectory()
        test.addCleanup(self.tmp.cleanup)
        t = self.tmp.name
        self.cfs = G.Configfs(os.path.join(t, "cfs"))
        g = G.Gadget({"ncm": True}, self.cfs)
        g.build()
        self.cfs.w(("eternalos", "UDC"), udc)
        self.calls, self.udc_log, self.fail = [], [], set()
        self.ffs = os.path.join(t, "ffs")
        self.store = Store(os.path.join(t, "s.json"))
        self.adb = Adb(self.store, profile, state_dir=os.path.join(t, "state"), run_dir=os.path.join(t, "run"), cfs=self.cfs,
                       runner=self.run, mount=self.mount, ready_timeout=0.3, sleep=lambda s: None)
        self.adb.ffs_dir = self.ffs

    def run(self, argv):
        self.calls.append(list(argv))
        self.udc_log.append(self.cfs.r("eternalos", "UDC"))
        if argv[:2] == ["systemctl", "start"]:
            if "start" not in self.fail:
                os.makedirs(self.ffs, exist_ok=True)
                open(os.path.join(self.ffs, "ep1"), "w").close()
            return 1 if "start" in self.fail else 0
        if argv[:2] == ["systemctl", "is-active"]:
            return 1 if "dead" in self.fail else 0
        return 0

    def mount(self, up):
        self.calls.append(["mount" if up else "umount"])
        return "mount" not in self.fail

    def sysctl(self):
        return [c[1:] for c in self.calls if c[0] == "systemctl"]

    def conf(self):
        return os.path.join(self.tmp.name, "run", "ewdbd.conf")


class Setting(unittest.TestCase):
    def test_default_off_and_in_memory(self):
        s = Store(None)
        self.assertFalse(s.get("dev.adb.usb"))
        a = Adb(s)  # no state_dir: touches nothing
        self.assertFalse(a.reconcile())
        s.set("dev.adb.usb", True)
        self.assertTrue(a.reconcile())
        self.assertTrue(a.status()["running"])
        s.set("dev.adb.usb", False)
        self.assertTrue(a.reconcile())
        self.assertFalse(a.status()["running"])

    def test_bridge_applies_setting_and_exposes_status(self):
        b = Bridge(FakeWifi({"aps": []}), store=Store(None), profile=PROFILE)
        st = b.handle({"cmd": "dev.adb"}) if hasattr(b, "handle") else None
        if st is None:
            self.skipTest("no handle()")
        self.assertFalse(st["enabled"])
        self.assertEqual(st["auth"][:4], "none")
        b.handle({"cmd": "settings.set", "key": "dev.adb.usb", "value": True})
        self.assertTrue(b.adb.on)
        self.assertIn("warning", b.handle({"cmd": "dev.adb"}))


class GadgetFunction(unittest.TestCase):
    def test_add_and_remove_keep_other_functions(self):
        r = Rig(self)
        links = lambda: sorted(os.listdir(r.cfs.p("eternalos", "configs", "c.1")) )
        before = links()
        self.assertIn("ncm.usb0", before)
        self.assertIn(G.Gadget.FUNC, before)
        G.rebound(r.cfs, "eternalos", lambda: G.add_function(r.cfs, "eternalos"))
        self.assertIn(G.ADB_FUNC, links())
        self.assertTrue(G.function_linked(r.cfs, "eternalos"))
        self.assertEqual(r.cfs.r("eternalos", "UDC"), "fake.udc")
        G.rebound(r.cfs, "eternalos", lambda: G.remove_function(r.cfs, "eternalos"))
        self.assertEqual(links(), before)
        self.assertFalse(os.path.exists(r.cfs.p("eternalos", "functions", G.ADB_FUNC)))

    def test_rebound_unbinds_during_change_and_rebinds_after_failure(self):
        r = Rig(self)
        seen = []

        def boom():
            seen.append(r.cfs.r("eternalos", "UDC"))
            raise RuntimeError("x")
        with self.assertRaises(RuntimeError):
            G.rebound(r.cfs, "eternalos", boom)
        self.assertEqual(seen, [""])
        self.assertEqual(r.cfs.r("eternalos", "UDC"), "fake.udc")

    def test_unbound_gadget_is_not_rebound(self):
        r = Rig(self, udc="")
        self.assertIsNone(G.rebound(r.cfs, "eternalos", lambda: G.add_function(r.cfs, "eternalos")))
        self.assertEqual(r.cfs.r("eternalos", "UDC"), "")

    def test_gadget_teardown_removes_adb_function(self):
        r = Rig(self)
        G.add_function(r.cfs, "eternalos")
        g = G.Gadget({"ncm": True}, r.cfs)
        g.conf = "c.1"
        g.teardown()
        self.assertFalse(os.path.exists(r.cfs.p("eternalos", "functions", G.ADB_FUNC)))


class Service(unittest.TestCase):
    def test_enable_orders_unbind_function_mount_start_rebind(self):
        r = Rig(self)
        r.store.set("dev.adb.usb", True)
        self.assertTrue(r.adb.reconcile())
        self.assertEqual(r.calls, [["mount"], ["systemctl", "start", "eternalos-adb.service"]])
        self.assertEqual(r.udc_log, [""])  # ewdbd was started while the UDC was unbound
        self.assertEqual(r.cfs.r("eternalos", "UDC"), "fake.udc")
        self.assertTrue(G.function_linked(r.cfs, "eternalos"))
        self.assertTrue(r.adb.status()["running"])
        self.assertTrue(os.path.exists(r.conf()))
        self.assertIn("ncm.usb0", os.listdir(r.cfs.p("eternalos", "configs", "c.1")))
        self.assertIn(G.Gadget.FUNC, os.listdir(r.cfs.p("eternalos", "configs", "c.1")))

    def test_second_reconcile_is_a_noop_and_restarts_a_dead_service(self):
        r = Rig(self)
        r.store.set("dev.adb.usb", True)
        r.adb.reconcile()
        r.calls.clear()
        self.assertFalse(r.adb.reconcile())
        self.assertEqual(r.sysctl(), [["is-active", "--quiet", "eternalos-adb.service"]])
        r.fail.add("dead")
        r.adb.reconcile()
        self.assertIn(["restart", "eternalos-adb.service"], r.sysctl())

    def test_disable_stops_service_removes_function_and_keeps_ncm(self):
        r = Rig(self)
        r.store.set("dev.adb.usb", True)
        r.adb.reconcile()
        r.calls.clear()
        r.store.set("dev.adb.usb", False)
        self.assertTrue(r.adb.reconcile())
        self.assertEqual(r.sysctl(), [["stop", "eternalos-adb.service"]])
        self.assertFalse(G.function_linked(r.cfs, "eternalos"))
        self.assertIn("ncm.usb0", os.listdir(r.cfs.p("eternalos", "configs", "c.1")))
        self.assertEqual(r.cfs.r("eternalos", "UDC"), "fake.udc")
        self.assertFalse(r.adb.status()["running"])

    def test_off_by_default_touches_nothing(self):
        r = Rig(self)
        self.assertFalse(r.adb.reconcile())
        self.assertEqual(r.calls, [])
        self.assertFalse(G.function_linked(r.cfs, "eternalos"))

    def test_failed_start_rolls_back(self):
        r = Rig(self)
        r.fail.add("start")
        r.store.set("dev.adb.usb", True)
        r.adb.reconcile()
        self.assertFalse(G.function_linked(r.cfs, "eternalos"))
        self.assertEqual(r.cfs.r("eternalos", "UDC"), "fake.udc")
        self.assertFalse(r.adb.status()["running"])
        self.assertIn("failed", r.adb.status()["state"])

    def test_waits_for_the_gadget_then_enables(self):
        r = Rig(self)
        r.adb.gadget = "later"
        r.store.set("dev.adb.usb", True)
        r.adb.reconcile()
        self.assertEqual(r.adb.status()["state"], "waiting for the USB gadget")
        self.assertEqual(r.calls, [])
        r.adb.gadget = "eternalos"
        r.adb.reconcile()
        self.assertTrue(r.adb.status()["running"])


class Config(unittest.TestCase):
    def test_conf_maps_names_and_commands(self):
        c = conf_text(PROFILE, "/var/lib/eternalos/adb", "/var/lib/eternalos/adb/serial")
        for want in ("name = eternalos", "model = Test Device", "device = testdev", "getprop = ewdbd getprop", "screencap = ewdbd screencap",
                     "reboot = systemctl reboot", "usb = ffs:/dev/usb-ffs/adb"):
            self.assertIn(want, c)
        self.assertNotIn("[keys]", c)

    def test_keys_from_buttons_toml(self):
        b = {"input": [{"names": ["DualSense", "x"], "grab": True}, {"names": ["gpio-keys"], "grab": False}],
             "keys": {"home": "BTN_MODE", "power": "KEY_POWER", "volume_up": "KEY_VOLUMEUP", "other": "KEY_X"}}
        self.assertEqual(key_lines(b), ["HOME = DualSense BTN_MODE", "POWER = gpio-keys KEY_POWER", "VOLUME_UP = gpio-keys KEY_VOLUMEUP"])
        self.assertEqual(key_lines(None), [])
        self.assertEqual(key_lines({"keys": {"home": "BTN_MODE"}}), [])

    def test_conf_written_with_buttons_when_present(self):
        r = Rig(self)
        d = os.path.join(r.tmp.name, "devices", "testdev")
        os.makedirs(d)
        open(os.path.join(d, "buttons.toml"), "w").write('[[input]]\nnames = ["pad"]\n[keys]\nhome = "BTN_MODE"\n')
        r.adb.devices_dir = os.path.join(r.tmp.name, "devices")
        r.store.set("dev.adb.usb", True)
        r.adb.reconcile()
        self.assertIn("HOME = pad BTN_MODE", open(r.conf()).read())
        self.assertIn("ser1", open(os.path.join(r.tmp.name, "state", "serial")).read())


class Schema(unittest.TestCase):
    def test_schema_row_and_default(self):
        from schema import KEYS, PAGES
        self.assertEqual(KEYS["dev.adb.usb"][3], False)
        dev = next(p for p in PAGES if p["id"] == "developer")
        self.assertIn({"kind": "setting", "key": "dev.adb.usb"}, dev["rows"])
        self.assertTrue(any(r.get("cmd") == "dev.adb" and r.get("field") == "warning" for r in dev["rows"]))


if __name__ == "__main__":
    unittest.main()
