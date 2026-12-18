"""The x86 VM half of the install-flow e2e (tests/install-flow-e2e.sh): the card Connect just wrote, booted on this Linux host.

The released card is an arm64 image and needs the Mac's HVF; here the x86 dev image stands in for the system partitions (scrubbed copy, this checkout's code,
tests/e2e/vh/x86-prep.sh) and the card's own exFAT ETERNALOS volume, the one Connect wrote through its folder pickers, is attached as a second disk and mounted at
/storage/eternalos the way the device does. Everything that cannot run on that image is a SKIP row that says why (never a pass), and `--strict` turns those red.
Rows are recorded through vh_report.Report; the VM is always shut down and the scratch disk deleted.
"""
import json
import os
import shlex
import shutil
import subprocess
import time

import vh_report as rp

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
SRC_IMG = os.environ.get("VH_X86_IMAGE", "/mnt/build/eternalos/out/eternalos.img")
PH = "x86 vm"


def gx(work, cmd, timeout=60):
    """Run a shell command in the guest over the serial socket: (exit code, output). 124 = no answer."""
    try:
        r = subprocess.run(["python3", os.path.join(REPO, "tools", "gx.py"), "-t", str(timeout), cmd], env=dict(os.environ, R=work), capture_output=True, text=True, timeout=timeout + 30)
    except subprocess.TimeoutExpired:
        return 124, ""
    return r.returncode, r.stdout.strip()


def bridge(work, cmd):
    code, out = gx(work, "printf '%s\\n' " + shlex.quote(json.dumps({"v": 1, "cmd": cmd})) +
                   " | python3 -c \"import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect('/run/sysbridge.sock'); s.send(sys.stdin.read().encode()); print(s.makefile().readline().strip())\"")
    try:
        return json.loads(out.splitlines()[-1])
    except (ValueError, IndexError):
        return {"ok": False, "error": out[-120:]}


