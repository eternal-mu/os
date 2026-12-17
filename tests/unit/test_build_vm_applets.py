"""build-vm.sh must hand the builder every applet the image's applet folder is meant to hold.

melonDS forwards a guest's sysbridge requests only for the carts in that folder (SR-05, melonds/eternalos/mailbox_gate.h), so a Games cart that
never reaches it shows "Cannot reach the system" in the VM (shots-2 debugging, 2026-12-17)."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class BuildVmApplets(unittest.TestCase):
    def test_applets_out_sync_includes_both_games_carts(self):
        line = next(l for l in (ROOT / "tools/build-vm.sh").read_text().splitlines() if 'APPLETS_OUT/' in l and 'eternalos-settings' in l)
        for name in re.findall(r"eternalos-(?:settings|games)-(?:ds|dsi)\.nds", (ROOT / "image/build-system.sh").read_text()):
            self.assertIn(name, line)
        for name in ("eternalos-games-ds.nds", "eternalos-games-dsi.nds"):
            self.assertIn(name, line)


if __name__ == "__main__":
    unittest.main()
