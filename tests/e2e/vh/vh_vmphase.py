"""Phases 4 and 5 of tests/e2e/virtual-handheld.sh: the fake microSD booted in the arm64 VM, what the first start did to it, and the post-install Connect
steps against the running VM. Everything the VM shows is a check in the report; a red one is a real finding about the card under test."""
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time

import vh_card as cardlib
import vh_report as rp
import vh_vm as vmlib
from vh_steps import FORBIDDEN_IN_PUBLIC

STORAGE = "/storage/eternalos"
SETUP = STORAGE + "/system/setup.json"
HERE = os.path.dirname(os.path.abspath(__file__))
PHASE = "virtual handheld"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def boot_pieces(a, R):
    """The QEMU esp + boot_a pieces: --boot-pieces, else rebuilt from this checkout (cached by the checkout's device-layer hash), else the stale cache with a warning."""
    if a.boot_pieces and os.path.isfile(os.path.join(a.boot_pieces, "esp-qemu-arm64.img")):
        return a.boot_pieces
    d = os.path.join(a.work, "boot")
    have = all(os.path.isfile(os.path.join(d, n)) for n in ("esp-qemu-arm64.img", "boot-qemu-arm64.img"))
    if not have:
        r = subprocess.run(["bash", os.path.join(HERE, "boot-pieces.sh"), d], capture_output=True, text=True)
        have = r.returncode == 0
        R.check(PHASE, "QEMU boot pieces rebuilt from this checkout (docker, once; cached)", have, (r.stderr or r.stdout)[-200:])
    if have:
        return d
    R.add(PHASE, "QEMU boot pieces", rp.INFO, f"rebuild failed; using the older cache {vmlib.BOOT_PIECES} (its storage service may be older than the card's)")
    return vmlib.BOOT_PIECES


def guest_json(vm, path):
    try:
        return json.loads(vm.out(f"cat {path}").splitlines()[-1])
    except (ValueError, IndexError):
        return {}


def wait_for(fn, tries, gap=5):
    for _ in range(tries):
        v = fn()
        if v:
            return v
        time.sleep(gap)
    return fn()


