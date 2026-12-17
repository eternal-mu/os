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
import contextlib
import fcntl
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
    """U-Boot backend of the RG DS card (Rockchip). There is no saved U-Boot environment: the card's boot.scr (devices/rgds/boot/boot.cmd)
    reads and writes one text file on the esp, eternalos/env.txt, and so do we. Variables (the script implements the countdown, docs/ota.md):
      boot_slot a|b  slot to boot next        boot_try 0..3  boots left for an unconfirmed slot       boot_ok 1  boot_slot is confirmed
      ok_<s> 1  slot s held a confirmed system   bad_<s> 1  slot s is unbootable (the script sets it on a fallback, mark_unbootable too)
    Every write is the whole file, temp + fsync + rename in the same directory, so a power cut leaves the old or the new file and U-Boot
    never sees half of a switch. The esp is mounted for the one operation (when `esp_dev` is given) and unmounted again. Nothing here writes
    a system or boot slot: the engine does, through target(); and set_active/mark_unbootable never touch the running slot's flags the wrong way."""

    TMP = ".tmp"

    def __init__(self, targets, env_path="/run/eternalos/esp/eternalos/env.txt", esp_dev=None, mountpoint="/run/eternalos/esp", runner=None,
                 slot_file="/run/eternalos/slot", cmdline=None, lock_path=None):
        """targets: {"system_a": "/dev/disk/by-partlabel/system_a", ...}. env_path: the file as seen once the esp is mounted at `mountpoint`
        (a card without `esp_dev` is expected to have it mounted already: tests). lock_path: flock file serialising our own processes."""
        if not targets:
            raise OtaError("bad_config", "uboot bootctl needs targets")
        self.t, self.env_path, self.esp_dev, self.mp, self.c = targets, env_path, esp_dev, mountpoint, _Cmd(runner)
        self.slot_file, self.lock_path = slot_file, lock_path
        self._cmdline = cmdline or (lambda: open("/proc/cmdline").read())

    # ---- the file ----------------------------------------------------------------------------------------------
    @staticmethod
    def _parse(raw):
        """What boot.cmd would make of the file: unusable pieces fall back to slot a, 3 tries, confirmed."""
        d = {}
        for line in raw.splitlines():
            k, eq, v = line.partition("=")
            if eq and k.isidentifier():
                d[k] = v.strip()
        if (d.get("boot_slot") not in SLOTS or d.get("boot_try") not in ("0", "1", "2", "3")
                or d.get("boot_ok") not in ("0", "1")):
            d.update(boot_slot="a", boot_try="3", boot_ok="1")
        return d

    @contextlib.contextmanager
    def _esp(self, write):
        lock = None
        if self.lock_path:
            os.makedirs(os.path.dirname(self.lock_path), exist_ok=True)
            lock = open(self.lock_path, "a"); fcntl.flock(lock, fcntl.LOCK_EX)
        mounted = False
        try:
            if self.esp_dev:
                os.makedirs(self.mp, exist_ok=True)
                self.c.run(["mount", "-t", "vfat", "-o", "rw,sync,noatime" if write else "ro,noatime", self.esp_dev, self.mp]); mounted = True
            yield
        finally:
            try:
                if mounted:
                    self.c.run(["umount", self.mp])
            finally:
                if lock:
                    lock.close()

    def _read(self):
        with self._esp(False):
            return self._parse_file()

    def _update(self, change):
        """Read, let `change(dict)` edit, write the whole file atomically. `change` may raise to abort before any write."""
        with self._esp(True):
            d = self._parse_file()
            change(d)
            if d.get("boot_slot") not in SLOTS:
                raise OtaError("bootctl_failed", "refusing to write an env without a valid boot_slot")
            ddir = os.path.dirname(self.env_path)
            if not os.path.isdir(ddir):
                raise OtaError("bootctl_failed", f"{ddir} does not exist: this is not our esp")
            tmp = self.env_path + self.TMP
            try:
                with open(tmp, "w") as f:
                    f.write("".join(f"{k}={v}\n" for k, v in d.items()))
                    f.flush(); os.fsync(f.fileno())
                os.replace(tmp, self.env_path)
                fd = os.open(ddir, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError as e:
                with contextlib.suppress(OSError):
                    os.remove(tmp)
                raise OtaError("bootctl_failed", f"cannot write {self.env_path}: {e}")

    def _parse_file(self):
        try:
            with open(self.env_path, "rb") as f:
                return self._parse(f.read(1 << 16).decode("latin-1"))
        except FileNotFoundError:
            return self._parse("")
        except OSError as e:
            raise OtaError("bootctl_failed", f"cannot read {self.env_path}: {e}")

    @staticmethod
    def _slot(slot):
        if slot not in SLOTS:
            raise OtaError("bootctl_failed", f"bad slot {slot!r}")
        return slot

    # ---- BootControl -------------------------------------------------------------------------------------------
    def booted(self):
        try:
            s = open(self.slot_file).read().strip()  # written by the initramfs
        except OSError:
            s = ""
        if s in SLOTS:
            return s
        for tok in self._cmdline().split():
            if tok.startswith("eternalos.slot=") and tok.partition("=")[2] in SLOTS:
                return tok.partition("=")[2]
        raise OtaError("bootctl_failed", "cannot tell which slot booted (no /run/eternalos/slot, no eternalos.slot= on the kernel command line)")

    def active(self): return self._read()["boot_slot"]

    def set_active(self, slot):
        self._slot(slot)

        def change(d):
            cur = d["boot_slot"]
            if d.get("boot_ok") == "1":
                d[f"ok_{cur}"] = "1"  # the slot we leave was confirmed: it stays the rollback target
            d.update(boot_slot=slot, boot_try=str(TRIES), boot_ok="0")
            d[f"ok_{slot}"], d[f"bad_{slot}"] = "0", "0"
        self._update(change)

    def mark_successful(self, slot):
        self._slot(slot)
        if slot != self.booted():
            raise OtaError("bootctl_failed", "only the running slot can be confirmed")

        def change(d):
            if d["boot_slot"] != slot:
                raise OtaError("bootctl_failed", f"running slot {slot} is not the slot U-Boot will boot ({d['boot_slot']}); not confirming")
            d.update(boot_ok="1", boot_try=str(TRIES)); d[f"ok_{slot}"], d[f"bad_{slot}"] = "1", "0"
        self._update(change)

    def mark_unbootable(self, slot):
        self._slot(slot)
        if slot == self.booted():
            raise OtaError("bootctl_failed", "never mark the running slot unbootable")

        def change(d):
            d[f"bad_{slot}"], d[f"ok_{slot}"] = "1", "0"
        self._update(change)

    def is_successful(self, slot):
        d = self._read()
        return d.get(f"bad_{self._slot(slot)}") != "1" and (d.get(f"ok_{slot}") == "1" or (d["boot_slot"] == slot and d["boot_ok"] == "1"))

    def is_unbootable(self, slot): return self._read().get(f"bad_{self._slot(slot)}") == "1"

    def tries_left(self, slot):
        d = self._read()
        if d.get(f"bad_{self._slot(slot)}") == "1":
            return 0
        return int(d["boot_try"]) if d["boot_slot"] == slot and d["boot_ok"] != "1" else TRIES

    def target(self, kind, slot): return self.t[f"{kind}_{self._slot(slot)}"]
