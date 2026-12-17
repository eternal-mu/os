"""UBootEnv: the RG DS card's boot control. It reads and writes the one text file the card's boot.scr reads (eternalos/env.txt on the esp), never
anything else, atomically (temp + fsync + rename), with the esp mounted only for the moment. Fake env directory, fake mount runner, fake partitions.
The whole update lifecycle against the real boot.cmd is in test_rgds_ab_update.py."""
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))
from ota.api import build_bootctl  # noqa: E402
from ota.bootctl import UBootEnv  # noqa: E402
from ota.errors import OtaError  # noqa: E402

def _rd(path):
    with open(path) as f: return f.read()


def _wr(path, text):
    with open(path, "w") as f: f.write(text)


T = {"system_a": "/dev/p/sa", "system_b": "/dev/p/sb", "boot_a": "/dev/p/ba", "boot_b": "/dev/p/bb"}


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="ubootenv-")
        self.addCleanup(shutil.rmtree, self.d, True)
        os.makedirs(os.path.join(self.d, "esp", "eternalos"))
        self.env = os.path.join(self.d, "esp", "eternalos", "env.txt")
        self.slot_file = os.path.join(self.d, "slot")
        self.set("boot_slot=a\nboot_try=3\nboot_ok=1\n")
        self.cmds = []

    def set(self, text, booted="a"):
        with open(self.env, "w") as f: f.write(text)
        with open(self.slot_file, "w") as f: f.write(booted + "\n")

    def vars(self):
        with open(self.env) as f: text = f.read()
        return dict(l.split("=", 1) for l in text.splitlines() if "=" in l)

    def bc(self, **kw):
        kw.setdefault("env_path", self.env); kw.setdefault("slot_file", self.slot_file); kw.setdefault("cmdline", lambda: "quiet")
        return UBootEnv(T, **kw)


class Reads(Base):
    def test_fresh_card(self):
        b = self.bc()
        self.assertEqual((b.booted(), b.active(), b.is_successful("a"), b.is_successful("b"), b.is_unbootable("b")), ("a", "a", True, False, False))
        self.assertEqual((b.target("system", "b"), b.target("boot", "a")), ("/dev/p/sb", "/dev/p/ba"))

    def test_booted_from_the_slot_file_or_the_kernel_line(self):
        self.assertEqual(self.bc().booted(), "a")
        os.remove(self.slot_file)
        self.assertEqual(self.bc(cmdline=lambda: "console=tty0 eternalos.slot=b quiet").booted(), "b")
        with self.assertRaises(OtaError):
            self.bc(cmdline=lambda: "quiet").booted()
        _wr(self.slot_file, "zz")
        with self.assertRaises(OtaError):
            self.bc(cmdline=lambda: "quiet").booted()

    def test_unreadable_env_reads_as_the_script_treats_it(self):
        for raw in ("", "\x00\xff garbage", "boot_slot=zz\nboot_try=9\nboot_ok=0\n", "boot_slot=b\nboot_try=3\n"):
            with self.subTest(raw):
                self.set(raw)
                b = self.bc()
                self.assertEqual((b.active(), b.is_successful("a")), ("a", True))  # boot.scr: slot a, 3 tries, confirmed
        os.remove(self.env)
        self.assertEqual(self.bc().active(), "a")

    def test_tries_and_flags_for_the_other_slot(self):
        self.set("boot_slot=b\nboot_try=2\nboot_ok=0\nok_a=1\nbad_b=0\n")
        b = self.bc()
        self.assertEqual((b.active(), b.tries_left("b"), b.is_successful("b"), b.is_successful("a")), ("b", 2, False, True))
        self.set("boot_slot=a\nboot_try=3\nboot_ok=1\nbad_b=1\n")
        self.assertEqual((b.is_unbootable("b"), b.tries_left("b")), (True, 0))


