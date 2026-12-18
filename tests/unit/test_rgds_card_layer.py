"""The shipped RG DS card carries the full RG DS device layer (2026-12-17, rc3 check).

rc3's devices/rgds/card/assemble.sh built a bare devpack: no RG DS device.json (the image said qemu-vm), no DSI-2/DSI-1 splash.conf (A/B health never confirmed a slot, boot.cmd fell back to
the empty slot b after 3 boots), no Connect-roots / dma_heap / /run/eternalos tmpfiles, a kiosk drop-in without the Mali EGL for sway (llvmpipe crashed it), no azahar.env, no panfrost blacklist,
no Vulkan WSI layer. These tests pin: ONE shared layer (devices/rgds/layer/install.sh) feeds both the card and the bench build; the card has every piece; the bench-only pieces are NOT in the
card; the WSI layer comes from a pinned upstream source, never from ROCKNIX."""
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CARD = os.path.join(REPO, "devices/rgds/card")
LAYER = os.path.join(REPO, "devices/rgds/layer/install.sh")
RELEASE_PIECES = [
    "etc/eternalos/device.json",
    "etc/eternalos/splash.conf",
    "etc/eternalos/azahar.env",
    "etc/eternalos/pre-azahar",
    "etc/eternalos/clear-shader-flag.sh",
    "etc/eternalos/device",
    "etc/eternalos/screens.json",
    "etc/eternalos/sway.conf",
    "etc/eternalos/splash-top.png",
    "etc/eternalos/splash-bottom.png",
    "etc/systemd/system/kiosk.service.d/gpu.conf",
    "etc/systemd/system/eternalos-splash.service",
    "etc/tmpfiles.d/eternalos-roots.conf",
    "etc/tmpfiles.d/eternalos-dmaheap.conf",
    "etc/tmpfiles.d/eternalos-runtime.conf",
    "etc/tmpfiles.d/eternalos-console.conf",
    "etc/modprobe.d/eternalos-gpu.conf",
    "etc/modules-load.d/eternalos-gpu.conf",
    "etc/systemd/system.conf.d/eternalos-watchdog.conf",   # systemd takes over the watchdog the initramfs armed: a hung shipped card resets (docs/ota.md)
    "etc/systemd/system-sleep/eternalos-watchdog",   # closes systemd's watchdog before suspend, reopens it after resume (tests/unit/test_watchdog_sleep_hook.py)
    "etc/systemd/system/eternalos-watchdog-ensure.service",
    "etc/systemd/system/eternalos-watchdog-ensure.timer",
    "etc/systemd/system/timers.target.wants/eternalos-watchdog-ensure.timer",
    "etc/vulkan/icd.d/mali.json",
    "usr/lib/eternalos-gpu/egl/libEGL.so.1",
    "usr/lib/eternalos-gpu/egl/libGLESv2.so.2",
    "usr/lib/eternalos-gpu/egl/libgbm.so.1",
]
# what only the bench path may carry (USB gadget + ssh, rescue, ROCKNIX state copy, selftests, bench flags, core hook, usb0 NetworkManager rule)
BENCH_ONLY = [
    "etc/eternalos/firstboot.json",
    "etc/eternalos/usbnet.sh",
    "etc/systemd/system/eternalos-usbnet.service",
    "etc/eternalos/rescue/rescue.py",
    "etc/systemd/system/eternalos-rescue.service",
    "etc/eternalos/state.sh",
    "etc/systemd/system/eternalos-state.service",
    "etc/eternalos/selftest.sh",
    "etc/eternalos/selftest-wdt.sh",
    "etc/eternalos/azahar-run.sh",
    "etc/eternalos/corehook.sh",
    "etc/sysctl.d/99-eternalos-core.conf",
    "etc/systemd/system/kiosk.service.d/zz-bench-core.conf",
    "etc/eternalos/bench-mute.sh",
    "etc/eternalos/bench-hostkey.sh",
    "etc/eternalos/bench-failsafe.sh",
    "etc/eternalos/bench-report.sh",
    "etc/eternalos/bench-overlay.sh",
    "etc/systemd/system/eternalos-bench-overlay.service",
    "etc/systemd/system/multi-user.target.wants/eternalos-bench-overlay.service",
    "etc/eternalos/usermodehelper.sh",
    "etc/eternalos/usbin/usermode-helper",
    "etc/systemd/system/eternalos-usermodehelper.service",
    "etc/systemd/system/multi-user.target.wants/eternalos-usermodehelper.service",
    "etc/systemd/system/eternalos-bench-mute.service",
    "etc/systemd/system/eternalos-bench-hostkey.service",
    "etc/systemd/system/eternalos-bench-failsafe.service",
    "etc/systemd/system/eternalos-bench-report.service",
    "etc/NetworkManager/conf.d/90-eternalos-usb.conf",
    "etc/eternalos/rescue/report.py",
    "etc/eternalos/rescue/crashwatch.py",   # report.py imports it: without it rescue `logs`/`status` answer "scrubber missing"
] + ["etc/systemd/system/multi-user.target.wants/eternalos-%s.service" % n for n in ("usbnet", "rescue", "state", "bench-mute", "bench-hostkey", "bench-failsafe", "bench-report")]


