"""mali_kbase must be built with devfreq. The out-of-tree build goes through `make M=` (Kbuild, not the
module's own Makefile), so CONFIG_MALI_DEVFREQ is unset unless kernel.sh passes it: without it the GPU
clock stays at the 99 MHz it boots with (clk_scmi_gpu, 8x below the 800 MHz OPP) and HOME runs at ~9 fps."""
import pathlib
import re
import unittest

KERNEL_SH = pathlib.Path(__file__).resolve().parents[2] / "devices/rgds/card/kernel.sh"


class KbaseDevfreq(unittest.TestCase):
    def test_kbase_make_line_enables_devfreq(self):
        lines = [l for l in KERNEL_SH.read_text().splitlines() if "CONFIG_MALI_MIDGARD=m" in l]
        self.assertEqual(len(lines), 1, "exactly one mali_kbase make line expected")
        self.assertRegex(lines[0], r"\bCONFIG_MALI_DEVFREQ=y\b")

    def test_kernel_config_has_devfreq_prereqs(self):
        # kbase's Kbuild errors out without these; the pinned ROCKNIX config has them, the card deltas must not drop them
        text = KERNEL_SH.read_text()
        for sym in ("PM_DEVFREQ", "DEVFREQ_THERMAL", "DEVFREQ_GOV_SIMPLE_ONDEMAND"):
            self.assertNotRegex(text, r"--disable\s+" + sym + r"\b")


if __name__ == "__main__":
    unittest.main()
