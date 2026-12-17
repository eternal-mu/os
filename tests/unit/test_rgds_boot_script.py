"""The RG DS card's boot.scr slot logic (devices/rgds/boot/boot.cmd, docs/ota.md "U-Boot"), run for real by the host interpreter in
ubootsim.py. The script is what U-Boot reads from the esp: eternalos/env.txt in, boot_<slot> loaded and booted, eternalos/env.txt written back."""
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
from ubootsim import Card, Sim, boot_piece  # noqa: E402

REPO = os.path.join(os.path.dirname(__file__), "..", "..")
SCRIPT = open(os.path.join(REPO, "devices/rgds/boot/boot.cmd")).read()


def new_card(env=None, a=True, b=True):
    c = Card(boot_a=boot_piece("a") if a else None, boot_b=boot_piece("b") if b else None)
    if env is not None:
        c.set_env(**env)
    return c


def power_on(card):
    """One boot: runs the script on this card. Returns (event, sim); event None = the script ended without booting."""
    s = Sim(card)
    return s.run_script(SCRIPT), s


def slot_of(ev):
    return re.search(r"eternalos\.slot=(\w+)", ev["bootargs"]).group(1)


class FreshAndCorrupt(unittest.TestCase):
    def test_fresh_card_boots_a(self):
        c = new_card(dict(boot_slot="a", boot_try=3, boot_ok=1), b=False)  # as the card build writes it; slot b is empty
        ev, _ = power_on(c)
        self.assertEqual((slot_of(ev), ev["kernel_from"]), ("a", "2"))
        self.assertEqual(c.env()["boot_ok"], "1")

    def test_missing_env_boots_a_and_writes_a_clean_one(self):
        c = new_card()
        ev, _ = power_on(c)
        self.assertEqual(slot_of(ev), "a")
        self.assertEqual({k: c.env()[k] for k in ("boot_slot", "boot_try", "boot_ok")}, {"boot_slot": "a", "boot_try": "3", "boot_ok": "1"})

    def test_corrupt_env_boots_a(self):
        for name, raw in [("binary", bytes(range(256))), ("empty", b""), ("junk", b"hello world\nnot an env\n"),
                          ("bad slot", b"boot_slot=zz\nboot_try=3\nboot_ok=0\n"), ("bad tries", b"boot_slot=b\nboot_try=99\nboot_ok=0\n"),
                          ("tries not a number", b"boot_slot=b\nboot_try=x\nboot_ok=0\n"), ("slot empty", b"boot_slot=\nboot_try=3\nboot_ok=0\n"),
                          ("missing confirmation", b"boot_slot=b\nboot_try=3\n")]:
            with self.subTest(name):
                c = new_card(); c.esp["eternalos/env.txt"] = raw
                ev, _ = power_on(c)
                self.assertEqual(slot_of(ev), "a")
                e = c.env()
                self.assertEqual((e["boot_slot"], e["boot_try"], e["boot_ok"]), ("a", "3", "1"))  # rewritten clean

    def test_sim_rejects_a_command_u_boot_does_not_have(self):
        with self.assertRaises(NotImplementedError):
            Sim(new_card()).run_script("frobnicate now")


