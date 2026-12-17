"""RG DS bench one-shot (ROCKNIX-hosted boot.scr) guarantees, and the merge of the bench layer into a card devpack.

2026-12-17: rc3 was one-shot booted, the USB gadget never came back and ROCKNIX never returned. The bench failsafe is a userspace unit and the boot.scr
watchdog is fed by the kernel itself once dw_wdt probes (WATCHDOG_HANDLE_BOOT_ENABLED), so a kernel that is alive but stuck (or a boot with no failsafe unit
in its devpack) never resets. These tests pin the two fixes: the kernel must not feed a watchdog it did not open, and the card devpack can be given the
bench layer (usbnet, rescue, failsafe, device profile, kiosk drop-in) without taking the other kernel's modules or firmware."""
import os
import re
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
CMD = open(os.path.join(REPO, "devices/rgds/boot/boot-rocknix.cmd")).read()
MERGE = os.path.join(REPO, "devices/rgds/boot/merge-devpack.py")


def lines():
    return [l for l in CMD.splitlines() if l.strip() and not l.lstrip().startswith("#")]


class BootScrWatchdog(unittest.TestCase):
    def bootargs(self):
        return re.search(r"setenv bootargs (.*)", CMD).group(1)

    def test_kernel_does_not_feed_a_watchdog_it_did_not_open(self):
        self.assertIn("watchdog.handle_boot_enabled=0", self.bootargs())

    def test_flag_consumed_then_watchdog_armed_then_kernel_booted(self):
        ls = lines()
        idx = lambda pat: next(i for i, l in enumerate(ls) if re.search(pat, l))
        self.assertLess(idx(r"fatwrite"), idx(r"mw\.l 0xfe600000"))
        self.assertLess(idx(r"mw\.l 0xfe60000c"), idx(r"^\s*booti "))

    def test_initrd_opens_the_watchdog_on_the_same_command_line(self):
        self.assertIn("eternalos.wdt=1", self.bootargs())


def squash(root, out):
    subprocess.run(["mksquashfs", root, out, "-quiet", "-no-progress", "-noappend"], check=True, stdout=subprocess.DEVNULL)


def listing(path):
    r = subprocess.run(["unsquashfs", "-l", path], check=True, capture_output=True, text=True).stdout
    return {l.replace("squashfs-root", "", 1) for l in r.splitlines() if l.startswith("squashfs-root/")}


def cat(path, name):
    return subprocess.run(["unsquashfs", "-cat", path, name], check=True, capture_output=True, text=True).stdout


FAILSAFE_UNIT = "etc/systemd/system/eternalos-bench-failsafe.service"
FAILSAFE_WANT = "etc/systemd/system/multi-user.target.wants/eternalos-bench-failsafe.service"


def bench_devpack(t, out, with_bench, wants=True):
    """A small devpack.sqfs: a card's (no bench layer) or one carrying the bench failsafe unit and its enable link."""
    root = tempfile.mkdtemp(dir=t)
    put(root, "etc/eternalos/device.json", "card-profile")
    put(root, "etc/eternalos/ota.json", "card-ota-with-slots")
    if with_bench:
        put(root, FAILSAFE_UNIT, "[Unit]\n")
        put(root, "etc/eternalos/bench-failsafe.sh", "x")
        if wants:
            os.makedirs(os.path.join(root, os.path.dirname(FAILSAFE_WANT)), exist_ok=True)
            os.symlink("/" + FAILSAFE_UNIT, os.path.join(root, FAILSAFE_WANT))
    squash(root, out)


def put(root, rel, text="x"):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(text)