def tree(root):
    out = set()
    for d, dirs, files in os.walk(root):
        for n in files + [x for x in dirs if os.path.islink(os.path.join(d, x))]:
            out.add(os.path.relpath(os.path.join(d, n), root))
    return out


def read(*p):
    return open(os.path.join(REPO, *p)).read()


def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def put(root, rel, text="x"):
    p = os.path.join(root, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    open(p, "w").write(text)


def build_layer(t, **env):
    """Run card/layer.sh on fake kernel / firmware / libmali / WSI outputs under t; returns (process, layer dir)."""
    K, F, G, W, LIC = (os.path.join(t, n) for n in ("k", "f", "g", "w", "lic"))
    put(K, "kver", "7.3.5\n")
    put(K, "modroot/lib/modules/7.3.5/modules.dep", "")
    put(K, "modroot/lib/modules/7.3.5/extra/mali_kbase.ko", "kbase")
    put(F, "usr/lib/firmware/rtw88/rtw8821c_fw.bin", "fw")
    put(F, "usr/share/licenses/linux-firmware-realtek/LICENCE.rtlwifi-firmware.txt", "lic")
    put(F, "usr/share/licenses/linux-firmware-realtek/WHENCE", "whence")
    put(G, "usr/lib/eternalos-gpu/libmali.so.1", "mali")
    put(G, "usr/lib/eternalos-gpu/libMaliVulkan.so.1", "vk")
    put(G, "usr/share/licenses/libmali/LES-PRE-20769.txt", "eula")
    put(W, "usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so", "wsi")
    put(W, "etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json", "{}")
    put(LIC, "README.txt", "x")
    out = os.path.join(t, "layer")
    e = dict(os.environ, K=K, F=F, G=G, WSI=W, LIC=LIC, KVER="7.3.5", NONFREE="1", OUT=os.path.join(t, "o"), BUILD=os.path.join(t, "b"), CACHE=os.path.join(t, "c"))
    e.pop("VERSION", None); e.pop("RC_BUILD_BASE", None)
    return run(["bash", os.path.join(CARD, "layer.sh"), out], env=dict(e, **env)), out


class CardLayer(unittest.TestCase):
    """devices/rgds/card/layer.sh on fake kernel / firmware / libmali / WSI outputs: the card's complete device layer, before it is squashed into devpack.sqfs."""

    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.t, ignore_errors=True)
        cls.proc, cls.out = build_layer(cls.t)
        cls.files = tree(cls.out) if cls.proc.returncode == 0 else set()

    def test_layer_builds(self):
        self.assertEqual(self.proc.returncode, 0, self.proc.stdout + self.proc.stderr)

    def test_every_release_piece_is_in_the_card(self):
        missing = [p for p in RELEASE_PIECES if p not in self.files]
        self.assertEqual(missing, [], "the card devpack lacks: %s" % missing)

    def test_card_keeps_its_own_pieces(self):
        for p in ("usr/lib/modules/7.3.5/modules.dep", "usr/lib/firmware/rtw88/rtw8821c_fw.bin", "usr/lib/eternalos-gpu/libmali.so.1", "usr/lib/eternalos-gpu/LES-PRE-20769.txt",
                  "etc/eternalos/storage.sh", "etc/eternalos/ota.json", "etc/eternalos/ota-release.json", "etc/eternalos/licences/README.txt"):
            self.assertIn(p, self.files)

    def test_dev_build_without_a_release_version_keeps_the_static_release_file(self):
        """A hand build (VERSION default 0.1.0-beta1, or an rc-less name) is no release: it keeps devices/rgds/ota-release.json and says so."""
        self.assertEqual(json.load(open(os.path.join(self.out, "etc/eternalos/ota-release.json"))), json.load(open(os.path.join(REPO, "devices/rgds/ota-release.json"))))

    def test_vulkan_wsi_layer_is_in_the_card(self):
        for p in ("usr/lib/eternalos-gpu/libVkLayer_window_system_integration.so", "etc/vulkan/implicit_layer.d/VkLayer_window_system_integration.json"):
            self.assertIn(p, self.files)

    def test_no_bench_only_piece_is_in_the_card(self):
        self.assertEqual(sorted(set(BENCH_ONLY) & self.files), [])

    def test_nothing_bench_or_rocknix_by_name(self):
        for f in sorted(self.files):
            self.assertNotRegex(f, r"usbnet|rescue|bench|selftest|corehook|failsafe|hostkey|rocknix", f)

    def test_no_text_file_points_at_the_bench_or_rocknix(self):
        bad = []
        for f in sorted(self.files):
            p = os.path.join(self.out, f)
            if os.path.islink(p) or f.startswith("etc/eternalos/licences/") or not os.path.isfile(p) or f == "etc/eternalos/clear-shader-flag.sh":   # that script names ROCKNIX only to refuse its trees
                continue
            try:
                s = open(p).read()
            except UnicodeDecodeError:
                continue
            if re.search(r"rocknix|/flash/eternalos|bench|usbnet|169\.254", s, re.I):
                bad.append(f)
        self.assertEqual(bad, [])

    def read(self, rel):
        return open(os.path.join(self.out, rel)).read()

    def test_watchdog_dropin_is_in_the_card_and_sized(self):
        """systemd opens the watchdog the initramfs armed: the card must carry the drop-in, with a timeout above the slowest PID-1 stall
        (30 s ping interval at 60 s) and not above the 60 s the initramfs daemon already asks the driver for."""
        t = open(os.path.join(self.out, "etc/systemd/system.conf.d/eternalos-watchdog.conf")).read()
        kv = dict(l.split("=", 1) for l in t.splitlines() if "=" in l)
        self.assertEqual(kv["RuntimeWatchdogSec"], "60")
        self.assertEqual(kv["RebootWatchdogSec"], "60")

    def test_device_profile_is_the_rgds_one(self):
        self.assertEqual(self.read("etc/eternalos/device.json"), read("devices/rgds/device.json"))
        self.assertEqual(self.read("etc/eternalos/device").strip(), "rgds")

    def test_splash_conf_names_the_dsi_panels(self):
        s = self.read("etc/eternalos/splash.conf")
        self.assertTrue(s.splitlines()[0].startswith("DSI-2 "), s)
        self.assertIn("\nDSI-1 ", s)
        self.assertNotIn("Virtual-1", s)

    def test_kiosk_dropin_gives_sway_the_mali_egl_first(self):
        s = self.read("etc/systemd/system/kiosk.service.d/gpu.conf")
        self.assertIn("LD_LIBRARY_PATH=/usr/lib/eternalos-gpu/egl:/usr/lib/eternalos-gpu\n", s)
        self.assertIn("VK_ICD_FILENAMES=/etc/vulkan/icd.d/mali.json", s)
        self.assertIn("StartLimitIntervalSec=0", s)
        self.assertNotIn("LimitCORE", s)

    def test_egl_links_point_into_libmali(self):
        for n in ("libEGL.so.1", "libGLESv2.so.2", "libgbm.so.1"):
            self.assertEqual(os.readlink(os.path.join(self.out, "usr/lib/eternalos-gpu/egl", n)), "../libmali.so.1")

    def test_azahar_gets_the_mali_vulkan_libraries_only(self):
        s = self.read("etc/eternalos/azahar.env")
        self.assertIn("LD_LIBRARY_PATH=/usr/lib/eternalos-gpu\n", s)
        self.assertNotIn("/egl", s)
        self.assertTrue(os.stat(os.path.join(self.out, "etc/eternalos/pre-azahar")).st_mode & stat.S_IXUSR)
        self.assertTrue(os.stat(os.path.join(self.out, "etc/eternalos/clear-shader-flag.sh")).st_mode & stat.S_IXUSR)

    def test_tmpfiles_make_the_connect_roots_dma_heap_and_runtime_dir(self):
        roots = self.read("etc/tmpfiles.d/eternalos-roots.conf")
        self.assertRegex(roots, r"(?m)^d /storage/eternalos/games ")
        self.assertIn("z /dev/dma_heap/system 0660 root video", self.read("etc/tmpfiles.d/eternalos-dmaheap.conf"))
        self.assertIn("d /run/eternalos ", self.read("etc/tmpfiles.d/eternalos-runtime.conf"))

    def test_panfrost_is_blacklisted_and_mali_kbase_loaded(self):
        self.assertIn("blacklist panfrost", self.read("etc/modprobe.d/eternalos-gpu.conf"))
        self.assertEqual(self.read("etc/modules-load.d/eternalos-gpu.conf").strip(), "mali_kbase")

    def test_ota_config_has_the_card_ab_block(self):
        c = json.loads(self.read("etc/eternalos/ota.json"))
        self.assertEqual(c["bootctl"]["type"], "uboot")


