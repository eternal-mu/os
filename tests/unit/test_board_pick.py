"""Runtime board pick of the one-card build (docs/one-card.md): image/initramfs/init `board_pick`, the block between `# BEGIN board-pick` and `# END board-pick`,
run for real under /bin/sh on files shaped like /proc/device-tree/model and /compatible (NUL-terminated, compatible NUL-separated). Plus the wiring around it:
the one-card branch is entered only when a partition rp5boot exists, so the RG DS card (no rp5boot) keeps its boot lines."""
import os
import subprocess
import tempfile
import unittest

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
INIT = open(os.path.join(REPO, "image/initramfs/init")).read()
BLOCK = INIT.split("# BEGIN board-pick")[1].split("# END board-pick")[0].split("\n", 1)[1]


def pick(model=None, compat=None):
    """(exit code, stdout). model/compat: str or None (file missing). Strings get the NUL terminators the device tree has; compat is a list."""
    with tempfile.TemporaryDirectory() as d:
        m, c = os.path.join(d, "model"), os.path.join(d, "compatible")
        if model is not None:
            open(m, "wb").write(model.encode() + b"\0")
        if compat is not None:
            open(c, "wb").write(b"".join(x.encode() + b"\0" for x in compat))
        r = subprocess.run(["/bin/sh", "-c", BLOCK + '\nboard_pick "$1" "$2"', "sh", m, c], capture_output=True, text=True)
        return r.returncode, r.stdout.strip()


class BoardPick(unittest.TestCase):
    def test_rg_ds(self):
        self.assertEqual(pick("Anbernic RG DS", ["anbernic,rg-ds", "rockchip,rk3568"]), (0, "rgds"))

    def test_rp5(self):
        self.assertEqual(pick("Retroid Pocket 5", ["retroidpocket,rp5", "qcom,sm8250"]), (0, "rp5"))

    def test_rp5_visionox_panel_variant(self):
        self.assertEqual(pick("Retroid Pocket 5 Visionox", ["retroidpocket,rp5", "qcom,sm8250"]), (0, "rp5"))

    def test_compatible_alone_or_model_alone(self):
        self.assertEqual(pick(None, ["anbernic,rg-ds", "rockchip,rk3568"]), (0, "rgds"))
        self.assertEqual(pick("Retroid Pocket 5", None), (0, "rp5"))
        self.assertEqual(pick("Anbernic RG DS", None), (0, "rgds"))

    def test_unknown_boards_refuse(self):
        for model, compat in [("Retroid Pocket Mini", ["retroidpocket,rpmini", "qcom,sm8250"]),
                              ("Retroid Pocket Flip2", ["retroidpocket,rpflip2", "qcom,sm8250"]),   # includes the RP5 tree, but is not an RP5
                              ("Anbernic RG353P", ["anbernic,rg353p", "rockchip,rk3566"]),
                              ("linux,dummy-virt", ["linux,dummy-virt"]),
                              ("Retroid Pocket 5 Plus", None), ("", [""])]:
            self.assertEqual(pick(model, compat), (1, ""), (model, compat))

    def test_missing_files_refuse(self):
        self.assertEqual(pick(None, None), (1, ""))

    def test_empty_files_refuse(self):
        with tempfile.TemporaryDirectory() as d:
            for n in ("model", "compatible"):
                open(os.path.join(d, n), "w").close()
            r = subprocess.run(["/bin/sh", "-c", BLOCK + '\nboard_pick "$1" "$2"', "sh", d + "/model", d + "/compatible"], capture_output=True, text=True)
            self.assertEqual((r.returncode, r.stdout), (1, ""))

    def test_disagreeing_or_doubled_entries_refuse_not_guess(self):
        self.assertEqual(pick("Retroid Pocket 5", ["anbernic,rg-ds", "rockchip,rk3568"]), (1, ""))
        self.assertEqual(pick("Anbernic RG DS", ["retroidpocket,rp5", "qcom,sm8250"]), (1, ""))
        self.assertEqual(pick(None, ["anbernic,rg-ds", "retroidpocket,rp5"]), (1, ""))

    def test_substring_is_not_a_match(self):
        self.assertEqual(pick(None, ["vendor,anbernic,rg-ds-x"]), (1, ""))
        self.assertEqual(pick("Retroid Pocket 5", ["retroidpocket,rp5x"]), (1, ""))


class Wiring(unittest.TestCase):
    def test_one_card_branch_only_with_rp5boot_partition(self):
        i = INIT.index("# END board-pick")
        tail = INIT[i:]
        self.assertIn("if findpart rp5boot >/dev/null; then", tail)
        # outside that branch the lines are the RG DS card's: boot_<slot>, devpack.sqfs
        self.assertIn("BOOTNAME=boot_$SLOT; DEVPACK=devpack.sqfs", tail)
        self.assertLess(tail.index("BOOTNAME=boot_$SLOT; DEVPACK=devpack.sqfs"), tail.index("if findpart rp5boot"))

    def test_unknown_board_dies_with_a_console_message(self):
        line = next(l for l in INIT.splitlines() if "board_pick /proc/device-tree/model" in l)
        self.assertIn("die ", line)
        self.assertIn("Anbernic RG DS and the Retroid Pocket 5", line)

    def test_rp5_takes_its_boot_piece_and_slot_flag_from_its_own_places(self):
        self.assertIn("BOOTNAME=rp5boot; DEVPACK=devpack-rp5.sqfs", INIT)
        self.assertIn("esp_slot()", INIT)


if __name__ == "__main__":
    unittest.main()
