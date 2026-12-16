"""Boot control: the only thing the engine knows about the bootloader. One slot flag per device; system and boot
pieces switch together (docs/ota.md).

  booted()            slot we are running now
  active()            slot the bootloader will try next
  set_active(slot)    make slot next, unverified, with TRIES boot attempts
  mark_successful(s)  confirm slot s; the bootloader stops counting
  is_successful(s) / is_unbootable(s) / tries_left(s)
  mark_unbootable(s)
  target(kind, slot)  path of the block device/file for kind 'system' or 'boot' of that slot
"""
import json
import os

from .errors import OtaError

SLOTS = ("a", "b")
TRIES = 3


def other(slot):
    return "b" if slot == "a" else "a"


class BootControl:
    def booted(self): raise NotImplementedError
    def active(self): raise NotImplementedError
    def set_active(self, slot): raise NotImplementedError
    def mark_successful(self, slot): raise NotImplementedError
    def mark_unbootable(self, slot): raise NotImplementedError
    def is_successful(self, slot): raise NotImplementedError
    def is_unbootable(self, slot): raise NotImplementedError
    def tries_left(self, slot): raise NotImplementedError
    def target(self, kind, slot): raise NotImplementedError


class NoSlots(BootControl):
    """A device without update slots (the RG DS own-image card: one system, no A/B yet): checking for an update works, writing one never does.
    target() is the only way the engine reaches a block device, and it refuses, so no apply can start."""
    def booted(self): return "a"
    def active(self): return "a"
    def set_active(self, slot): raise OtaError("bootctl_failed", "no update slots on this device")
    def mark_successful(self, slot): pass
    def mark_unbootable(self, slot): pass
    def is_successful(self, slot): return True
    def is_unbootable(self, slot): return False
    def tries_left(self, slot): return TRIES
    def target(self, kind, slot): raise OtaError("bootctl_failed", "no update slots on this device")


class FakeBootControl(BootControl):
    """File-backed simulation of a bootloader with Android-A/B semantics, including the retry countdown and the fall
    back to the other slot. Slot targets are plain files in `root`. reboot() plays one boot; tests call it between
    engine instances to model a reboot."""

    def __init__(self, root, slot_size=1 << 20, initial="a"):
        self.root, self.slot_size = root, slot_size
        os.makedirs(root, exist_ok=True)
        self.path = os.path.join(root, "bootctl.json")
        if not os.path.exists(self.path):
            for kind in ("system", "boot"):
                for s in SLOTS:
                    with open(self.target(kind, s), "wb") as f:
                        f.truncate(slot_size)
            self._save({"active": initial, "booted": initial,
                        "slots": {s: {"ok": s == initial, "tries": TRIES, "bad": False} for s in SLOTS}})

    def _load(self):
        with open(self.path) as f:
            return json.load(f)

    def _save(self, d):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(d, f)
        os.replace(tmp, self.path)

    def booted(self): return self._load()["booted"]
    def active(self): return self._load()["active"]
    def is_successful(self, slot): return self._load()["slots"][slot]["ok"]
    def is_unbootable(self, slot): return self._load()["slots"][slot]["bad"]
    def tries_left(self, slot): return self._load()["slots"][slot]["tries"]

    def set_active(self, slot):
        d = self._load()
        d["active"], d["slots"][slot] = slot, {"ok": False, "tries": TRIES, "bad": False}
        self._save(d)

    def mark_successful(self, slot):
        d = self._load()
        d["slots"][slot].update(ok=True, bad=False, tries=TRIES)
        self._save(d)

    def mark_unbootable(self, slot):
        d = self._load()
        d["slots"][slot].update(ok=False, bad=True)
        self._save(d)

    def target(self, kind, slot):
        return os.path.join(self.root, f"{kind}_{slot}.img")

    def reboot(self):
        """One boot as the bootloader does it. Returns the slot that booted."""
        d = self._load()
        s = d["active"]
        sl = d["slots"][s]
        if not sl["ok"] and not sl["bad"]:
            if sl["tries"] <= 0:
                sl["bad"] = True
            else:
                sl["tries"] -= 1
        if sl["bad"]:
            s = other(s)
            if d["slots"][s]["bad"]:
                raise RuntimeError("both slots unbootable")
            d["active"] = s
        d["booted"] = s
        self._save(d)
        return s