class SharedLayer(unittest.TestCase):
    """The bench build installs the SAME layer plus the bench pieces: the two cannot drift."""

    @classmethod
    def setUpClass(cls):
        cls.t = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, cls.t, ignore_errors=True)
        cls.rel, cls.bench = os.path.join(cls.t, "rel"), os.path.join(cls.t, "bench")
        cls.r1 = run(["bash", LAYER, cls.rel])
        cls.r2 = run(["bash", LAYER, cls.bench, "--bench"])

    def test_both_install(self):
        self.assertEqual(self.r1.returncode, 0, self.r1.stderr)
        self.assertEqual(self.r2.returncode, 0, self.r2.stderr)

    def test_release_layer_has_every_piece_and_no_bench_piece(self):
        f = tree(self.rel)
        self.assertEqual([p for p in RELEASE_PIECES if p not in f], [])
        self.assertEqual(sorted(set(BENCH_ONLY) & f), [])

    def test_bench_layer_has_the_release_layer_byte_for_byte_plus_the_bench_pieces(self):
        rel, bench = tree(self.rel), tree(self.bench)
        self.assertEqual([p for p in BENCH_ONLY if p not in bench], [])
        self.assertEqual(sorted(rel - bench), [])
        for p in sorted(rel):
            a, b = os.path.join(self.rel, p), os.path.join(self.bench, p)
            if os.path.islink(a):
                self.assertEqual(os.readlink(a), os.readlink(b), p)
            else:
                self.assertEqual(open(a, "rb").read(), open(b, "rb").read(), p)

    def test_bench_volume_is_a_plain_directory_not_a_mount(self):
        """File mode (ROCKNIX-hosted one-shot) has no exFAT ETERNALOS volume: /storage/eternalos is a directory on the bind-mounted ext4 /storage.
        Without need_mount=false first boot says "Card storage not ready" (2026-12-17, fulltest.17). The release card keeps the strict default."""
        c = json.load(open(os.path.join(self.bench, "etc/eternalos/firstboot.json")))
        self.assertEqual(c["storage"], {"path": "/storage/eternalos", "need_mount": False})
        self.assertNotIn("etc/eternalos/firstboot.json", tree(self.rel))

    def test_bench_only_extras_are_exactly_the_bench_list(self):
        extra = tree(self.bench) - tree(self.rel)
        self.assertEqual(sorted(extra - set(BENCH_ONLY)), [], "a bench file nobody classified: add it to BENCH_ONLY (it must stay out of the card)")