def run_x86_phase(a, R, out, card_img, card_files, manifest, strict=False):
    t0 = time.time()
    need = {"qemu-system-x86_64": "qemu", "sudo": "passwordless sudo"}
    missing = [k for k in need if not shutil.which(k)]
    if not os.access("/dev/kvm", os.W_OK):
        missing.append("/dev/kvm")
    if not os.path.isfile(SRC_IMG):
        missing.append(SRC_IMG)
    if not os.path.isfile("/usr/share/OVMF/OVMF_CODE_4M.fd"):
        missing.append("OVMF")
    if missing:
        R.add(PH, "x86 VM prerequisites", rp.SKIP, "missing: " + ", ".join(missing))
        return
    work = os.environ.get("VH_X86_WORK", "/mnt/build/eternalos-e2e-" + str(os.getpid()))
    os.makedirs(work, exist_ok=True)
    shots = os.path.join(out, "vm-shots")
    os.makedirs(shots, exist_ok=True)
    env = dict(os.environ, R=work, QEMU_EXTRA=f"-drive file={card_img},if=virtio,format=raw,snapshot=on", BOOT_TIMEOUT="150")
    up = False
    try:
        # ---- scratch disk ----
        r = subprocess.run([os.path.join(HERE, "x86-prep.sh"), SRC_IMG], env=dict(os.environ, R=work), capture_output=True, text=True)
        R.check(PH, "scratch system disk: this checkout's code, no system file left from the dev image's owner", r.returncode == 0, (r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else "")
        if r.returncode:
            return
        # ---- boot ----
        t1 = time.time()
        r = subprocess.run([os.path.join(REPO, "run.sh"), "--headless", "--keep"], env=env, capture_output=True, text=True)
        up = os.path.exists(os.path.join(work, "qemu.pid"))
        line = next((l for l in r.stdout.splitlines() if "first HOME frame" in l), "")
        R.check(PH, "the card's system boots to a first frame", r.returncode == 0 and bool(line), line or (r.stdout + r.stderr)[-160:])
        if r.returncode:
            return
        # ---- the card volume, as the device sees it ----
        code, o = gx(work, "findmnt -no SOURCE,FSTYPE /storage/eternalos; blkid -s LABEL -o value /dev/vdb7")
        R.check(PH, "the card's ETERNALOS exFAT volume mounts at /storage/eternalos", code == 0 and "exfat" in o and "ETERNALOS" in o, o.replace("\n", " "))
        want = [f for f in card_files if f["path"] != "system/setup.json"]
        arg = " ".join(shlex.quote(f["path"]) for f in want)
        code, o = gx(work, f"cd /storage/eternalos && sha256sum -- {arg}", timeout=240)
        have = {l.split(None, 1)[1].strip(): l.split()[0] for l in o.splitlines() if len(l.split(None, 1)) == 2}
        bad = [f["path"] for f in want if have.get(f["path"]) != f["sha256"]]
        R.check(PH, "every file Connect wrote is on the volume in the guest, byte for byte (SHA-256 inside the VM)", not bad and bool(want), f"{len(want) - len(bad)}/{len(want)} files" + (": " + ", ".join(bad[:3]) if bad else ""))
        # ---- games sorted by system ----
        by_sha = {f["sha256"]: f["path"] for f in card_files}
        where = {}
        for g in manifest["games"]:
            if g.get("sha256") and g["sha256"] in by_sha:
                where[g["path"].rsplit("/", 1)[-1]] = by_sha[g["sha256"]]
        sorted_ok = all(("/" + ext + "/") in p.lower() or ("/" + ext2 + "/") in p.lower() for name, p in where.items() for ext, ext2 in [{"nds": ("ds", "nds"), "3dsx": ("3ds", "3dsx"), "nes": ("nes", "nes")}.get(name.rsplit(".", 1)[-1], ("", ""))] if ext)
        R.check(PH, "the games Connect sorted sit in one folder per system on the card", bool(where) and sorted_ok, "; ".join(f"{k} -> {v}" for k, v in where.items()))
        # ---- the OS reads the card ----
        fb = bridge(work, "firstboot.files")
        homes = {h["id"]: h["enabled"] for h in fb.get("result", {}).get("homes", [])}
        R.check(PH, "the OS finds the system files Connect put on the card (DS, DSi and 3DS homes enabled)", all(homes.get(h) for h in ("ds", "dsi", "3ds")), json.dumps(homes))
        code, ph = gx(work, "python3 /opt/eternalos/sysbridge/firstboot.py phase")
        R.add(PH, "first-start phase on the card's files", rp.INFO, ph.splitlines()[-1] if ph else "no answer")
        # ---- Wi-Fi, language, time zone from setup.json ----
        gx(work, "modprobe mac80211_hwsim radios=1; true")
        ok = False
        for _ in range(12):
            code, o = gx(work, "cat /storage/eternalos/system/setup.json; echo; nmcli -t -f NAME con show | grep -c eternalos-slot1")
            lines = o.splitlines()
            if len(lines) >= 2 and '"applied": true' in lines[-2] and lines[-1].strip() == "1" and getattr(a, "psk", "") not in lines[-2]:
                ok = True
                break
            time.sleep(5)
        R.check(PH, "Connect's Wi-Fi becomes a saved network and the password leaves the card", ok, "profile eternalos-slot1 exists, setup.json holds no password" if ok else o[-160:])
        code, o = gx(work, "timedatectl | grep 'Time zone'; python3 -c \"import json;d=json.load(open('/var/lib/eternalos/firstboot.json'));print(d)\" 2>&1 | tail -1")
        R.add(PH, "language and time zone from setup.json reach the system at the end of first start", rp.SKIP,
              "blocked: the dev image has no first-start client (eternalos-firstboot is not built into it), so first start never finishes and its last step never runs; " + o.replace("\n", " | ")[:100])
        # ---- screenshots, one contact sheet ----
        subprocess.run(["python3", os.path.join(REPO, "tools", "guestshot.py"), os.path.join(work, "ser.sock"), os.path.join(shots, "vm-first-frame.png")], capture_output=True)
        # ---- the home cycle ----
        code, o = gx(work, "ls -d /opt/melonds /opt/ppsspp /opt/azahar 2>&1; pgrep -x sway >/dev/null && echo sway || echo no-sway")
        have_ds, have_psp, two_panel = "/opt/melonds" in o and "cannot access '/opt/melonds'" not in o, "/opt/ppsspp" in o and "cannot access '/opt/ppsspp'" not in o, "no-sway" not in o
        for step, ready in (("DS: switch to the DS home, open a game from the folder Connect sorted, play 30 s, back to HOME", have_ds and two_panel),
                            ("DSi: switch to the DSi home, open a game, play 30 s, back to HOME", have_ds and two_panel),
                            ("3DS: switch to the 3DS HOME Menu, open a game, play 30 s, back to HOME", False),
                            ("PSP: switch to the PSP home, open a game, play 30 s, back to HOME", have_psp and two_panel)):
            why = []
            if not (have_ds or step.startswith(("3DS", "PSP"))):
                why.append("no melonDS in the x86 image")
            if step.startswith("PSP") and not have_psp:
                why.append("no PPSSPP in the x86 image")
            if step.startswith("3DS"):
                why.append("HOME Menu cannot start from invented system files (docs/testing-virtual-handheld.md), and the dev image has no first-start client to install them")
            if not two_panel:
                why.append("the x86 session is one panel (cage), eternalos-mode needs the two-panel sway session")
            R.add(PH, step, rp.SKIP if not ready else rp.INFO, "blocked: " + "; ".join(why) if why else "emulator and session present, but the stand-in firmware draws nothing, see docs/install-flow-e2e.md")
        R.add(PH, "x86 phase time", rp.INFO, f"{time.time() - t1:.0f} s boot to end, {time.time() - t0:.0f} s with the disk")
    finally:
        pidf = os.path.join(work, "qemu.pid")
        if os.path.exists(pidf):
            try:
                pid = int(open(pidf).read().strip())
                os.kill(pid, 15)
                for _ in range(30):
                    try:
                        os.kill(pid, 0)
                    except OSError:
                        break
                    time.sleep(1)
            except (OSError, ValueError):
                pass
        # the scratch disks hold a copy of the dev image: gone after every run
        for d in ("out", "mnt"):
            p = os.path.join(work, d)
            if os.path.isdir(p) and os.path.realpath(p).startswith(os.path.realpath(work) + os.sep) and work.startswith("/mnt/build/"):
                subprocess.run(["find", p, "-mindepth", "1", "-delete"], capture_output=True)
        for f in ("imgsync.log", "scrubbed.txt"):
            try:
                os.unlink(os.path.join(work, f))
            except OSError:
                pass
