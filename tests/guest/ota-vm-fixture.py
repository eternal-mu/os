#!/usr/bin/env python3
"""Guest-side fixture for tests/system-update.sh: a VM has no A/B bootloader, so this plays one (FakeBootControl on files) and a
release server. Everything is signed with the public TEST key (ota/testkey.py); the device config trusts only that key here.
  ota-vm-fixture.py init [--slot-mib N]   fake disk + /etc/eternalos/{ota.json,ota-pubkeys,ota-release.json}; slot a = release 0.1.0 (build 10)
  ota-vm-fixture.py publish VER BUILD [--sys-mib N] [--wrong-key] [--broken] [--notes TXT]   add a release to the local host dir
  ota-vm-fixture.py serve [--rate KIB_PER_S]     run the release server on 127.0.0.1:8099 (foreground)
  ota-vm-fixture.py boot                         one bootloader decision (run at every guest boot, before sysbridge)
  ota-vm-fixture.py health                       what the boot-health step does ~25 s after HOME: mark the slot good, or reboot if it is "broken"
  ota-vm-fixture.py slots                        one line: booted/active slot, ok flags, tries, running build
"""
import argparse, hashlib, json, os, subprocess, sys, time
sys.path.insert(0, "/opt/eternalos")
from ota import release  # noqa: E402
from ota.bootctl import FakeBootControl  # noqa: E402
from ota.testkey import TEST_PUBLIC, TEST_SEED  # noqa: E402

D = "/var/lib/eternalos-vm-ota"
DISK, HOST, IMGS = D + "/fakeboot", D + "/host", D + "/imgs"
DEV = json.load(open("/etc/eternalos/device.json"))["name"]  # the boot piece is per device name
BROKEN = b"BROKEN-SLOT\n"


def blob(tag, n):
    out, i = bytearray(), 0
    while len(out) < n:
        out += hashlib.sha256(f"{tag}{i}".encode()).digest(); i += 1
    return bytes(out[:n])


def sha(b):
    return hashlib.sha256(b).hexdigest()


def init(a):
    for d in (D, HOST, IMGS, "/etc/eternalos"):
        os.makedirs(d, exist_ok=True)
    bc = FakeBootControl(DISK, slot_size=a.slot_mib << 20)
    sysimg, bootimg = blob("sys10", 8 << 20), blob("boot10", 1 << 20)
    open(bc.target("system", "a"), "r+b").write(sysimg)
    open(bc.target("boot", "a"), "r+b").write(bootimg)
    json.dump({"version": "0.1.0", "build": 10, "system_sha256": sha(sysimg), "boot_sha256": sha(bootimg), "boot_rev": 1},
              open("/etc/eternalos/ota-release.json", "w"))
    open("/etc/eternalos/ota-pubkeys", "w").write(TEST_PUBLIC.hex() + "\n")
    json.dump({"manifest_url": {c: f"http://127.0.0.1:8099/{c}/manifest.json" for c in ("stable", "beta")}, "allow_http": True, "pubkeys": "/etc/eternalos/ota-pubkeys", "release": "/etc/eternalos/ota-release.json",
               "state_dir": D + "/state", "bootctl": {"type": "fake", "root": DISK, "slot_size": a.slot_mib << 20}},
              open("/etc/eternalos/ota.json", "w"))
    open(IMGS + "/boot", "wb").write(bootimg)


def publish(a):
    system = (BROKEN if a.broken else b"") + blob(f"sys{a.build}", (a.sys_mib << 20) - (len(BROKEN) if a.broken else 0))
    sp = f"{IMGS}/s{a.build}"
    open(sp, "wb").write(system)
    seed = b"\x07" * 32 if a.wrong_key else TEST_SEED
    release.build_release(HOST, "stable", a.version, a.build, sp, {DEV: (IMGS + "/boot", "raw", 1)}, seed, notes=a.notes)
    print("published", a.version, a.build, "wrong-key" if a.wrong_key else "test-key", "broken" if a.broken else "")


def serve(a):
    class Slow(release.RangeHandler):
        def copyfile(self, src, dst):
            if a.rate and "/blobs/" in self.path:
                left = getattr(self, "_left", None)
                step = 64 * 1024
                while left is None or left > 0:
                    b = src.read(min(step, left) if left is not None else step)
                    if not b:
                        break
                    dst.write(b); dst.flush()
                    left = None if left is None else left - len(b)
                    time.sleep(step / (a.rate * 1024))
                return
            super().copyfile(src, dst)
    srv = release._Srv(("127.0.0.1", 8099), lambda *x, **k: Slow(*x, directory=HOST, **k))
    srv.requests, srv.drop_after = [], None
    srv.serve_forever()


def bc():
    return FakeBootControl(DISK)


def boot(a):
    print("bootloader: booted slot", bc().reboot())


def running_is_broken(b):
    return open(b.target("system", b.booted()), "rb").read(len(BROKEN)) == BROKEN


def health(a):
    b = bc()
    if running_is_broken(b):
        print("health: the running slot never gets healthy -> reboot")
        subprocess.run(["systemctl", "reboot", "--no-block"])
        return 1
    r = subprocess.run(["python3", "-m", "ota", "good"], cwd="/opt/eternalos", capture_output=True, text=True)
    print("health:", r.stdout.strip().replace("\n", " ")[:200], r.stderr.strip()[:200])
    return r.returncode


def slots(a):
    b = bc(); d = b._load()
    print(f"booted={d['booted']} active={d['active']} a_ok={d['slots']['a']['ok']} b_ok={d['slots']['b']['ok']} "
          f"a_tries={d['slots']['a']['tries']} b_tries={d['slots']['b']['tries']} a_bad={d['slots']['a']['bad']} b_bad={d['slots']['b']['bad']}")


def main():
    p = argparse.ArgumentParser(); s = p.add_subparsers(dest="c", required=True)
    i = s.add_parser("init"); i.add_argument("--slot-mib", type=int, default=32); i.set_defaults(f=init)
    u = s.add_parser("publish"); u.add_argument("version"); u.add_argument("build", type=int); u.add_argument("--sys-mib", type=int, default=8)
    u.add_argument("--wrong-key", action="store_true"); u.add_argument("--broken", action="store_true"); u.add_argument("--notes", default="Test release.")
    u.set_defaults(f=publish)
    v = s.add_parser("serve"); v.add_argument("--rate", type=int, default=0); v.set_defaults(f=serve)
    for n, f in (("boot", boot), ("health", health), ("slots", slots)):
        s.add_parser(n).set_defaults(f=f)
    a = p.parse_args()
    sys.exit(a.f(a) or 0)


main()