class Wiring(unittest.TestCase):
    def test_assemble_uses_the_shared_card_layer_and_no_bench_piece(self):
        a = read("devices/rgds/card/assemble.sh")
        self.assertIn("layer.sh", a)
        for bad in ("usbnet", "rescue", "bench", "selftest", "corehook", "failsafe", "hostkey", "--bench", "merge-devpack"):
            self.assertNotIn(bad, a)

    def test_card_layer_script_calls_the_shared_installer_without_bench(self):
        s = read("devices/rgds/card/layer.sh")
        self.assertRegex(s, r'devices/rgds/layer/install\.sh" "\$L"\n')
        self.assertNotIn("--bench", s)
        code = "\n".join(l for l in s.splitlines() if not l.lstrip().startswith("#"))
        self.assertNotRegex(code, r"(?i)rocknix|bench")

    def test_bench_build_uses_the_same_installer_and_no_longer_has_its_own_copy(self):
        b = read("devices/rgds/boot/build.sh")
        self.assertRegex(b, r'devices/rgds/layer/install\.sh" "\$L" --bench')
        for own in ("eternalos-dmaheap", "eternalos-runtime.conf", "splash.conf", "azahar.env", "kiosk.service.d/gpu.conf", "blacklist panfrost"):
            self.assertNotIn(own, b)

    def test_merge_devpack_still_takes_the_bench_layer_but_not_the_other_kernels_files(self):
        self.assertIn("KEEP_CARD", read("devices/rgds/boot/merge-devpack.py"))