class _Cmd:
    """Runs an external tool through an injectable runner so the backends are testable without a device."""

    def __init__(self, runner=None):
        self.run = runner or self._real

    @staticmethod
    def _real(argv):
        import subprocess
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=20)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise OtaError("bootctl_failed", f"{argv[0]}: {e}")
        if p.returncode:
            raise OtaError("bootctl_failed", f"{' '.join(argv)}: {p.stderr.strip()[:200]}")
        return p.stdout


class AndroidAB(BootControl):
    """Qualcomm A/B through the `qbootctl` tool (boot-control HAL on a non-Android userland). Flags are the ones
    qbootctl documents as of 2026-12; NOT yet run on a device (docs/ota.md)."""

    def __init__(self, targets, runner=None, tool="qbootctl", booted_slot=None):
        """targets: {"system_a": "/dev/disk/by-partlabel/system_a", ...}"""
        self.t, self.c, self.tool, self._booted = targets, _Cmd(runner), tool, booted_slot

    def _q(self, *a):
        return self.c.run([self.tool, *a])

    @staticmethod
    def _letter(out):
        s = out.strip().lower().replace("_", "")[-1:]
        if s not in SLOTS:
            raise OtaError("bootctl_failed", f"unexpected slot {out.strip()!r}")
        return s

    def booted(self): return self._booted or self._letter(self._q("-c"))
    def active(self): return self._letter(self._q("-a"))
    def set_active(self, slot): self._q("-s", slot)  # HAL setActiveBootSlot: marks unverified, resets retry count
    def mark_successful(self, slot):
        if slot != self.booted():
            raise OtaError("bootctl_failed", "the HAL only marks the running slot successful")
        self._q("-m")
    def mark_unbootable(self, slot): self._q("-u", slot)
    def is_successful(self, slot): return self._q("-x", slot).strip().lower() in ("1", "true", "yes")
    def is_unbootable(self, slot): return self._q("-b", slot).strip().lower() in ("0", "false", "no")
    def tries_left(self, slot): return TRIES if not self.is_successful(slot) and not self.is_unbootable(slot) else 0
    def target(self, kind, slot): return self.t[f"{kind}_{slot}"]


class UBootEnv(BootControl):
    """U-Boot env backend (Rockchip). Variables (the boot script implements the countdown, docs/ota.md):
    boot_slot, and per slot ok_<s> (1 confirmed), try_<s> (tries left), bad_<s> (1 unbootable)."""

    def __init__(self, targets, runner=None, cmdline=None, getenv="fw_printenv", setenv="fw_setenv"):
        self.t, self.c, self.g, self.s = targets, _Cmd(runner), getenv, setenv
        self._cmdline = cmdline or (lambda: open("/proc/cmdline").read())

    def _get(self, var, default=""):
        out = self.c.run([self.g, "-n", var]).strip()
        return out or default

    def _set(self, var, val): self.c.run([self.s, var, str(val)])

    def booted(self):
        for tok in self._cmdline().split():
            if tok.startswith("ds_slot=") and tok[8:] in SLOTS:
                return tok[8:]
        raise OtaError("bootctl_failed", "no ds_slot= on the kernel command line")

    def active(self):
        s = self._get("boot_slot", "a")
        if s not in SLOTS:
            raise OtaError("bootctl_failed", f"boot_slot={s!r}")
        return s

    def set_active(self, slot):
        self._set(f"ok_{slot}", 0); self._set(f"try_{slot}", TRIES); self._set(f"bad_{slot}", 0)
        self._set("boot_slot", slot)  # last: a power cut earlier leaves the old slot active

    def mark_successful(self, slot): self._set(f"ok_{slot}", 1); self._set(f"bad_{slot}", 0); self._set(f"try_{slot}", TRIES)
    def mark_unbootable(self, slot): self._set(f"bad_{slot}", 1); self._set(f"ok_{slot}", 0)
    def is_successful(self, slot): return self._get(f"ok_{slot}", "0") == "1"
    def is_unbootable(self, slot): return self._get(f"bad_{slot}", "0") == "1"
    def tries_left(self, slot): return int(self._get(f"try_{slot}", "0") or 0)
    def target(self, kind, slot): return self.t[f"{kind}_{slot}"]
