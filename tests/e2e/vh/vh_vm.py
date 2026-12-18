"""The virtual handheld: the fake microSD booted in the arm64 VM (tools/run-arm64.sh: qemu virt + HVF, edk2, two 640x480 heads, virtio input), driven over
its serial console (tools/gx.py) and QMP, and the checks listed in docs/testing-virtual-handheld.md. What differs from the RG DS is in docs/testing-virtual-handheld.md."""
import json
import os
import re
import shlex
import subprocess
import time

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
ESP_START, BOOT_A_START, SECTOR = 32768, 163840, 512      # partitions 1 and 2 of the card layout (docs/image.md)
GUEST_IP = "10.0.2.16"                                    # the address the Wi-Fi stand-in interface gets; qemu forwards a host port to it
BOOT_PIECES = os.path.expanduser("~/.cache/eternalos-build-vm/out")


def clone_card(src, dst):
    """APFS copy-on-write clone (instant, no disk) of the card image: the VM boots a copy, the original stays what Connect wrote."""
    if os.path.exists(dst):
        os.unlink(dst)
    subprocess.run(["/bin/cp", "-c", src, dst], check=True)


def swap_boot_pieces(img, pieces):
    """The card's esp and boot_a partitions are the RG DS's (U-Boot, Rockchip kernel); the VM boots UEFI + GRUB + a Debian kernel, so those two partitions
    get the QEMU pieces (same sizes: 64 MiB and 256 MiB). system_a, data, games and the partition table stay the card's own."""
    for name, start, size in (("esp-qemu-arm64.img", ESP_START, 64 << 20), ("boot-qemu-arm64.img", BOOT_A_START, 256 << 20)):
        p = os.path.join(pieces, name)
        if os.path.getsize(p) > size:
            raise RuntimeError(f"{p} is larger than the card's partition ({size} bytes)")
        with open(p, "rb") as s, open(img, "r+b") as d:
            d.seek(start * SECTOR)
            while True:
                b = s.read(1 << 20)
                if not b:
                    break
                d.write(b)


def sha256_list(paths):
    return "sha256sum " + " ".join(shlex.quote(p) for p in paths)


class VM:
    def __init__(self, disk, run_dir, host_port, log=print):
        self.disk, self.R, self.port, self.log = disk, run_dir, host_port, log
        os.makedirs(self.R, exist_ok=True)
        self.env = dict(os.environ, R=self.R, DISK=disk, DISK_FORMAT="raw", BOOT_TIMEOUT="180",
                        QEMU_EXTRA=f"-nic user,hostfwd=tcp:127.0.0.1:{host_port}-{GUEST_IP}:8731")
        self.started = None

    def boot(self):
        """Persisting boot (the card is written to, as on the device). Returns (seconds to the first frame or None, output)."""
        t0 = time.time()
        r = subprocess.run([os.path.join(REPO, "tools", "run-arm64.sh"), "--headless", "--keep", "--persist", "--two-screens"],
                           env=self.env, capture_output=True, text=True)
        self.started = time.time()
        m = re.search(r"first HOME frame: ([\d.]+)s", r.stdout)
        return (float(m.group(1)) if m else None), (r.stdout + r.stderr)[-400:]

    @property
    def pid(self):
        try:
            return int(open(os.path.join(self.R, "qemu.pid")).read())
        except (OSError, ValueError):
            return None

    def alive(self):
        try:
            os.kill(self.pid, 0)
            return True
        except (TypeError, OSError):
            return False

    def gx(self, cmd, t=60):
        """(exit code, output) of a root shell command in the guest."""
        r = subprocess.run(["python3", os.path.join(REPO, "tools", "gx.py"), "-t", str(t), cmd], env=self.env, capture_output=True, text=True)
        return r.returncode, r.stdout.strip()

    def out(self, cmd, t=60):
        return self.gx(cmd, t)[1]

    def bridge(self, obj):
        """One sysbridge request over the guest's socket (tests/lib.sh `bridge`); returns the parsed reply."""
        py = "import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock'); s.send(sys.stdin.read().encode()); print(s.makefile().readline().strip())"
        _, o = self.gx(f"printf '%s\\n' {shlex.quote(json.dumps(obj))} | python3 -c {shlex.quote(py)}")
        try:
            return json.loads(o.splitlines()[-1])
        except (ValueError, IndexError):
            return {"ok": False, "raw": o[-200:]}

    def shot(self, path, head):
        """Screenshot of one panel (head = Virtual-1 top, Virtual-2 bottom), pulled over serial."""
        r = subprocess.run(["python3", os.path.join(REPO, "tools", "guestshot.py"), os.path.join(self.R, "ser.sock"), path, head], env=self.env, capture_output=True)
        return r.returncode == 0 and os.path.exists(path)

    def sheet(self, name, outdir):
        """Both panels side by side as one downscaled picture (one file per moment). Returns the file name or ''."""
        top, bot = os.path.join(outdir, f".{name}-top.png"), os.path.join(outdir, f".{name}-bot.png")
        if not (self.shot(top, "Virtual-1") and self.shot(bot, "Virtual-2")):
            return ""
        try:
            from PIL import Image
            a, b = Image.open(top).convert("RGB"), Image.open(bot).convert("RGB")
            w = Image.new("RGB", (a.width + b.width + 8, max(a.height, b.height)), "white")
            w.paste(a, (0, 0))
            w.paste(b, (a.width + 8, 0))
            out = os.path.join(outdir, f"vm-{name}.png")
            w.save(out)
            for f in (top, bot):
                os.unlink(f)
            return os.path.basename(out)
        except ImportError:
            os.replace(top, os.path.join(outdir, f"vm-{name}-top.png"))
            os.replace(bot, os.path.join(outdir, f"vm-{name}-bottom.png"))
            return f"vm-{name}-top.png"

    def poweroff(self, wait=60):
        self.gx("sync; systemctl poweroff", 20)
        end = time.time() + wait
        while time.time() < end and self.alive():
            time.sleep(1)
        if self.alive():
            os.kill(self.pid, 15)
            time.sleep(2)
        return not self.alive()

    def kill(self):
        if self.alive():
            os.kill(self.pid, 9)


# ---- guest-side facts, each one a single gx call so tests can fake `vm.out` ----
def partition_facts(vm):
    """{start, size, disk, end_gap}: partition 7 (`games`) in 512-byte sectors and the disk's size."""
    o = vm.out("g=$(readlink -f /dev/disk/by-partlabel/games); n=${g##*/}; d=$(basename \"$(readlink -f /sys/class/block/$n/..)\"); "
               "echo $(cat /sys/class/block/$n/start) $(cat /sys/class/block/$n/size) $(cat /sys/class/block/$d/size) $(blkid -o value -s TYPE $g) $(blkid -o value -s LABEL $g)").splitlines()[-1].split()
    return {"start": int(o[0]), "size": int(o[1]), "disk": int(o[2]), "fs": o[3] if len(o) > 3 else "", "label": o[4] if len(o) > 4 else ""}


def grown(f, slack=2048 + 33):
    """The games partition reaches the end of the disk (within the backup GPT) and is bigger than the 1 GiB it ships at."""
    return f["start"] + f["size"] >= f["disk"] - slack and f["size"] > 2 * 1024 * 1024 + 1
