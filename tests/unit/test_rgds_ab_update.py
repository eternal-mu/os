"""The RG DS update lifecycle end to end on the host: the real OTA engine, the real UBootEnv backend writing a real eternalos/env.txt, and the real
card boot.scr (devices/rgds/boot/boot.cmd) run by the host U-Boot interpreter on every simulated boot. Slots are plain files (as in test_ota.py).
Not covered, device only: U-Boot's own `env`/`fatwrite`/`booti`, FAT, the initramfs, systemd (devices/rgds.md "A/B update: what the device must confirm")."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))
import test_ota  # noqa: E402  (module import: its test classes must not be collected twice)
from otahelp import blob  # noqa: E402
from ota.bootctl import UBootEnv  # noqa: E402
from ubootsim import Card, Sim, boot_piece  # noqa: E402

SCRIPT = open(os.path.join(os.path.dirname(__file__), "..", "..", "devices/rgds/boot/boot.cmd")).read()


class CardDevice(UBootEnv):
    """UBootEnv over the FakeBootControl's slot files, plus reboot(): power on, run boot.scr on the file the backend wrote."""

    def __init__(self, fake):
        self.fake = fake
        self.dir = os.path.join(fake.root, "esp", "eternalos")
        os.makedirs(self.dir)
        env = os.path.join(self.dir, "env.txt")
        open(env, "w").write("boot_slot=a\nboot_try=3\nboot_ok=1\n")  # exactly what the card build ships (assemble.sh)
        slot_file = os.path.join(fake.root, "slot")
        open(slot_file, "w").write("a\n")
        super().__init__({f"{k}_{s}": fake.target(k, s) for k in ("system", "boot") for s in "ab"}, env_path=env, slot_file=slot_file,
                         lock_path=os.path.join(fake.root, "env.lock"))
        self.slot_file_path = slot_file

    def piece(self, slot):
        head = open(self.fake.target("boot", slot), "rb").read(16)
        return boot_piece(slot) if any(head) else {}  # a slot that was never written has no kernel on it

    def reboot(self):
        card = Card(boot_a=self.piece("a"), boot_b=self.piece("b"))
        card.esp["eternalos/env.txt"] = open(self.env_path, "rb").read()
        ev = Sim(card).run_script(SCRIPT)
        open(self.env_path, "wb").write(card.esp["eternalos/env.txt"])
        slot = ev["bootargs"].split("eternalos.slot=")[1][0]
        open(self.slot_file_path, "w").write(slot + "\n")
        return slot


class AbUpdate(test_ota.Base):
    def setUp(self):
        super().setUp()
        self.env.bc = CardDevice(self.env.bc)
        self.bc = self.env.bc

    def test_first_install_state_a_confirmed_b_empty(self):
        self.assertEqual((self.bc.booted(), self.bc.active(), self.bc.is_successful("a")), ("a", "a", True))
        self.assertEqual(self.bc.piece("b"), {})
        self.assertEqual(self.bc.reboot(), "a")

    def test_update_boots_new_slot_confirm_keeps_it_and_user_rollback_returns(self):
        e = self.v2(); r = e.apply()
        self.assertEqual((r["reboot_required"], r["slot"]), (True, "b"))
        self.assertEqual(self.bc.reboot(), "b")
        e = self.env.boot()
        self.assertEqual((e.status()["state"], e.status()["slot"]), ("unconfirmed", "b"))
        e.mark_good()
        for _ in range(5):
            self.assertEqual(self.bc.reboot(), "b")  # confirmed: the script stops counting
        e = self.env.boot()
        s = e.status()
        self.assertEqual((s["state"], s["version"], s["can_rollback"], s["last_result"]["kind"]), ("idle", "0.2.0", True, "updated"))
        e.rollback()
        self.assertEqual(self.bc.reboot(), "a")
        e = self.env.boot(); e.mark_good()
        self.assertEqual((e.status()["version"], e.status()["last_result"]["kind"]), ("0.1.0", "rolled_back_by_user"))
        self.assertEqual(self.bc.reboot(), "a")

    def test_forced_rollback_new_slot_never_confirms(self):
        e = self.v2(); e.apply()
        a_before = self.env.slot_hash("system", "a")
        self.assertEqual([self.bc.reboot() for _ in range(3)], ["b", "b", "b"])  # three tries, each crashes before mark_good
        self.assertEqual(self.bc.reboot(), "a")  # the fourth boot falls back
        e = self.env.boot()
        s = e.status()
        self.assertEqual((s["version"], s["slot"], s["state"]), ("0.1.0", "a", "idle"))
        self.assertEqual((s["last_result"]["kind"], s["last_result"]["build"]), ("rolled_back", 20))
        self.assertFalse(e.check()["available"])  # the failed build is not offered again
        self.assertEqual(self.env.slot_hash("system", "a"), a_before)  # the running slot was never written
        self.assertEqual([self.bc.reboot() for _ in range(3)], ["a", "a", "a"])

    def test_failed_update_then_a_newer_one_installs_into_b_again(self):
        e = self.v2(); e.apply()
        for _ in range(4):
            self.bc.reboot()
        self.env.boot()
        self.env.publish("0.3.0", 30); self.env.serve()
        e = self.env.boot(); e.check(); r = e.apply()
        self.assertEqual(r["slot"], "b")
        self.assertEqual(self.bc.reboot(), "b")  # bad_b was cleared by set_active
        e = self.env.boot(); e.mark_good()
        self.assertEqual(e.status()["version"], "0.3.0")

    def test_staging_never_writes_the_running_slot_and_only_flips_the_env_at_switch(self):
        e = self.v2(); e.check()
        a_sys, a_boot, env_before = self.env.slot_hash("system", "a"), self.env.slot_hash("boot", "a"), open(self.bc.env_path).read()
        e.stage()
        self.assertEqual((self.env.slot_hash("system", "a"), self.env.slot_hash("boot", "a")), (a_sys, a_boot))
        v = dict(l.split("=", 1) for l in open(self.bc.env_path).read().splitlines())
        self.assertEqual(v["boot_slot"], "a")  # only bad_b was set while b was being written; the flag still says a
        self.assertEqual(self.bc.reboot(), "a")  # a power cut right here boots the confirmed slot
        e = self.env.boot(); e.apply()
        self.assertEqual(self.bc.reboot(), "b")
        self.assertNotEqual(open(self.bc.env_path).read(), env_before)

    def test_power_loss_mid_write_of_b_boots_a_and_b_never_boots(self):
        e = self.v2(); e.check()
        self.env.bc.mark_unbootable("b")  # what stage() does first
        open(self.env.bc.target("system", "b"), "r+b").write(blob("partial", 5000))  # a torn write
        self.assertEqual(self.bc.reboot(), "a")
        self.assertEqual(self.bc.reboot(), "a")


if __name__ == "__main__":
    unittest.main()