class Writes(Base):
    def test_set_active_is_one_atomic_write_that_keeps_the_old_slot_good(self):
        b = self.bc()
        calls = []
        real = os.replace
        os.replace = lambda s, d: (calls.append((os.path.basename(s), os.path.basename(d))), real(s, d))[1]
        try:
            b.set_active("b")
        finally:
            os.replace = real
        self.assertEqual(calls, [("env.txt.tmp", "env.txt")])
        v = self.vars()
        self.assertEqual((v["boot_slot"], v["boot_try"], v["boot_ok"], v["ok_a"], v["ok_b"], v.get("bad_b", "0")), ("b", "3", "0", "1", "0", "0"))
        self.assertFalse(os.path.exists(self.env + ".tmp"))
        self.assertEqual(os.listdir(os.path.dirname(self.env)), ["env.txt"])

    def test_mark_successful_confirms_only_the_running_active_slot(self):
        self.set("boot_slot=b\nboot_try=1\nboot_ok=0\nok_a=1\n", booted="b")
        b = self.bc()
        with self.assertRaises(OtaError):
            b.mark_successful("a")  # not the one we run
        self.assertEqual(self.vars()["boot_ok"], "0")
        b.mark_successful("b")
        v = self.vars()
        self.assertEqual((v["boot_slot"], v["boot_ok"], v["boot_try"], v["ok_b"], v["ok_a"]), ("b", "1", "3", "1", "1"))

    def test_mark_successful_refuses_when_the_script_booted_something_else_than_boot_slot(self):
        self.set("boot_slot=a\nboot_try=3\nboot_ok=1\n", booted="b")  # we run b but the env says a: do not confirm anything
        with self.assertRaises(OtaError):
            self.bc().mark_successful("b")

    def test_mark_unbootable_never_hits_the_running_slot(self):
        b = self.bc()
        with self.assertRaises(OtaError):
            b.mark_unbootable("a")
        self.assertEqual(_rd(self.env), "boot_slot=a\nboot_try=3\nboot_ok=1\n")  # untouched
        b.mark_unbootable("b")
        self.assertEqual((self.vars()["bad_b"], self.vars()["ok_b"]), ("1", "0"))
        self.assertTrue(b.is_unbootable("b"))

    def test_unknown_variables_survive_a_write(self):
        self.set("boot_slot=a\nboot_try=3\nboot_ok=1\nfuture_flag=xyz\n")
        self.bc().set_active("b")
        self.assertEqual(self.vars()["future_flag"], "xyz")

    def test_bad_slot_names_are_refused_before_any_write(self):
        before = _rd(self.env)
        for fn in (lambda b: b.set_active("c"), lambda b: b.set_active(""), lambda b: b.set_active(None), lambda b: b.mark_unbootable("../x"),
                   lambda b: b.mark_successful("")):
            with self.assertRaises(OtaError):
                fn(self.bc())
        self.assertEqual(_rd(self.env), before)

    def test_a_failed_write_leaves_the_old_file_and_no_temp(self):
        before = _rd(self.env)
        real = os.replace
        os.replace = lambda s, d: (_ for _ in ()).throw(OSError("read-only file system"))
        try:
            with self.assertRaises(OtaError):
                self.bc().set_active("b")
        finally:
            os.replace = real
        self.assertEqual(_rd(self.env), before)
        self.assertEqual(os.listdir(os.path.dirname(self.env)), ["env.txt"])

    def test_refuses_to_write_where_there_is_no_eternalos_directory(self):
        shutil.rmtree(os.path.dirname(self.env))
        os.makedirs(os.path.join(self.d, "esp", "other"))  # a mount of something that is not our esp
        with self.assertRaises(OtaError):
            self.bc().set_active("b")
        self.assertEqual(os.listdir(os.path.join(self.d, "esp")), ["other"])
        self.assertEqual(os.listdir(os.path.join(self.d, "esp", "other")), [])

    def test_missing_env_file_is_created_fresh_in_an_existing_eternalos_dir(self):
        os.remove(self.env)
        self.bc().set_active("b")
        self.assertEqual((self.vars()["boot_slot"], self.vars()["boot_ok"]), ("b", "0"))


