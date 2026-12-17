"""One card for the RG DS and the RP5 (docs/one-card.md), static: the combined partition table (devices/rgds/card/onecard.py), the switch in assemble.sh, both boot entries,
and the guarantee that the default RG DS card is the shipped one (same start sectors, same raw loader offsets, onecard.py never reached without ONE_CARD=1)."""
import os
import re
import subprocess
import sys
import unittest

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
CARD = os.path.join(REPO, "devices/rgds/card")
sys.path.insert(0, CARD)
import onecard  # noqa: E402

ASM = open(os.path.join(CARD, "assemble.sh")).read()
MIB = 2048
ESP, BOOT, SYS, DATA, GAMES = 64, 256, 1568, 4096, 1024   # sample sizes (SYS depends on the system image; any 16 MiB multiple works)
ABL_FILES = {"KERNEL", "kernel.img", "boot.img", "boot/Image", "EFI/BOOT/BOOTAA64.EFI", "EFI/BOOT/BOOTARM.EFI"}   # what the RP5 boot loader looks for on EVERY FAT partition (ROCKNIX ABL wiki)


def assemble_geometry(one_card):
    """Run assemble.sh's own sector arithmetic (the lines from S0= to the ONE_CARD line) in bash: {P1..P7, P8, TOTAL}."""
    lines = ASM.splitlines()
    a = next(i for i, l in enumerate(lines) if l.startswith("S0=32768;"))
    b = next(i for i, l in enumerate(lines) if l.startswith('if [ "$ONE_CARD" = 1 ]; then P8='))
    script = f"ONE_CARD={one_card}; ESP_M={ESP}; BOOT_M={BOOT}; SYS_M={SYS}; DATA_M={DATA}; GAMES_M={GAMES}; RP5_M={onecard.RP5_M}\n" + "\n".join(lines[a:b + 1]) + \
             "\necho $P1 $P2 $P3 $P4 $P5 $P6 $P7 ${P8:-0} $TOTAL"
    out = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout.split()
    return dict(zip(["P1", "P2", "P3", "P4", "P5", "P6", "P7", "P8", "TOTAL"], map(int, out)))


class DefaultCardUnchanged(unittest.TestCase):
    def test_default_geometry_is_the_shipped_one(self):
        g = assemble_geometry(0)
        self.assertEqual(g["P1"], 32768)
        self.assertEqual([g[k] for k in ("P2", "P3", "P4", "P5", "P6", "P7")],
                         [32768 + 64 * MIB, 32768 + 320 * MIB, 32768 + 576 * MIB, 32768 + (576 + SYS) * MIB, 32768 + (576 + 2 * SYS) * MIB, 32768 + (576 + 2 * SYS + DATA) * MIB])
        self.assertEqual(g["P8"], 0)
        self.assertEqual(g["TOTAL"], g["P7"] + GAMES * MIB + 2048)

    def test_onecard_model_agrees_with_the_script_for_the_default_card(self):
        g = assemble_geometry(0)
        p = onecard.layout(ESP, BOOT, SYS, DATA, GAMES)
        self.assertEqual([x[2] for x in p], [g[k] for k in ("P1", "P2", "P3", "P4", "P5", "P6", "P7")])
        self.assertEqual(onecard.total_sectors(p), g["TOTAL"])

    def test_default_sfdisk_heredoc_still_has_the_seven_shipped_lines(self):
        body = ASM.split('[ "$ONE_CARD" = 1 ] || sfdisk -q "$IMG" <<S\n')[1].split("\nS\n")[0]
        self.assertEqual(body.splitlines()[:2], ["label: gpt", "first-lba: 34"])
        self.assertEqual(re.findall(r'name="(\w+)"', body), ["esp", "boot_a", "boot_b", "system_a", "system_b", "data", "games"])
        self.assertIn('start=$P7, size=$GS, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7, name="games"', body)

    def test_raw_loader_offsets_unchanged(self):
        self.assertIn('[ "$NONFREE" = 1 ] && put "$U/uboot-rgds.bin" 64', ASM)     # idbloader at LBA 64; u-boot.itb at 16384 is inside the same blob
        self.assertIn("idbloader at LBA 64, u-boot.itb at LBA 16384", ASM)
        self.assertEqual(onecard.S0, 32768)

    def test_onecard_is_reached_only_with_the_switch(self):
        self.assertIn("ONE_CARD=${ONE_CARD:-0}", ASM)
        for l in ASM.splitlines():
            if "onecard.py" in l or "rp5boot" in l and "put" in l or "RP5_OUT" in l and not l.startswith("#"):
                self.assertTrue('ONE_CARD' in l or l.startswith("  "), l)           # on the switch line itself, or inside the `if [ "$ONE_CARD" = 1 ]` block
        out_names = re.findall(r'^IMG=\$OUT/(\S+?)-\$TAG', ASM, re.M)
        self.assertEqual(out_names, ["$CARDNAME"])
        self.assertIn("CARDNAME=rgds-card;", ASM)                                     # the default output name


