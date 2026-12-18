"""eternalos-usbnet.sh supervisor: key-only dropbear on EVERY link-local address of the USB interface, and its checks without forks.

2026-12-16 boot tries 2-3: the USB gateway pings ff02::1 and connects to the address that answers (the kernel's EUI-64
fe80::80ba:1cff:fe92:78b1), our listeners were on 169.254.170.2 and fe80::2 only, so the lease never reached dropbear.

docs/performance.md 5.3: the 5 s loop forked ip, ss, awk, grep and tr (22 s of child CPU in 19 min on the A55). The checks now read /sys/class/net and
/proc/net (fib_trie, if_inet6, tcp, tcp6) with shell builtins. They run here against fake sysfs/procfs trees and a PATH where ip, ss, awk, grep, tr, cat
and sed are traps that record the call: a fork of any of them fails the test.
"""
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "devices/rgds/boot/eternalos-usbnet.sh"
TRAPS = ("ip", "ss", "awk", "grep", "tr", "cat", "sed", "cut", "head")
FIB = """Main:
  +-- 0.0.0.0/0 3 0 5
     |-- 0.0.0.0
        /0 universe UNICAST
     +-- 169.254.0.0/16 2 0 1
        |-- 169.254.0.0
           /16 link UNICAST
Local:
  +-- 127.0.0.0/8 2 0 2
     |-- 127.0.0.1
        /32 host LOCAL
  +-- 169.254.170.0/24 2 0 2
     |-- 169.254.170.2
        /32 host LOCAL
     |-- 169.254.170.255
        /32 link BROADCAST
"""
FIB_NO_USB = FIB.replace("169.254.170.2\n", "169.254.170.9\n")
IF_INET6 = """\
fe8000000000000080ba1cfffe9278b1 05 40 20 80 usb0
fe800000000000000000000000000002 05 40 20 80 usb0
20010db8000000000000000000000005 05 40 00 80 usb0
fe80000000000000aaaaaaaaaaaaaaaa 02 40 20 80 wlan0
"""
TCP_HDR = "  sl  local_address rem_address   st tx_queue rx_queue tr tm->when retrnsmt   uid  timeout inode\n"


def tcp_line(local, st):
    return f"   0: {local} 00000000:0000 {st} 00000000:00000000 00:00000000 00000000     0        0 12345 1 0000000000000000 100 0 0 10 0\n"


class Env:
    """A fake sysfs/procfs plus traps. `block` runs the no-fork checks and the listener loop under dash with only the traps and a fake dropbear on PATH."""

    def __init__(self, fib=FIB, inet6=IF_INET6, tcp=(), tcp6=(), iface=True):
        self.t = tempfile.TemporaryDirectory()
        d = self.d = Path(self.t.name)
        for sub in ("bin", "run", "sys/class/net", "proc/net"):
            (d / sub).mkdir(parents=True)
        if iface:
            (d / "sys/class/net/usb0").mkdir()
        (d / "proc/net/fib_trie").write_text(fib)
        (d / "proc/net/if_inet6").write_text(inet6)
        (d / "proc/net/tcp").write_text(TCP_HDR + "".join(tcp_line(a, s) for a, s in tcp))
        (d / "proc/net/tcp6").write_text(TCP_HDR + "".join(tcp_line(a, s) for a, s in tcp6))
        for f in TRAPS:
            (d / "bin" / f).write_text(f'#!/bin/sh\necho "{f} $*" >> {d}/forks\nexit 1\n')
            (d / "bin" / f).chmod(0o755 | stat.S_IXUSR)
        (d / "bin/dropbear").write_text(f'#!/bin/sh\necho "$@" >> {d}/calls\n')
        (d / "bin/dropbear").chmod(0o755 | stat.S_IXUSR)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.t.cleanup()

    def block(self):
        m = re.search(r"^# --- no-fork checks begin.*?^# --- no-fork checks end[^\n]*\n", SCRIPT.read_text(), re.S | re.M)
        assert m, "no-fork checks block not found in eternalos-usbnet.sh"
        return m.group(0).replace("/run/eternalos/", f"{self.d}/run/").replace("/dev/kmsg", "/dev/null")

    def sh(self, body):
        # PATH keeps only the traps and the fake dropbear: any external command the checks fork is recorded and fails
        pre = 'UIF=usb0; USBA=169.254.170.2\n'
        r = subprocess.run(["/bin/sh", "-c", pre + self.block() + "\ninit_checks\n" + body], capture_output=True, text=True, env={"PATH": f"{self.d}/bin", "ETERNALOS_SYSNET": f"{self.d}/sys/class/net", "ETERNALOS_PROCNET": f"{self.d}/proc/net"})
        return r

    @property
    def forks(self):
        p = self.d / "forks"
        return p.read_text().splitlines() if p.exists() else []

    @property
    def calls(self):
        p = self.d / "calls"
        return p.read_text().splitlines() if p.exists() else []