def run_vm_phase(a, R, out, env, sd, card_files, manifest, tag, srv, cleanup):
    pieces = boot_pieces(a, R)
    vmimg = os.path.join(a.work, "vm.img")
    vmlib.clone_card(sd, vmimg)
    vmlib.swap_boot_pieces(vmimg, pieces)
    run_dir = tempfile.mkdtemp(prefix="vh-vm-", dir="/tmp")     # unix socket paths are short
    port = free_port()
    vm = vmlib.VM(vmimg, run_dir, port)
    cleanup.append(lambda: shutil.rmtree(run_dir, ignore_errors=True))
    cleanup.append(vm.kill)
    t0 = time.time()
    first, tail = vm.boot()
    R.check(PHASE, "the fake microSD boots in the arm64 VM to the first HOME frame", first is not None and vm.alive(), f"{first}s" if first else tail[-160:])
    if not vm.alive():
        return
    time.sleep(8)
    R.add(PHASE, "screens a few seconds after boot", rp.INFO, "both panels", vm.sheet("01-after-boot", out))

    # ---- storage ----
    f = vmlib.partition_facts(vm)
    R.check(PHASE, "storage grows: the games partition now reaches the end of the 8 GB card", vmlib.grown(f), f"1024 MiB -> {f['size'] * 512 // 2**20} MiB, ending at the card's end ({(f['start'] + f['size']) * 512 // 2**20} of {f['disk'] * 512 // 2**20} MiB)")
    R.check(PHASE, "the ETERNALOS volume is still exFAT with its label after the grow", f["fs"] == "exfat" and f["label"] == "ETERNALOS", f"{f['fs']} {f['label']}")
    # ---- files survive and sit where the OS reads them ----
    keep = [c for c in card_files if c["path"] != "system/setup.json"]
    paths = " ".join(f"'{STORAGE}/{c['path']}'" for c in keep)
    sums = dict(l.split(None, 1)[::-1] for l in vm.out(f"sha256sum {paths}", 180).splitlines() if re.match(r"^[0-9a-f]{64}\s", l))
    bad = [c["path"] for c in keep if sums.get(f"{STORAGE}/{c['path']}") != c["sha256"]]
    R.check(PHASE, "every file Connect wrote is in place on the card in the handheld, byte for byte (after the grow)", not bad, f"{len(keep)} files" if not bad else "differs or missing: " + ", ".join(bad[:5]))
    hs = vm.bridge({"id": 1, "cmd": "homes.status"})
    homes = {h["id"]: h for h in hs.get("result", {}).get("homes", [])} if hs.get("ok") else {}
    want = [h for h in manifest["homes"] if h != "psp"]   # PSP is optional: not a home the OS counts
    bad_homes = [h for h in want if not homes.get(h, {}).get("enabled")]
    R.check(PHASE, "the OS finds the system files: the DS, DSi and 3DS homes are enabled", not bad_homes and homes != {}, "enabled: " + ", ".join(h for h in want if h not in bad_homes) + ("; not enabled: " + ", ".join(bad_homes) if bad_homes else ""))
    # ---- setup.json: language, Wi-Fi, psk ----
    st = guest_json(vm, "/var/lib/eternalos/firstboot.json")
    R.check(PHASE, "setup.json language applied (firstboot.json card_language)", st.get("card_language") == a.language_id, f"card_language={st.get('card_language')} wanted {a.language_id}")
    # a Wi-Fi profile needs a radio; the RG DS has one, the VM gets mac80211_hwsim for the first-start step and then loses it again
    vm.out("modprobe mac80211_hwsim radios=1")
    sj = wait_for(lambda: (lambda s: s if s.get("wifi", {}).get("applied") else None)(guest_json(vm, SETUP)), 18)
    nm = vm.out("nmcli -t -f NAME,TYPE connection show")
    R.check(PHASE, "setup.json Wi-Fi: a profile was created for the network (NetworkManager)", "eternalos-slot1:802-11-wireless" in nm and bool(sj), "eternalos-slot1 present" if sj else "not applied within 90 s")
    gset = guest_json(vm, SETUP)
    R.check(PHASE, "the Wi-Fi password is gone from setup.json on the card (guest view)", bool(gset) and "psk" not in gset.get("wifi", {}), "psk absent" if "psk" not in gset.get("wifi", {}) else "PSK STILL ON THE CARD")
    leak = vm.out(f"grep -rIlF -e '{a.psk}' {STORAGE} 2>/dev/null | head -3")
    R.check(PHASE, "the Wi-Fi password is nowhere else on the card volume", not leak.strip(), leak.strip()[:120])
    # ---- first-run: the install client, crashes, the picker ----
    cli = vm.out("test -x /opt/azahar/usr/bin/eternalos-firstboot && echo yes || echo no")
    mark = vm.out("ls -a /home/kiosk/.local/share/azahar-emu 2>/dev/null | grep -c '^.firstboot-installed$'")
    R.check(PHASE, "the first-run installer client (eternalos-firstboot) is on the image", cli.endswith("yes"), "present" if cli.endswith("yes") else "missing from /opt/azahar/usr/bin: the 3DS files are never installed and the 'Setting Up' screens never appear")
    R.check(PHASE, "3DS system files installed on first start (install marker)", mark.strip().endswith("1"), "marker present" if mark.strip().endswith("1") else "no .firstboot-installed marker")
    crashes = vm.out("ls /var/lib/eternalos/reports/crashes 2>/dev/null | grep -c '\\.json$'")
    n = int(crashes.split()[-1]) if crashes.split() and crashes.split()[-1].isdigit() else -1
    R.check(PHASE, "no crash reports after the first start with these files (a home that cannot boot shows EternalOS's own message, never a crash)", n == 0, f"{n} crash report(s)" if n else "none")
    R.add(PHASE, "screens after the first start settles", rp.INFO, "both panels", vm.sheet("02-first-start", out))
    st = vm.out("runuser -u kiosk -- eternalos-mode status 2>&1")
    try:
        status = json.loads(st.splitlines()[-1])
        R.add(PHASE, "home picker content (eternalos-mode status)", rp.INFO, ", ".join(f"{h['label']}{'' if h['enabled'] else ' (off: ' + ','.join(h['missing']) + ')'}" for h in status["homes"]))
    except (ValueError, KeyError, IndexError):
        R.add(PHASE, "home picker content (eternalos-mode status)", rp.FAIL, st[-160:])
    # DS mode with the fake firmware: melonDS runs and draws nothing (a real firmware is the only thing that draws the menu)
    before = n
    vm.out("runuser -u kiosk -- eternalos-mode ds 2>&1 | tail -1", 120)
    time.sleep(12)
    run = vm.out("runuser -u kiosk -- eternalos-mode status 2>&1").splitlines()[-1:]
    after = vm.out("ls /var/lib/eternalos/reports/crashes 2>/dev/null | grep -c '\\.json$'").split()[-1:]
    R.check(PHASE, "DS home with the fake BIOS: melonDS starts and does not crash (it cannot draw a menu from invented firmware)", '"running": "melonds"' in "".join(run) and after == [str(max(before, 0))], f"crash reports {before} -> {after[0] if after else '?'}")
    R.add(PHASE, "screens in DS mode with fake firmware", rp.INFO, "blank panels are expected: invented firmware has no menu; --real-files shows it", vm.sheet("03-ds-fake-firmware", out))
    sr = vm.bridge({"id": 2, "cmd": "settings.get", "key": "user.language"})
    R.check(PHASE, "Settings store answers (the screens Settings opens read it)", sr.get("ok") is True, json.dumps(sr.get("result"))[:100] or sr.get("raw", ""))
    guard = vm.out("grep -rIl " + " ".join(f"-e '{x.decode()}'" for x in FORBIDDEN_IN_PUBLIC) + " /opt /usr/local /etc /usr/share/eternalos /usr/lib/python3 2>/dev/null | head -3", 180)
    R.check(PHASE, "the release image holds no test hook, test key or fake-file marker", not guard.strip(), guard.strip()[:160])

    # ---- 5. Connect to the running VM ----
    connect_phase(a, R, out, env, vm, port, manifest, card_files)

    # ---- back to the card: what the handheld left on it ----
    off = vm.poweroff()
    R.check(PHASE, "the VM powers off cleanly (card flushed)", off, "")
    vm.kill()
    mnt = os.path.join(out, "mnt-after")
    try:
        cardlib.mount_games(vmimg, mnt)
        s = json.load(open(os.path.join(mnt, "system", "setup.json")))
        R.check(PHASE, "the card as the handheld left it: setup.json has applied=true and no password", s.get("wifi", {}).get("applied") is True and "psk" not in s.get("wifi", {}), json.dumps({k: v for k, v in s.items() if k != "wifi"}))
        found = []
        for d, _, fs in os.walk(mnt):
            for fn in fs:
                p = os.path.join(d, fn)
                if os.path.getsize(p) < 32 << 20:
                    try:
                        if a.psk.encode() in open(p, "rb").read():
                            found.append(os.path.relpath(p, mnt))
                    except OSError:
                        pass
        R.check(PHASE, "no file on the card holds the Wi-Fi password (read on the Mac after shutdown)", not found, ", ".join(found[:3]))
    except Exception as e:  # noqa: BLE001
        R.add(PHASE, "re-read the card on the Mac after shutdown", rp.FAIL, str(e)[:200])
    finally:
        cardlib.unmount(vmimg, mnt)
    R.add(PHASE, "time in the VM phase", rp.INFO, f"{int(time.time() - t0)} s")


