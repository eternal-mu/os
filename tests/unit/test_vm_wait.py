"""The VM suites' bounded waits and skip summaries (tests/vm-wait.sh), run with fake probes."""
import os, subprocess, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def sh(body):
    p = subprocess.run(["bash", "-c", f'export VM_SLEEP=true; source "{ROOT}/tests/vm-wait.sh"; {body}'],
                       capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout


class VmWait(unittest.TestCase):
    def test_poll_returns_at_once_on_success(self):
        rc, out = sh('n=0; probe() { n=$((n+1)); echo -n "$n " >&2; return 0; }; vm_poll 120 3 probe; echo rc=$?')
        self.assertIn("rc=0", out)

    def test_poll_is_bounded(self):
        rc, out = sh('n=0; probe() { n=$((n+1)); return 1; }; vm_poll 120 3 probe; echo rc=$? n=$n')
        self.assertIn("rc=1 n=40", out)

    def test_home_never_up_without_system_files_is_skip(self):
        rc, out = sh('vm_home_up() { return 1; }; vm_home_files() { return 1; }; vm_wait_home 120; echo rc=$?')
        self.assertIn("SKIP: HOME needs the 3DS system files", out)
        self.assertIn("rc=3", out)

    def test_home_never_up_with_system_files_is_fail(self):
        rc, out = sh('vm_home_up() { return 1; }; vm_home_files() { return 0; }; vm_wait_home 120; echo rc=$?')
        self.assertIn("FAIL: HOME did not start", out)
        self.assertIn("rc=1", out)

    def test_home_up_is_ok(self):
        rc, out = sh('vm_home_up() { return 0; }; vm_home_files() { return 1; }; vm_wait_home 120; echo rc=$?')
        self.assertIn("rc=0", out)

    def test_home_drawn_wait_returns_when_the_probe_says_so_and_is_bounded(self):
        rc, out = sh('n=0; vm_home_drawn() { n=$((n+1)); [ $n -ge 5 ]; }; vm_wait_home_drawn 300; echo rc=$? n=$n')
        self.assertIn("rc=0 n=5", out)
        rc, out = sh('n=0; vm_home_drawn() { n=$((n+1)); return 1; }; vm_wait_home_drawn 30; echo rc=$? n=$n')
        self.assertIn("rc=1 n=10", out)      # 30 s at the 3 s default interval

    def test_poweroff_screen_waits_for_home_not_a_fixed_time(self):
        text = open(f"{ROOT}/tests/poweroff-screen.sh").read()
        self.assertIn("vm_wait_home_drawn", text)
        self.assertNotRegex(text, r"sleep \$\{BOOT_WAIT")

    def test_all_skipped_summary(self):
        rc, out = sh('vm_all_skipped classic-vm 0 7; echo rc=$?')
        self.assertIn("classic-vm: SKIP", out)
        self.assertIn("rc=0", out)

    def test_some_ran_is_not_all_skipped(self):
        rc, out = sh('vm_all_skipped classic-vm 2 5; echo rc=$?')
        self.assertIn("rc=1", out)
        self.assertNotIn("SKIP", out)

    def test_suites_use_the_helpers(self):
        for f, needle in (("classic-vm.sh", "vm_all_skipped"), ("applets-vm.sh", "vm_home_or_exit"),
                          ("games-vm.sh", "vm_home_or_exit"), ("crash-reports-vm.sh", "vm_home_or_exit")):
            self.assertIn(needle, open(f"{ROOT}/tests/{f}").read(), f)


if __name__ == "__main__":
    unittest.main()