@unittest.skipUnless(subprocess.run(["which", "mksquashfs"], capture_output=True).returncode == 0, "squashfs-tools missing")
class MergeDevpack(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        card, bench = os.path.join(self.t, "card"), os.path.join(self.t, "bench")
        put(card, "usr/lib/modules/7.3.5/extra/mali_kbase.ko", "card-kbase")
        put(card, "usr/lib/firmware/a.bin", "card-fw")
        put(card, "usr/lib/eternalos-gpu/libmali.so.1", "card-libmali")
        put(card, "etc/systemd/system/kiosk.service.d/gpu.conf", "[Service]\nEnvironment=LD_LIBRARY_PATH=/usr/lib/eternalos-gpu\n")
        put(card, "etc/eternalos/ota.json", "card-ota-with-slots")
        put(card, "etc/eternalos/storage.sh", "card-storage")
        put(bench, "usr/lib/modules/7.3.5/extra/mali_kbase.ko", "OTHER-KERNEL-KBASE")
        put(bench, "usr/lib/modules/7.3.5/kernel/x.ko", "OTHER-KERNEL")
        put(bench, "usr/lib/firmware/b.bin", "bench-fw")
        put(bench, "usr/lib/eternalos-gpu/libmali.so.1", "bench-libmali")
        put(bench, "usr/lib/eternalos-gpu/egl/libEGL.so.1", "egl")
        put(bench, "etc/systemd/system/kiosk.service.d/gpu.conf", "[Service]\nEnvironment=LD_LIBRARY_PATH=/usr/lib/eternalos-gpu/egl:/usr/lib/eternalos-gpu\n")
        put(bench, "etc/eternalos/ota.json", "bench-ota-no-slots")
        put(bench, "etc/eternalos/device.json", "rgds-profile")
        put(bench, "etc/eternalos/usbnet.sh", "usbnet")
        put(bench, "etc/eternalos/bench-failsafe.sh", "failsafe")
        for n, d in (("card", card), ("bench", bench)):
            squash(d, os.path.join(self.t, n + ".sqfs"))
        self.card, self.bench, self.out = (os.path.join(self.t, n) for n in ("card.sqfs", "bench.sqfs", "out.sqfs"))

    def merge(self, *extra):
        return subprocess.run([sys.executable, MERGE, self.card, self.bench, self.out, *extra], capture_output=True, text=True)

    def test_bench_layer_is_added(self):
        self.assertEqual(self.merge().returncode, 0)
        names = listing(self.out)
        for n in ("/etc/eternalos/usbnet.sh", "/etc/eternalos/bench-failsafe.sh", "/etc/eternalos/device.json", "/usr/lib/eternalos-gpu/egl/libEGL.so.1"):
            self.assertIn(n, names)

    def test_the_other_kernels_modules_and_firmware_never_come_across(self):
        self.merge()
        names = listing(self.out)
        self.assertNotIn("/usr/lib/modules/7.3.5/kernel/x.ko", names)
        self.assertNotIn("/usr/lib/firmware/b.bin", names)
        self.assertEqual(cat(self.out, "usr/lib/modules/7.3.5/extra/mali_kbase.ko"), "card-kbase")
        self.assertEqual(cat(self.out, "usr/lib/firmware/a.bin"), "card-fw")

    def test_card_libmali_and_update_config_win(self):
        self.merge()
        self.assertEqual(cat(self.out, "usr/lib/eternalos-gpu/libmali.so.1"), "card-libmali")
        self.assertEqual(cat(self.out, "etc/eternalos/ota.json"), "card-ota-with-slots")

    def test_bench_kiosk_dropin_wins_so_sway_gets_the_mali_egl(self):
        self.merge()
        self.assertIn("/egl", cat(self.out, "etc/systemd/system/kiosk.service.d/gpu.conf"))

    def test_card_only_files_survive(self):
        self.merge()
        self.assertEqual(cat(self.out, "etc/eternalos/storage.sh"), "card-storage")

    def test_missing_input_fails_and_writes_nothing(self):
        r = subprocess.run([sys.executable, MERGE, self.card, os.path.join(self.t, "nope.sqfs"), self.out], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(self.out))

    def test_refuses_to_overwrite_an_input(self):
        r = subprocess.run([sys.executable, MERGE, self.card, self.bench, self.card], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(cat(self.card, "etc/eternalos/storage.sh"), "card-storage")


STAGE = os.path.join(REPO, "devices/rgds/boot/morning-stage.sh")


class MorningStage(unittest.TestCase):
    """devices/rgds/boot/morning-stage.sh DIR [mode] [secs]: pushes a prepared piece set to /flash/eternalos over ssh (checked by sha256 on the device), then arms tryboot.sh.
    Here ssh is `sh -c` and /flash a temp dir (FLASH, NO_REMOUNT=1)."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.src = os.path.join(self.t, "set")
        self.flash = os.path.join(self.t, "flash")
        for f in ("Image", "initrd.img", "kver", "eternalos-boot.conf", "boot.scr", "dtb/rk3568-anbernic-rg-ds.dtb"):
            put(self.src, f, f * 3)
        bench_devpack(self.t, os.path.join(self.src, "devpack.sqfs"), with_bench=True)
        put(self.src, "tryboot.sh", "#!/bin/sh\necho \"$@\" > \"$(dirname \"$0\")/armed\"\n")
        os.chmod(os.path.join(self.src, "tryboot.sh"), 0o755)
        os.makedirs(os.path.join(self.flash, "eternalos"))
        put(self.flash, "eternalos/Image", "OLD")
        self.env = dict(os.environ, SSH="sh -c", FLASH=self.flash, NO_REMOUNT="1", LOCK="/dev/null")

    def run_stage(self, *args, src=None):
        return subprocess.run(["bash", STAGE, src or self.src, *args], capture_output=True, text=True, env=self.env)

    def test_pieces_land_with_their_content_and_tryboot_is_armed(self):
        r = self.run_stage("real", "600")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(open(os.path.join(self.flash, "eternalos/Image")).read(), "Image" * 3)
        self.assertTrue(os.path.exists(os.path.join(self.flash, "eternalos/dtb/rk3568-anbernic-rg-ds.dtb")))
        self.assertEqual(open(os.path.join(self.flash, "eternalos/armed")).read().strip(), "real 600")
        self.assertEqual([n for n in os.listdir(os.path.join(self.flash, "eternalos")) if n.endswith(".new")], [])

    def test_default_is_mode_real_with_a_600_s_failsafe(self):
        self.run_stage()
        self.assertEqual(open(os.path.join(self.flash, "eternalos/armed")).read().strip(), "real 600")

    def test_a_missing_piece_changes_nothing_and_arms_nothing(self):
        os.remove(os.path.join(self.src, "devpack.sqfs"))
        r = self.run_stage("real")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(open(os.path.join(self.flash, "eternalos/Image")).read(), "OLD")
        self.assertFalse(os.path.exists(os.path.join(self.flash, "eternalos/armed")))

    def test_a_piece_that_arrives_damaged_is_not_moved_into_place_and_nothing_is_armed(self):
        ssh = os.path.join(self.t, "damaging-ssh")
        open(ssh, "w").write("#!/bin/sh\nsh -c \"$1\" || exit $?\ncase \"$1\" in *\"cat > \"*Image.new*) echo X >> " + self.flash + "/eternalos/Image.new;; esac\n")
        os.chmod(ssh, 0o755)
        self.env["SSH"] = ssh
        r = self.run_stage("real")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(open(os.path.join(self.flash, "eternalos/Image")).read(), "OLD")
        self.assertFalse(os.path.exists(os.path.join(self.flash, "eternalos/armed")))
        self.assertEqual([n for n in os.listdir(os.path.join(self.flash, "eternalos")) if n.endswith(".new")], [])

    def test_a_devpack_without_the_bench_layer_gets_it_before_it_is_staged(self):
        """2026-12-17 (fulltest.17): a CI build's own devpack was staged as it came: no failsafe, no usbnet, no rescue. Every staged devpack now carries the bench layer."""
        bench_devpack(self.t, os.path.join(self.src, "devpack.sqfs"), with_bench=False)
        before = open(os.path.join(self.src, "devpack.sqfs"), "rb").read()
        r = self.run_stage("real", "600")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        names = listing(os.path.join(self.flash, "eternalos/devpack.sqfs"))
        for n in ("/" + FAILSAFE_UNIT, "/" + FAILSAFE_WANT, "/etc/eternalos/usbnet.sh", "/etc/systemd/system/eternalos-rescue.service", "/etc/eternalos/firstboot.json"):
            self.assertIn(n, names)
        self.assertEqual(cat(os.path.join(self.flash, "eternalos/devpack.sqfs"), "etc/eternalos/ota.json"), "card-ota-with-slots")
        self.assertEqual(open(os.path.join(self.src, "devpack.sqfs"), "rb").read(), before, "the source set is never rewritten")
        self.assertEqual(open(os.path.join(self.flash, "eternalos/armed")).read().strip(), "real 600")

    def test_a_devpack_that_already_has_the_bench_layer_is_staged_byte_for_byte(self):
        self.assertEqual(self.run_stage("real").returncode, 0)
        self.assertEqual(open(os.path.join(self.flash, "eternalos/devpack.sqfs"), "rb").read(), open(os.path.join(self.src, "devpack.sqfs"), "rb").read())

    def test_mode_must_be_known(self):
        self.assertNotEqual(self.run_stage("bogus").returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.flash, "eternalos/armed")))


