"""tools/imgsync-mac.sh runs in the shared colima VM: it flushes only its own mount, never every filesystem of the VM."""
import os, re, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class ImgsyncMac(unittest.TestCase):
    def test_no_global_sync(self):
        # a bare `sync` waits for every filesystem in the VM; one wedged container's mount (mkdisk.sh) then blocks it for good
        text = open(os.path.join(ROOT, "tools", "imgsync-mac.sh")).read()
        bare = [l for l in text.splitlines() if re.search(r"(^|[;&|(\s])sync\s*(;|&&|\|\||$)", l.split("#")[0])]
        self.assertEqual([], bare, "use `sync -f /m`")

    def test_lays_down_what_the_linux_sync_does_for_buttons(self):
        # confirm-vm (the hold-the-chord check) needs buttons.service enabled and the key profiles under /opt/eternalos/devices
        mac = open(os.path.join(ROOT, "tools", "imgsync-mac.sh")).read()
        lin = open(os.path.join(ROOT, "tools", "imgsync.sh")).read()
        for needle in ("buttons.service", "opt/eternalos/devices", "buttons.toml", "opt/eternalos/modes"):
            self.assertIn(needle, lin)
            self.assertIn(needle, mac, f"imgsync-mac.sh never mentions {needle}")


class MacImageHasTheInstallMarker(unittest.TestCase):
    """2026-12-18 sweep: the Mac image had HOME installed but no .firstboot-installed (sysbridge/firstboot.py INSTALL_MARKER), so `home-app` was empty and
    eternalos-azahar opened Azahar with no title: one log line, never a frame (3DS "never came up" in every mode switch)."""
    def test_mkimage_writes_the_marker_into_the_baked_state(self):
        text = open(os.path.join(ROOT, "host", "mac", "mkimage.sh")).read()
        self.assertRegex(text, r"azahar-emu/\.firstboot-installed")

    def test_imgsync_repairs_an_image_built_without_it(self):
        text = open(os.path.join(ROOT, "tools", "imgsync-mac.sh")).read()
        self.assertIn(".firstboot-installed", text)

    def test_the_marker_name_is_the_one_firstboot_reads(self):
        fb = open(os.path.join(ROOT, "sysbridge", "firstboot.py")).read()
        self.assertIn('INSTALL_MARKER = ".firstboot-installed"', fb)


class SharedBuildCarriesRetroarch(unittest.TestCase):
    """classic-vm SKIPped on the Mac ("no /opt/retroarch"): image/build-system.sh takes RETROARCH_DIR as optional and the shared build never set it."""
    def setUp(self):
        self.text = open(os.path.join(ROOT, "tools", "vm-ready.sh")).read()

    def test_the_build_runs_retroarch_and_hands_its_output_to_the_image(self):
        self.assertIn("retroarch/build.sh", self.text)
        self.assertRegex(self.text, r"RETROARCH_OUT=\S*retroarch")
        self.assertIn("RETROARCH_OUT", open(os.path.join(ROOT, "tools", "build-vm.sh")).read())
        self.assertIn("/work/retroarch-$ARCH", open(os.path.join(ROOT, "image", "build-system.sh")).read())   # where sync puts it

    def test_a_retroarch_change_triggers_a_rebuild(self):
        inputs = re.search(r'^INPUTS="([^"]*)"', self.text, re.M).group(1).split()
        self.assertIn("retroarch", inputs)


if __name__ == "__main__":
    unittest.main()
