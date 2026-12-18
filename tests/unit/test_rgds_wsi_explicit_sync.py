"""RG DS: Azahar died at start with `Failed to initialize Wayland surface: ErrorOutOfHostMemory` (2026-12-18).

Cause: the pinned upstream Vulkan WSI layer (devices/rgds/card/pins.txt `vulkan-wsi-layer`) refuses to create a surface unless the compositor offers
zwp_linux_explicit_synchronization_v1, and sway 1.10 / wlroots 0.18 does not (it only has linux-drm-syncobj, off on libmali). The layer returns
VK_ERROR_OUT_OF_HOST_MEMORY from vkCreateWaylandSurfaceKHR. devices/rgds/card/patches/wsi/ makes explicit sync optional: without it the swapchain waits
on the render fence itself (poll) before committing. These tests pin the patch, its wiring in wsi.sh, and that it applies to the pinned source."""
import glob
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
CARD = os.path.join(REPO, "devices/rgds/card")
PATCHES = sorted(glob.glob(os.path.join(CARD, "patches/wsi/*.patch")))


def read(p):
    return open(os.path.join(REPO, p)).read()


def patch_text():
    return "".join(open(p).read() for p in PATCHES)


class PatchContent(unittest.TestCase):
    def test_a_wsi_patch_exists(self):
        self.assertTrue(PATCHES, "no devices/rgds/card/patches/wsi/*.patch")

    def test_surface_creation_no_longer_requires_explicit_sync(self):
        t = patch_text()
        # the fatal "Failed to obtain zwp_linux_explicit_synchronization_v1 interface" return is removed in surface.cpp
        self.assertRegex(t, r"(?m)^-.*Failed to obtain zwp_linux_explicit_synchronization_v1 interface")
        # and the presentation-support check (GetPhysicalDeviceWaylandPresentationSupportKHR) only needs dmabuf
        self.assertRegex(t, r"(?m)^-\s+return \(supported\.dmabuf && supported\.explicit_sync\);")
        self.assertRegex(t, r"(?m)^\+\s+return supported\.dmabuf;")

    def test_without_explicit_sync_the_swapchain_waits_on_the_fence_itself(self):
        t = patch_text()
        self.assertRegex(t, r"(?m)^\+.*poll\(&pfd, 1,")
        self.assertRegex(t, r"(?m)^\+.*if \(surface_sync != nullptr\)")
        self.assertIn("set_acquire_fence(surface_sync", t)  # still used when the compositor does offer it

    def test_wsi_build_applies_the_patches_before_configuring(self):
        s = read("devices/rgds/card/wsi.sh")
        self.assertIn("patches/wsi", s)
        self.assertRegex(s, r"patch -p1")
        self.assertLess(s.index("patches/wsi"), s.index("cmake -S"))


class AppliesToPinnedSource(unittest.TestCase):
    """Dry-run the patches on the pinned tarball when it is in a cache (CACHE of the card build, or $WSI_TARBALL); skipped otherwise."""

    def tarball(self):
        row = [l for l in read("devices/rgds/card/pins.txt").splitlines() if l.startswith("vulkan-wsi-layer|")][0].split("|")
        cands = [os.environ.get("WSI_TARBALL", ""), os.path.join(REPO, "out/rgds-card/cache", row[1])]
        return next((c for c in cands if c and os.path.isfile(c)), None)

    def test_patches_apply_to_the_pinned_source(self):
        tb = self.tarball()
        if tb is None:
            self.skipTest("pinned vulkan-wsi-layer tarball not in out/rgds-card/cache and WSI_TARBALL unset")
        with tempfile.TemporaryDirectory() as t:
            with tarfile.open(tb) as tf:
                tf.extractall(t, filter="data")
            src = glob.glob(os.path.join(t, "vulkan-wsi-layer-*"))[0]
            for p in PATCHES:
                r = subprocess.run(["patch", "-p1", "--no-backup-if-mismatch", "-i", p], cwd=src, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            sp = open(os.path.join(src, "wsi/wayland/surface_properties.cpp")).read()
            self.assertIn("return supported.dmabuf;", sp)
            self.assertNotIn("supported.explicit_sync)", sp.split("check_wl_protocols")[1].split("GetPhysicalDeviceWaylandPresentationSupportKHR")[0])


if __name__ == "__main__":
    unittest.main()