class CombinedTable(unittest.TestCase):
    def setUp(self):
        self.p = onecard.layout(ESP, BOOT, SYS, DATA, GAMES, onecard.RP5_M)
        self.by = {x[1]: x for x in self.p}

    def test_names_and_numbers(self):
        self.assertEqual({n: x[0] for n, x in self.by.items()},
                         {"esp": 1, "boot_a": 2, "boot_b": 3, "system_a": 4, "system_b": 5, "data": 6, "games": 7, "rp5boot": 8})

    def test_rg_ds_partitions_are_the_default_cards(self):
        d = {x[1]: x for x in onecard.layout(ESP, BOOT, SYS, DATA, GAMES)}
        for n in ("esp", "boot_a", "boot_b", "system_a", "system_b", "data", "games"):
            self.assertEqual(self.by[n][:3], d[n][:3], n) if n != "games" else self.assertEqual(self.by[n][0], d[n][0])
        self.assertEqual(self.by["games"][3], d["games"][3])

    def test_games_stays_last_on_the_disk_and_number_7(self):
        last = max(self.p, key=lambda x: x[2])
        self.assertEqual((last[1], last[0]), ("games", 7))
        self.assertGreater(self.by["games"][2], self.by["rp5boot"][2])

    def test_nothing_in_the_loader_area_and_no_overlap(self):
        self.assertGreaterEqual(min(x[2] for x in self.p), 32768)
        spans = sorted((x[2], x[2] + x[3]) for x in self.p)
        for (a0, a1), (b0, b1) in zip(spans, spans[1:]):
            self.assertLessEqual(a1, b0)

    def test_sfdisk_script(self):
        s = onecard.sfdisk_script(self.p)
        self.assertTrue(s.startswith("label: gpt\nfirst-lba: 34\n"))
        self.assertIn(f'img8 : start={self.by["rp5boot"][2]}, size={onecard.RP5_M * MIB}, type={onecard.LINUX}, name="rp5boot"', s)
        self.assertIn(f'img7 : start={self.by["games"][2]}, size={GAMES * MIB}, type={onecard.BASIC}, name="games"', s)
        self.assertIn('name="esp", attrs="LegacyBIOSBootable"', s)
        self.assertEqual(len(re.findall(r"^img\d :", s, re.M)), 8)

    def test_assemble_geometry_matches_the_model(self):
        g = assemble_geometry(1)
        self.assertEqual(sorted(x[2] for x in self.p), [g[k] for k in ("P1", "P2", "P3", "P4", "P5", "P6", "P8", "P7")])
        self.assertEqual(onecard.total_sectors(self.p), g["TOTAL"])

    def test_cli_prints_the_same_table(self):
        out = subprocess.run([sys.executable, "-I", os.path.join(CARD, "onecard.py"), "sfdisk", str(ESP), str(BOOT), str(SYS), str(DATA), str(GAMES)], capture_output=True, text=True, check=True).stdout
        self.assertEqual(out, onecard.sfdisk_script(self.p))


class BothBootEntries(unittest.TestCase):
    def test_rg_ds_entry_still_boots_from_boot_slot(self):
        boot = open(os.path.join(REPO, "devices/rgds/boot/boot.cmd")).read()
        self.assertIn("dtb/rk3568-anbernic-rg-ds.dtb", boot)
        self.assertIn("booti ${kernel_addr_r}", boot)
        self.assertTrue(os.path.exists(os.path.join(REPO, "devices/rgds/boot/extlinux.conf")))

    def test_rp5_entry(self):
        e = onecard.bls("7.3.5-rp5")
        self.assertIn("linux      /KERNEL\n", e)
        self.assertIn("initrd     /initrd.img\n", e)
        self.assertIn("version    7.3.5-rp5\n", e)
        self.assertNotIn("eternalos.slot", e)    # the loader cannot pass a slot; the RP5 initramfs reads esp/eternalos/env.txt (image/initramfs/init esp_slot)

    def test_assemble_puts_both_pieces_on_the_card(self):
        for needle in ('make_fat "$A/boot.img" "$BOOT_M" ETERNALBOOT', 'make_fat "$A/rp5boot.img" "$RP5_M" RP5BOOT', 'put "$A/rp5boot.img" $P8',
                       'devpack-rp5.sqfs', 'loader/entries/eternalos.conf', 'cp "$K/dtb/rk3568-anbernic-rg-ds.dtb"'):
            self.assertIn(needle.replace('"$BOOT_M"', "$BOOT_M").replace('"$RP5_M"', "$RP5_M"), ASM.replace('"$BOOT_M"', "$BOOT_M").replace('"$RP5_M"', "$RP5_M"))

    def test_rg_ds_pieces_hold_nothing_the_rp5_boot_loader_would_take(self):
        """The RP5 loader scans every FAT partition (esp, boot_a, boot_b too) for /KERNEL, /kernel.img, /boot.img, /boot/Image, EFI/BOOT/BOOTAA64.EFI: only rp5boot may hold one."""
        for tgt in re.findall(r'"\$[PE]/([^"]+)"', ASM):
            self.assertNotIn(tgt.rstrip("/"), ABL_FILES, tgt)
        rg = open(os.path.join(REPO, "devices/rgds/boot/boot.cmd")).read()
        for n in ABL_FILES:
            self.assertNotIn(" " + n, rg.replace("${kernel_addr_r} Image", ""))

    def test_rp5_devpack_names_do_not_clash_with_the_rg_ds_one(self):
        self.assertIn("devpack.sqfs", ASM)
        self.assertIn('DEVPACK=devpack-rp5.sqfs', open(os.path.join(REPO, "image/initramfs/init")).read())


if __name__ == "__main__":
    unittest.main()
