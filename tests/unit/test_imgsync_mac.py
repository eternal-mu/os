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


if __name__ == "__main__":
    unittest.main()