TRYBOOT = os.path.join(REPO, "devices/rgds/boot/tryboot.sh")


class TryBootRefusal(unittest.TestCase):
    """devices/rgds/boot/tryboot.sh arms a one-shot only when the staged devpack holds the bench failsafe unit and its enable link, and the failsafe has seconds.
    Here /flash is a temp dir (TRYBOOT_FLASH, TRYBOOT_NO_REMOUNT=1); on the device the devpack is looked into by mounting it (no unsquashfs on ROCKNIX)."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.f = os.path.join(self.t, "flash")
        put(self.f, "extlinux/extlinux.conf", "ROCKNIX-CONF")
        put(self.f, "eternalos/Image", "img")
        put(self.f, "eternalos/boot.scr", "eternalos-rocknix script")
        self.env = dict(os.environ, TRYBOOT_FLASH=self.f, TRYBOOT_NO_REMOUNT="1")
        os.environ.pop("FAILSAFE_SEC", None)

    def devpack(self, **kw):
        bench_devpack(self.t, os.path.join(self.f, "eternalos/devpack.sqfs"), **kw)

    def arm(self, *args):
        return subprocess.run(["sh", TRYBOOT, *args], capture_output=True, text=True, env={k: v for k, v in self.env.items() if k != "FAILSAFE_SEC"})

    def assertNotArmed(self, r):
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.f, "extlinux/extlinux.conf")), "extlinux.conf must stay: the next boot is ROCKNIX")
        self.assertFalse(os.path.exists(os.path.join(self.f, "boot.scr")))
        self.assertFalse(os.path.exists(os.path.join(self.f, "eternalos/mode")))

    def test_devpack_without_the_failsafe_unit_is_refused(self):
        self.devpack(with_bench=False)
        r = self.arm("real")
        self.assertNotArmed(r)
        self.assertIn("failsafe", r.stderr + r.stdout)

    def test_failsafe_unit_that_is_not_enabled_is_refused(self):
        self.devpack(with_bench=True, wants=False)
        self.assertNotArmed(self.arm("real"))

    def test_no_devpack_at_all_is_refused(self):
        self.assertNotArmed(self.arm("real"))

    def test_a_devpack_that_is_not_a_squashfs_is_refused(self):
        put(self.f, "eternalos/devpack.sqfs", "not a squashfs, eternalos-bench-failsafe.service")
        self.assertNotArmed(self.arm("real"))

    def test_devpack_with_the_failsafe_arms_with_600_seconds_by_default(self):
        self.devpack(with_bench=True)
        r = self.arm("real")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(open(os.path.join(self.f, "eternalos/bench-failsafe")).read().strip(), "600")
        self.assertFalse(os.path.exists(os.path.join(self.f, "extlinux/extlinux.conf")))
        self.assertTrue(os.path.exists(os.path.join(self.f, "boot.scr")))

    def test_explicit_seconds_are_kept(self):
        self.devpack(with_bench=True)
        self.assertEqual(self.arm("real", "90").returncode, 0)
        self.assertEqual(open(os.path.join(self.f, "eternalos/bench-failsafe")).read().strip(), "90")

    def test_seconds_that_are_not_a_positive_number_are_refused(self):
        self.devpack(with_bench=True)
        for bad in ("0", "abc", "-5", "1e3"):
            self.assertNotArmed(self.arm("real", bad))


if __name__ == "__main__":
    unittest.main()