def connect_phase(a, R, out, env, vm, port, manifest, card_files):
    ph = "connect to the VM"
    vm.bridge({"id": 3, "cmd": "settings.set", "key": "connect.wifi", "value": True})
    pw = vm.bridge({"id": 4, "cmd": "connect.password"}).get("result", {}).get("password")
    # the RG DS has a Wi-Fi radio and serves the page on its address; the VM has a stand-in interface with the address qemu forwards the host port to
    prof = (json.load(open(os.path.join(vmlib.REPO, "devices", "rgds", "device.json"))).get("usb_bridge", {}).get("roots", {}))
    py = ("import json;d=json.load(open('/etc/eternalos/device.json'));r=d.setdefault('usb_bridge',{}).setdefault('roots',{});r.update(%r);"
          "json.dump(d,open('/run/vh-device.json','w'))" % {k: v for k, v in prof.items() if k in ("games", "screenshots")})
    vm.out("echo %s | base64 -d | python3 && mount --bind /run/vh-device.json /etc/eternalos/device.json" % __import__("base64").b64encode(py.encode()).decode())
    vm.out("rmmod mac80211_hwsim; ip link del wlan0 2>/dev/null; ip link add wlan0 type dummy && ip addr add %s/32 dev wlan0 && ip link set wlan0 up; systemctl restart eternalos-connect.service" % vmlib.GUEST_IP)
    up = wait_for(lambda: ":8731" in vm.out("ss -ltn | grep 8731"), 12, 2)
    R.check(ph, "the handheld serves Connect on its Wi-Fi address", bool(up and pw), "port 8731" if up and pw else "no listener or no password")
    if not (up and pw):
        return
    up_dir = os.path.join(out, "fake-upload")
    os.makedirs(up_dir, exist_ok=True)
    up_game = os.path.join(up_dir, "vh-remaining-game.nes")
    with open(up_game, "wb") as fh:
        fh.write(b"NES\x1a" + bytes([2, 1, 0, 0]) + bytes(8) + bytes(32768 + 8192))
    games = [os.path.basename(g["path"]) for g in manifest["games"] if g.get("sha256")]
    cfg = {"url": f"http://eternalos.local:{port}/", "outDir": out, "password": pw, "homes": list(manifest["homes"]), "games": games,
           "upload": {"path": up_game, "name": "vh-remaining-game.nes"}}
    cp = os.path.join(out, "connect-config.json")
    with open(cp, "w") as fh:
        json.dump(dict(cfg, password="(on the handheld's screen)"), fh)       # the copy that stays in results does not hold the password
    with open(cp + ".run", "w") as fh:
        json.dump(cfg, fh)
    r = subprocess.run(["node", os.path.join(HERE, "browser", "connect-flow.mjs"), cp + ".run"], env=env, capture_output=True, text=True)
    os.unlink(cp + ".run")
    with open(os.path.join(out, "connect.log"), "w") as fh:
        fh.write(r.stdout + r.stderr)
    R.from_browser(ph, os.path.join(out, "connect-steps.json"))
    got = vm.out(f"ls -l {STORAGE}/games/vh-remaining-game.nes 2>&1 | head -1")
    R.check(ph, "the game sent over the network is a file on the card in the handheld", "vh-remaining-game.nes" in got and "No such" not in got, got[-100:])