class Mounting(Base):
    def fake(self, argv):
        self.cmds.append(argv)
        return ""

    def test_esp_is_mounted_for_the_operation_and_always_unmounted(self):
        b = self.bc(esp_dev="/dev/disk/by-partlabel/esp", mountpoint=os.path.join(self.d, "esp"), runner=self.fake)
        b.active()
        b.set_active("b")
        kinds = [c[0] for c in self.cmds]
        self.assertEqual(kinds, ["mount", "umount", "mount", "umount"])
        self.assertIn("ro", self.cmds[0][self.cmds[0].index("-o") + 1].split(","))  # a read mounts read-only
        self.assertIn("rw", self.cmds[2][self.cmds[2].index("-o") + 1].split(","))
        self.assertEqual(self.cmds[0][-2:], ["/dev/disk/by-partlabel/esp", os.path.join(self.d, "esp")])

    def test_unmount_even_when_the_write_fails_and_a_mount_failure_is_an_error(self):
        b = self.bc(esp_dev="/dev/x", mountpoint=os.path.join(self.d, "esp"), runner=self.fake)
        with self.assertRaises(OtaError):
            b.set_active("zz")
        def failing(argv):
            if argv[0] == "mount":
                raise OtaError("bootctl_failed", "mount: no such device")
            return ""
        b = self.bc(esp_dev="/dev/x", mountpoint=os.path.join(self.d, "esp"), runner=failing)
        before = _rd(self.env)
        with self.assertRaises(OtaError):
            b.set_active("b")
        self.assertEqual(_rd(self.env), before)


class Config(unittest.TestCase):
    def test_api_builds_it_from_ota_json(self):
        b = build_bootctl({"type": "uboot", "targets": T, "esp": "/dev/disk/by-partlabel/esp", "mountpoint": "/run/eternalos/esp"})
        self.assertIsInstance(b, UBootEnv)
        self.assertEqual(b.target("system", "a"), "/dev/p/sa")
        with self.assertRaises(OtaError):
            build_bootctl({"type": "uboot"})  # no targets: refuse, never guess a block device

    def test_the_cards_ota_json_names_the_four_partitions_and_the_esp(self):
        import json
        c = json.loads(_rd(os.path.join(os.path.dirname(__file__), "..", "..", "devices/rgds/card/bootctl.json")))
        self.assertEqual(c["type"], "uboot")
        self.assertEqual({k: v.rsplit("/", 1)[1] for k, v in c["targets"].items()}, {k: k for k in T})
        self.assertTrue(all(v.startswith("/dev/disk/by-partlabel/") for v in c["targets"].values()))
        self.assertEqual(c["esp"], "/dev/disk/by-partlabel/esp")

    def test_card_ota_json_is_the_shared_one_with_the_ab_block(self):
        import json, subprocess, tempfile
        root = os.path.join(os.path.dirname(__file__), "..", "..", "devices/rgds")
        out = os.path.join(tempfile.mkdtemp(prefix="otacfg-"), "ota.json")
        subprocess.run([sys.executable, os.path.join(root, "card/ota-config.py"), os.path.join(root, "ota.json"), os.path.join(root, "card/bootctl.json"), out], check=True)
        got, base = json.loads(_rd(out)), json.loads(_rd(os.path.join(root, "ota.json")))
        self.assertEqual(got["bootctl"]["type"], "uboot")
        self.assertEqual({k: v for k, v in got.items() if k != "bootctl"}, {k: v for k, v in base.items() if k != "bootctl" and not k.startswith("_")})
        self.assertIsInstance(build_bootctl(got["bootctl"]), UBootEnv)  # what sysbridge does with it

    def test_ota_config_refuses_a_card_that_could_not_install(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("otacfg", os.path.join(os.path.dirname(__file__), "..", "..", "devices/rgds/card/ota-config.py"))
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        for bad in ({}, {"type": "none"}, {"type": "uboot", "targets": {}, "esp": "x"}, {"type": "uboot", "targets": {k: "/d" for k in m.SLOT_KEYS}}):
            with self.assertRaises(SystemExit):
                m.merge({"a": 1}, bad)


if __name__ == "__main__":
    unittest.main()