class WsiLayer(unittest.TestCase):
    """The Vulkan WSI layer is built from upstream ARM source (MIT) at a pinned commit; the ROCKNIX-derived copy of the e2e path never ships."""

    def pin(self):
        rows = [l.split("|") for l in read("devices/rgds/card/pins.txt").splitlines() if l.startswith("vulkan-wsi-layer|")]
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_pinned_upstream_commit_and_licence(self):
        _id, f, sha, url, lic, _use = self.pin()
        self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertRegex(url, r"^https://gitlab\.freedesktop\.org/mesa/vulkan-wsi-layer/-/archive/[0-9a-f]{40}/")
        self.assertEqual(lic.split()[0], "MIT")
        self.assertNotRegex(url.lower(), r"rocknix|ginkage|jeffycn")

    def test_build_script_builds_it_from_the_pin_for_wayland_and_dma_heaps(self):
        s = read("devices/rgds/card/wsi.sh")
        self.assertIn("cached vulkan-wsi-layer", s)
        self.assertIn("-DBUILD_WSI_WAYLAND=ON", s)
        self.assertIn("-DSELECT_EXTERNAL_ALLOCATOR=dma_buf_heaps", s)
        self.assertIn("-DWSIALLOC_MEMORY_HEAP_NAME=system", s)
        self.assertNotRegex(s.replace("never ROCKNIX's", ""), r"(?i)rocknix\(")
        self.assertNotIn("rocknix ", s)

    def test_step_is_in_the_card_build_and_the_builder_has_the_tools(self):
        self.assertRegex(read("devices/rgds/card/build.sh"), r"gpu wsi firmware")
        d = read("devices/rgds/card/Dockerfile")
        for pkg in ("cmake", "wayland-protocols"):
            self.assertIn(pkg, d)

    def test_gpu_step_no_longer_copies_the_prebuilt_layer_from_the_mirror(self):
        self.assertNotIn("libVkLayer", read("devices/rgds/card/gpu.sh"))

    def test_licence_and_source_release_entries(self):
        c = read("licences/components.toml")
        self.assertIn('id = "wsi-layer"', c)
        self.assertIn('pins = ["vulkan-wsi-layer", "vulkan-headers"]', c)
        self.assertIn('component = "wsi-layer"', read("licences/source-pins.toml"))

    def test_card_has_a_preflight_check_for_each_new_piece(self):
        p = read("devices/rgds/card/preflight.sh")
        for needle in ("etc/eternalos/device.json", "etc/eternalos/splash.conf", "eternalos-dmaheap", "eternalos-roots", "eternalos-runtime", "kiosk.service.d/gpu.conf", "azahar.env",
                       "eternalos-gpu.conf", "libVkLayer_window_system_integration.so", "implicit_layer.d"):
            self.assertIn(needle, p)


if __name__ == "__main__":
    unittest.main()


class CardLayerReleaseFile(unittest.TestCase):
    """B1: the card (and, as boot_a's devpack.sqfs, every update piece) carries the version and build it is published as."""

    def stamped(self, **env):
        t = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, t, ignore_errors=True)
        p, out = build_layer(t, **env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return json.load(open(os.path.join(out, "etc/eternalos/ota-release.json")))

    def test_beta1_build_writes_the_tags_version_and_build(self):
        self.assertEqual(self.stamped(VERSION="0.1.0-beta.1"), {"version": "0.1.0-beta.1", "build": 100001})

    def test_stable_and_full_test_builds(self):
        self.assertEqual(self.stamped(VERSION="0.1.0"), {"version": "0.1.0", "build": 100999})
        self.assertEqual(self.stamped(VERSION="0.0.0-fulltest.9"), {"version": "0.0.0-fulltest.9", "build": 9})

    def test_rc_build_uses_the_rc_base_like_rc_build_publish(self):
        self.assertEqual(self.stamped(VERSION="0.1.0-rc4"), {"version": "0.1.0-rc4", "build": 104})
        self.assertEqual(self.stamped(VERSION="0.1.0-rc4", RC_BUILD_BASE="300"), {"version": "0.1.0-rc4", "build": 304})

    def test_the_card_build_hands_both_variables_to_the_builder_container(self):
        b = read("devices/rgds/card/build.sh")
        self.assertIn("-e VERSION=", b); self.assertIn("-e RC_BUILD_BASE=", b)