class UpdateAndRollback(unittest.TestCase):
    def update_to_b(self, c):
        c.set_env(boot_slot="b", boot_try=3, boot_ok=0, ok_a=1)  # what UBootEnv.set_active("b") writes

    def test_update_boots_b_three_times_then_falls_back_to_a(self):
        c = new_card(); self.update_to_b(c)
        seen = []
        for _ in range(6):
            ev, _ = power_on(c); seen.append(slot_of(ev))
        self.assertEqual(seen, ["b", "b", "b", "a", "a", "a"])
        e = c.env()
        self.assertEqual((e["boot_slot"], e["boot_ok"], e["bad_b"]), ("a", "1", "1"))  # b is marked bad, a is the confirmed slot

    def test_tries_count_down_one_per_boot(self):
        c = new_card(); self.update_to_b(c)
        tries = []
        for _ in range(3):
            power_on(c); tries.append(c.env()["boot_try"])
        self.assertEqual(tries, ["2", "1", "0"])

    def test_boot_ok_confirms_b_and_the_counting_stops(self):
        c = new_card(); self.update_to_b(c)
        power_on(c); power_on(c)
        e = c.env(); e["boot_ok"], e["boot_try"], e["ok_b"] = "1", "3", "1"; c.set_env(**e)  # UBootEnv.mark_successful("b")
        for _ in range(5):
            ev, _ = power_on(c)
            self.assertEqual(slot_of(ev), "b")
        self.assertEqual((c.env()["boot_try"], c.env()["boot_ok"]), ("3", "1"))

    def test_a_fresh_update_after_a_failed_one_clears_the_bad_flag(self):
        c = new_card(); self.update_to_b(c)
        for _ in range(4):
            power_on(c)
        self.assertEqual(c.env()["bad_b"], "1")
        c.set_env(boot_slot="b", boot_try=3, boot_ok=0, ok_a=1, bad_b=0)  # set_active("b") again
        ev, _ = power_on(c)
        self.assertEqual(slot_of(ev), "b")

    def test_an_empty_slot_b_never_boots_and_a_wins_at_once(self):
        c = new_card(b=False); self.update_to_b(c)
        ev, _ = power_on(c)
        self.assertEqual(slot_of(ev), "a")
        self.assertEqual((c.env()["boot_slot"], c.env()["bad_b"]), ("a", "1"))

    def test_a_half_written_slot_b_missing_initrd_falls_back(self):
        c = new_card(); self.update_to_b(c); del c.parts[("1", "3")]["initrd.img"]
        ev, _ = power_on(c)
        self.assertEqual((slot_of(ev), ev["kernel_from"]), ("a", "2"))

    def test_both_slots_unloadable_ends_without_booting_and_without_a_reset_loop(self):
        c = new_card(a=False, b=False); self.update_to_b(c)
        ev, s = power_on(c)
        self.assertIsNone(ev)  # the script returns: U-Boot goes on with its other boot targets
        self.assertTrue(any("no bootable slot" in l for l in s.echo))

    def test_both_slots_marked_bad_still_boots_the_current_one(self):
        c = new_card(); c.set_env(boot_slot="a", boot_try=0, boot_ok=0, bad_b=1)
        ev, _ = power_on(c)
        self.assertEqual(slot_of(ev), "a")  # nothing better to try; never swap into a slot known bad

    def test_a_failed_update_of_a_with_b_good_swaps_to_b(self):
        c = new_card(); c.set_env(boot_slot="a", boot_try=0, boot_ok=0, ok_b=1)
        ev, _ = power_on(c)
        self.assertEqual(slot_of(ev), "b")
        self.assertEqual(c.env()["bad_a"], "1")