class UsbnetListeners(unittest.TestCase):
    def test_dropbear_on_every_link_local_address_of_the_usb_interface(self):
        with Env() as e:
            r = e.sh("ensure_ll6_listeners")
            self.assertEqual(r.returncode, 0, r.stderr)
            listen = sorted(re.search(r"-p (\S+)", c).group(1) for c in e.calls)
            self.assertEqual(listen, ["[fe80:0:0:0:0:0:0:2%usb0]:22", "[fe80:0:0:0:80ba:1cff:fe92:78b1%usb0]:22"])

    def test_no_global_or_other_interface_listener(self):
        with Env() as e:
            e.sh("ensure_ll6_listeners")
            self.assertFalse([c for c in e.calls if "2001" in c or "aaaa" in c])

    def test_a_running_listener_is_not_started_again(self):
        with Env() as e:
            for a in ("fe8000000000000080ba1cfffe9278b1", "fe800000000000000000000000000002"):
                (e.d / "run" / f"dropbear6-{a}.pid").write_text(str(os.getpid()))   # alive: this test process
            e.sh("ensure_ll6_listeners")
            self.assertEqual(e.calls, [])
            (e.d / "run/dropbear6-fe800000000000000000000000000002.pid").write_text("999999999")   # dead: restarted
            e.sh("ensure_ll6_listeners")
            self.assertEqual(len(e.calls), 1)


class NoForkChecks(unittest.TestCase):
    def test_address_present_is_read_from_fib_trie(self):
        with Env() as e:
            self.assertEqual(e.sh("has_addr").returncode, 0)
            self.assertEqual(e.forks, [])

    def test_address_absent_or_interface_missing(self):
        with Env(fib=FIB_NO_USB) as e:
            self.assertEqual(e.sh("has_addr").returncode, 1)
        with Env(iface=False) as e:
            self.assertEqual(e.sh("has_addr").returncode, 1)

    def test_broadcast_entry_is_not_the_address(self):
        with Env(fib=FIB.replace("/32 host LOCAL\n     |-- 169.254.170.255", "/32 link BROADCAST\n     |-- 169.254.170.255")) as e:
            self.assertEqual(e.sh("has_addr").returncode, 1)

    def test_listening_on_the_usb_address(self):
        with Env(tcp=[("02AAFEA9:0016", "0A")]) as e:
            self.assertEqual(e.sh("listening").returncode, 0)
            self.assertEqual(e.forks, [])

    def test_listening_on_any_address_v4_and_v6(self):
        with Env(tcp=[("00000000:0016", "0A")]) as e:
            self.assertEqual(e.sh("listening").returncode, 0)
        with Env(tcp6=[("00000000000000000000000000000000:0016", "0A")]) as e:
            self.assertEqual(e.sh("listening").returncode, 0)

    def test_not_listening(self):
        cases = {"other port": dict(tcp=[("02AAFEA9:08AE", "0A")]),
                 "other address": dict(tcp=[("0100007F:0016", "0A")]),
                 "established, not listening": dict(tcp=[("02AAFEA9:0016", "01")]),
                 "nothing": dict()}
        for name, kw in cases.items():
            with self.subTest(name), Env(**kw) as e:
                self.assertEqual(e.sh("listening").returncode, 1)

    def test_the_whole_loop_body_forks_nothing_when_all_is_well(self):
        with Env(tcp=[("02AAFEA9:0016", "0A")]) as e:
            e.sh("has_addr && listening && ensure_ll6_listeners")
            self.assertEqual(e.forks, [])

    def test_the_shipped_loop_has_no_ip_ss_awk_grep_tr_forks_on_the_happy_path(self):
        text = SCRIPT.read_text()
        loop = text[text.index("bad=0\nwhile :; do"):]
        for tool in ("ss ", "awk", "grep", "tr ", "cut ", "cat "):
            self.assertNotRegex(loop, r"(^|[|;&(\s])" + tool, tool)
        self.assertNotIn("ip -4 -o addr", text)
        self.assertNotIn("ip -6 -o addr", text)


