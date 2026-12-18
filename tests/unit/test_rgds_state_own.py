"""devices/rgds/boot/eternalos-state.sh `own` (the kiosk unit's ExecStartPre, root): the `find ... ! -user` sweep that hands root-owned folders under the state root
to the kiosk user. Host test, no root: `find` and `chown` are stubs on PATH that record their arguments. It fixes folders, skips data/ and system/, and does
nothing on an empty, missing or unreadable root (fail safe)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

STATE = Path(__file__).resolve().parents[2] / "devices/rgds/boot/eternalos-state.sh"


class StateOwn(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="state-own-"))
        self.addCleanup(__import__("shutil").rmtree, self.d, True)
        self.bin, self.root = self.d / "bin", self.d / "eternalos"
        self.bin.mkdir()

    def stub(self, name, body):
        p = self.bin / name
        p.write_text("#!/bin/sh\n" + body)
        p.chmod(0o755)

    def run_own(self, root=None, uid="1000"):
        env = {"PATH": f"{self.bin}:/usr/bin:/bin", "ETERNALOS_OWN_ROOT": str(root or self.root), "ETERNALOS_OWN_UID": uid}
        r = subprocess.run(["/bin/sh", str(STATE), "own"], env=env, capture_output=True, text=True, timeout=10)
        return r, self.lines("chown"), self.lines("find")

    def lines(self, name):
        p = self.d / (name + ".log")
        return p.read_text().splitlines() if p.exists() else []

    def stubs(self, found=""):
        self.stub("chown", 'echo "$*" >> %s/chown.log\n' % self.d)
        self.stub("find", 'echo "$*" >> %s/find.log\n%s' % (self.d, "".join("echo %s\n" % f for f in found.split())))

    def test_the_sweep_is_shallow_directories_only_and_leaves_data_and_system_out(self):
        self.root.mkdir(); self.stubs()
        r, _, find = self.run_own()
        self.assertEqual(r.returncode, 0, r.stderr)
        args = find[0]
        for want in ("-mindepth 1", "-maxdepth 2", "-type d", "! -user 1000", f"! -path {self.root}/data", f"! -path {self.root}/data/*",
                     f"! -path {self.root}/system", f"! -path {self.root}/system/*"):
            self.assertIn(want, args)
        self.assertNotIn("-exec", args); self.assertNotIn("-delete", args)

    def test_each_folder_find_reports_is_chowned_to_the_kiosk_user_and_nothing_else(self):
        self.root.mkdir(); self.stubs(f"{self.root}/saves {self.root}/games/dsi")
        r, chown, _ = self.run_own()
        self.assertEqual((r.returncode, chown), (0, [f"1000:1000 {self.root}/saves", f"1000:1000 {self.root}/games/dsi"]))

    def test_with_the_real_find_a_root_owned_tree_is_fixed_and_data_is_not(self):
        for rel in ("saves", "games/3ds", "data/azahar/nand", "system/ds"):
            (self.root / rel).mkdir(parents=True)
        (self.root / "system-arm64.img").write_text("x")
        self.stub("chown", 'echo "$*" >> %s/chown.log\n' % self.d)           # find is the real one
        r, chown, _ = self.run_own(uid="4242")                               # nothing here is owned by 4242, as if root's
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(c.split()[1].replace(str(self.root), "") for c in chown), ["/games", "/games/3ds", "/saves"])

    def test_folders_the_kiosk_user_already_owns_are_left_alone(self):
        (self.root / "saves").mkdir(parents=True); self.stub("chown", 'echo "$*" >> %s/chown.log\n' % self.d)
        r, chown, _ = self.run_own(uid=str(os.getuid()))
        self.assertEqual((r.returncode, chown), (0, []))

    def test_an_empty_root_changes_nothing(self):
        self.root.mkdir(); self.stub("chown", 'echo "$*" >> %s/chown.log\n' % self.d)
        r, chown, _ = self.run_own()
        self.assertEqual((r.returncode, chown), (0, []))

    def test_a_missing_root_runs_neither_find_nor_chown(self):
        self.stubs(f"{self.d}/absent/x")
        r, chown, find = self.run_own(root=self.d / "absent")
        self.assertEqual((r.returncode, chown, find), (0, [], []))

    def test_a_find_that_fails_chowns_nothing_and_does_not_fail_the_boot(self):
        self.root.mkdir(); self.stub("chown", 'echo "$*" >> %s/chown.log\n' % self.d); self.stub("find", "exit 1\n")
        r, chown, _ = self.run_own()
        self.assertEqual((r.returncode, chown), (0, []))


if __name__ == "__main__":
    unittest.main()
