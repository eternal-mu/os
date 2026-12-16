"""stage/overlay/usr/local/bin/eternalos-zram: compressed swap (zram, zstd, 50% of RAM) so a RAM-hungry Azahar degrades instead of being OOM-killed
(the image has no swap otherwise; docs/memory.md). Runs against a fake /sys, /proc and stubbed modprobe/mkswap/swapon; the VM check is
tests/zram-vm.sh."""
import os, subprocess, tempfile, unittest

SCRIPT = os.environ.get("ZRAM_SCRIPT") or os.path.join(os.path.dirname(__file__), "..", "..", "stage", "overlay", "usr", "local", "bin", "eternalos-zram")
UNIT = os.path.join(os.path.dirname(SCRIPT), "..", "..", "..", "etc", "systemd", "system", "eternalos-zram.service")


class Zram(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.sys = self.d + "/sys"; self.proc = self.d + "/proc"; os.makedirs(self.sys + "/block/zram0"); os.makedirs(self.proc + "/vm")
        for f in ("disksize", "comp_algorithm"): open(self.sys + "/block/zram0/" + f, "w").close()
        open(self.d + "/meminfo", "w").write("MemTotal:        2956000 kB\nMemFree:         1000000 kB\n")
        os.mkdir(self.d + "/bin"); self.calls = self.d + "/calls"
        for c in ("modprobe", "mkswap", "swapon"):
            open(self.d + "/bin/" + c, "w").write('#!/bin/sh\necho "%s $*" >> %s\nexit ${STUB_RC_%s:-0}\n' % (c, self.calls, c.upper()))
            os.chmod(self.d + "/bin/" + c, 0o755)

    def run_it(self, **env):
        e = dict(os.environ, PATH=self.d + "/bin:" + os.environ["PATH"], ZR_SYS=self.sys, ZR_PROC=self.proc, ZR_MEMINFO=self.d + "/meminfo", ZR_DEV="/dev/zram0", **env)
        return subprocess.run(["bash", SCRIPT], env=e, capture_output=True, text=True, timeout=30)

    def rd(self, p):
        return open(p).read().strip()

    def log(self):
        return open(self.calls).read().splitlines() if os.path.exists(self.calls) else []

    def test_disksize_is_half_of_ram_and_zstd(self):
        r = self.run_it(); self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(int(self.rd(self.sys + "/block/zram0/disksize")), 2956000 * 1024 // 2)
        self.assertEqual(self.rd(self.sys + "/block/zram0/comp_algorithm"), "zstd")

    def test_swap_is_made_and_enabled_with_high_priority_after_sizing(self):
        self.run_it()
        self.assertEqual(self.log(), ["modprobe zram", "mkswap /dev/zram0", "swapon -p 100 /dev/zram0"])

    def test_swappiness_and_page_cluster_set_for_zram(self):
        self.run_it()
        self.assertEqual(self.rd(self.proc + "/vm/swappiness"), "100"); self.assertEqual(self.rd(self.proc + "/vm/page-cluster"), "0")

    def test_percent_is_configurable(self):
        self.run_it(ZR_PERCENT="25")
        self.assertEqual(int(self.rd(self.sys + "/block/zram0/disksize")), 2956000 * 1024 // 4)

    def test_no_zram_device_fails_safe(self):
        subprocess.run(["find", self.sys + "/block", "-mindepth", "1", "-delete"])
        r = self.run_it(); self.assertEqual(r.returncode, 0)          # boot never fails on it
        self.assertNotIn("swapon -p 100 /dev/zram0", self.log())

    def test_unreadable_meminfo_does_nothing(self):
        open(self.d + "/meminfo", "w").write("garbage\n")
        r = self.run_it(); self.assertEqual(r.returncode, 0)
        self.assertEqual(self.rd(self.sys + "/block/zram0/disksize"), ""); self.assertNotIn("swapon -p 100 /dev/zram0", self.log())

    def test_mkswap_failure_skips_swapon(self):
        r = self.run_it(STUB_RC_MKSWAP="1"); self.assertEqual(r.returncode, 0)
        self.assertNotIn("swapon -p 100 /dev/zram0", self.log())

    def test_unit_runs_it_before_the_kiosk(self):
        u = open(UNIT).read()
        self.assertIn("ExecStart=/usr/local/bin/eternalos-zram", u); self.assertIn("Before=kiosk.service", u); self.assertIn("Type=oneshot", u)


if __name__ == "__main__":
    unittest.main()