class FailsafeIsBenchOnly(unittest.TestCase):
    """5.3: bench-failsafe.sh polls every 2 s; on a release card systemd must never start it (the flag file is written by tryboot.sh only)."""

    def test_unit_is_conditioned_on_the_flag(self):
        build = (SCRIPT.parent.parent / "layer" / "install.sh").read_text()   # the bench pieces now install from the shared layer script
        unit = next(l for l in build.splitlines() if "eternalos-bench-failsafe.service\"" in l and "printf" in l)
        self.assertIn("ConditionPathExists=/run/eternalos/boot/eternalos/bench-failsafe", unit)

    def test_script_exits_at_once_without_the_flag(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(["/bin/sh", str(SCRIPT.parent / "eternalos-bench-failsafe.sh")], env={"PATH": os.environ["PATH"], "ETERNALOS_FAILSAFE_FILE": f"{d}/absent"},
                               capture_output=True, text=True, timeout=5)
            self.assertEqual(r.returncode, 0)

    def test_the_flag_is_written_by_tryboot_only(self):
        root = SCRIPT.parents[3]
        users = [str(p.relative_to(root)) for p in (root / "devices").rglob("*.sh") if re.search(r">\s*\S*eternalos/bench-failsafe\b", p.read_text())]
        self.assertEqual(users, ["devices/rgds/boot/tryboot.sh"])


class KeyDirIsNotUnderTheSharedRunDir(unittest.TestCase):
    """2026-12-17 (rgds-home-for-kyle): dropbear refuses key auth when a directory above its -D dir is group/other-writable. The layer's tmpfiles
    rule makes /run/eternalos 0777 (the kiosk user writes there), so the key dir under it ("/run/eternalos must be owned by root, and not writable by
    group or others") locked port 22 out on a booted card. The key dir lives under a root-only parent instead."""

    def test_authorized_keys_dir_is_outside_run_eternalos(self):
        text = SCRIPT.read_text()
        self.assertNotRegex(text, r"/run/eternalos/ssh\b")
        dirs = re.findall(r"dropbear\b[^\n]*?-D\s+(\S+)", text)
        self.assertTrue(dirs)
        for d in dirs:
            self.assertFalse(d.startswith("/run/eternalos/"), d)

    def test_the_shared_run_dir_is_still_world_writable(self):
        rule = (SCRIPT.parent.parent / "layer/etc/tmpfiles.d/eternalos-runtime.conf").read_text()
        self.assertRegex(rule, r"d /run/eternalos 0777")   # why the key dir cannot live there


class StateScriptOwnsTheStorageDirs(unittest.TestCase):
    """2026-12-17 (rgds-home-for-kyle): in file mode /storage is ext4 and first boot made saves/, games/<system>/ and the rest as root, so eternalos-mode
    (kiosk user) died with PermissionError on /storage/eternalos/saves/dsi and the session fell back to Azahar. `state.sh own` (kiosk ExecStartPre, as root)
    chowns the root-owned directories down to depth 2 to the kiosk user, never data/ or system/ (our private tree and the user's firmware) and never a file."""
    STATE = SCRIPT.parent / "eternalos-state.sh"

    def run_own(self, tree):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "eternalos"
            for rel in tree:
                (root / rel).mkdir(parents=True)
            (root / "system-arm64.img").write_text("x")
            bindir = Path(d) / "bin"; bindir.mkdir()
            log = Path(d) / "calls"
            (bindir / "chown").write_text('#!/bin/sh\necho "$@" >> %s\n' % log)
            (bindir / "chown").chmod(0o755)
            env = {"PATH": f"{bindir}:{os.environ['PATH']}", "ETERNALOS_OWN_ROOT": str(root), "ETERNALOS_OWN_UID": "4242"}
            r = subprocess.run(["/bin/sh", str(self.STATE), "own"], env=env, capture_output=True, text=True, timeout=10)
            calls = log.read_text().splitlines() if log.exists() else []
            return r, calls, root

    def test_chowns_the_dirs_to_depth_2_but_not_data_system_or_files(self):
        r, calls, root = self.run_own(["saves", "games/dsi", "games/3ds", "data/azahar", "system/ds", "art/deep/er"])
        self.assertEqual(r.returncode, 0, r.stderr)
        got = sorted(c.split()[-1].replace(str(root), "") for c in calls)
        self.assertEqual(got, ["/art", "/art/deep", "/games", "/games/3ds", "/games/dsi", "/saves"])
        for c in calls:
            self.assertTrue(c.startswith("4242:4242 "), c)

    def test_a_missing_root_changes_nothing_and_exits_clean(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run(["/bin/sh", str(self.STATE), "own"], env={"PATH": os.environ["PATH"], "ETERNALOS_OWN_ROOT": f"{d}/absent"}, capture_output=True, text=True, timeout=10)
            self.assertEqual(r.returncode, 0)

    def test_the_kiosk_unit_runs_it_as_root_before_the_session(self):
        inst = (SCRIPT.parent.parent / "layer" / "install.sh").read_text()
        self.assertRegex(inst, r"ExecStartPre=\+/etc/eternalos/state\.sh own")


if __name__ == "__main__":
    unittest.main()