class Writes(unittest.TestCase):
    def test_confirmed_boot_does_not_rewrite_the_esp(self):
        c = new_card(dict(boot_slot="b", boot_try=3, boot_ok=1, ok_b=1))
        ev, sim = power_on(c)
        self.assertEqual(slot_of(ev), "b")
        self.assertNotIn("fatwrite", [entry[0] for entry in sim.log])

    def test_env_is_written_before_the_kernel_boots(self):
        c = new_card(dict(boot_slot="b", boot_try=3, boot_ok=0))
        _, s = power_on(c)
        names = [l[0] for l in s.log]
        self.assertLess(names.index("fatwrite"), names.index("booti"))  # a hang in the kernel must still have cost a try

    def test_only_env_txt_is_ever_written_and_nothing_else_on_the_card_changes(self):
        c = new_card(dict(boot_slot="b", boot_try=3, boot_ok=0))
        before = {k: dict(v) for k, v in c.parts.items()}
        _, s = power_on(c)
        for k, v in c.parts.items():
            changed = {p for p in set(v) | set(before[k]) if v.get(p) != before[k].get(p)}
            self.assertLessEqual(changed, {"eternalos/env.txt"} if k == ("1", "1") else set(), (k, changed))
        self.assertEqual({tuple(l[1:3]) for l in s.log if l[0] == "fatwrite"}, {("mmc", "1:1")})

    def test_unwritable_card_still_boots(self):
        c = new_card(dict(boot_slot="b", boot_try=1, boot_ok=0)); c.fatwrite_fails = True
        ev, _ = power_on(c)
        self.assertEqual(slot_of(ev), "b")

    def test_a_power_cut_between_boots_leaves_a_readable_env(self):
        c = new_card(dict(boot_slot="b", boot_try=3, boot_ok=0))
        power_on(c)
        saved = c.esp["eternalos/env.txt"]
        c.esp["eternalos/env.txt"] = saved[: len(saved) // 2]  # a torn write
        ev, _ = power_on(c)
        self.assertIn(slot_of(ev), ("a", "b"))
        self.assertIn(c.env()["boot_slot"], ("a", "b"))

    def test_other_variables_in_env_txt_survive(self):
        c = new_card(dict(boot_slot="a", boot_try=3, boot_ok=1, ok_a=1, ok_b=1, bad_b=0))
        power_on(c)
        e = c.env()
        self.assertEqual((e["ok_a"], e["ok_b"], e["bad_b"]), ("1", "1", "0"))


class Cmdline(unittest.TestCase):
    def test_kernel_args_match_the_extlinux_conf_but_for_the_slot(self):
        """boot.cmd boots straight from boot_<slot> (no sysboot: U-Boot's extlinux expansion of ${boot_slot} in APPEND is unproven);
        extlinux.conf stays in the boot piece for card readers and the ROCKNIX-side build, so the two must not drift."""
        ext = open(os.path.join(REPO, "devices/rgds/boot/extlinux.conf")).read()
        want = re.search(r"^\s*APPEND (.*)", ext, re.M).group(1).replace("${boot_slot}", "@")
        c = new_card(dict(boot_slot="b", boot_try=3, boot_ok=1))
        ev, _ = power_on(c)
        got = ev["bootargs"].replace("eternalos.slot=b", "eternalos.slot=@")
        self.assertEqual(got, want)

    def test_a_hang_or_panic_resets_the_card(self):
        """The shipped card must recover by itself (docs/ota.md: a hang costs a try): the initramfs arms the watchdog on eternalos.wdt=1, the kernel
        must not feed one it did not open, a panic reboots after 5 s. Same words as the bench one-shot (boot-rocknix.cmd)."""
        c = new_card(dict(boot_slot="a", boot_try=3, boot_ok=1))
        ev, _ = power_on(c)
        args = ev["bootargs"].split()
        for want in ("eternalos.wdt=1", "watchdog.handle_boot_enabled=0", "panic=5"):
            self.assertIn(want, args)
        bench = re.search(r"setenv bootargs (.*)", open(os.path.join(REPO, "devices/rgds/boot/boot-rocknix.cmd")).read()).group(1).split()
        for w in ("eternalos.wdt=1", "watchdog.handle_boot_enabled=0", "panic=5"):
            self.assertIn(w, bench)

    def test_kernel_initrd_dtb_come_from_the_chosen_slots_partition(self):
        for slot, part in (("a", "2"), ("b", "3")):
            c = new_card(dict(boot_slot=slot, boot_try=3, boot_ok=1))
            ev, s = power_on(c)
            self.assertEqual(ev["kernel_from"], part)
            self.assertIn(f"mmc 1:{part}", " ".join(" ".join(l) for l in s.log if l[0] == "load"))

    def test_booti_gets_the_initrd_size(self):
        ev, _ = power_on(new_card(dict(boot_slot="a", boot_try=3, boot_ok=1)))
        self.assertEqual(int(ev["initrd_size"], 16), len(boot_piece("a")["initrd.img"]))


class BuiltScriptCheck(unittest.TestCase):
    """devices/rgds/card/check-bootscr.py runs the BUILT boot.scr in card preflight."""
    CHECK = os.path.join(REPO, "devices/rgds/card/check-bootscr.py")

    @staticmethod
    def uimage(text):
        import struct
        body = text.encode("latin-1")
        hdr = struct.pack(">IIIIIIIBBBB32s", 0x27051956, 0, 0, len(body) + 8, 0, 0, 0, 17, 2, 6, 0, b"eternalos-boot")  # type 6 = script
        return hdr + struct.pack(">II", len(body), 0) + body

    def run_check(self, raw):
        import subprocess, tempfile
        with tempfile.NamedTemporaryFile(suffix=".scr") as f:
            f.write(raw); f.flush()
            return subprocess.run([sys.executable, self.CHECK, f.name], capture_output=True, text=True)

    def test_the_real_script_passes_as_plain_text_and_as_a_mkimage_image(self):
        for raw in (SCRIPT.encode(), self.uimage(SCRIPT)):
            r = self.run_check(raw)
            self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)

    def test_a_script_that_never_falls_back_fails_the_check(self):
        broken = SCRIPT.replace("setexpr boot_try ${boot_try} - 1", "setexpr boot_try ${boot_try} - 0")
        self.assertNotEqual(broken, SCRIPT)
        r = self.run_check(self.uimage(broken))
        self.assertEqual(r.returncode, 1)
        self.assertIn("update, never confirmed", r.stdout)

    def test_a_script_without_the_watchdog_arguments_fails_the_check(self):
        for tok in ("eternalos.wdt=1 ", "watchdog.handle_boot_enabled=0 ", "panic=5 "):
            broken = SCRIPT.replace(tok, "")
            self.assertNotEqual(broken, SCRIPT, tok)
            r = self.run_check(self.uimage(broken))
            self.assertEqual(r.returncode, 1, tok)
            self.assertIn(tok.split("=")[0], r.stdout)

    def test_a_non_script_image_is_refused(self):
        raw = bytearray(self.uimage(SCRIPT)); raw[30] = 2  # ih_type kernel
        self.assertNotEqual(self.run_check(bytes(raw)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
