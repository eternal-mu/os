#!/usr/bin/env python3
"""check-bootscr.py boot.scr: run the BUILT boot.scr of the card (a mkimage script image, or the plain text) through the host U-Boot interpreter
(tests/unit/ubootsim.py) and fail unless the slot logic holds: fresh card boots a; an update to b boots b three times then falls back to a with
b marked bad; a confirmed b stays; a missing/corrupt env boots a; the kernel arguments carry the watchdog words (eternalos.wdt=1 watchdog.handle_boot_enabled=0 panic=5). The same scenarios as tests/unit/test_rgds_boot_script.py, on the artifact.
Exit 0 and one line on success. Part of card/preflight.sh."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "tests", "unit"))
from ubootsim import Card, Sim, boot_piece  # noqa: E402

IH_MAGIC = 0x27051956


def script_text(raw):
    """The script of a legacy-format mkimage script image: 64-byte header, then (size, 0) as big-endian u32, then the script."""
    if len(raw) >= 72 and struct.unpack(">I", raw[:4])[0] == IH_MAGIC:
        if raw[30] != 6:  # ih_type IH_TYPE_SCRIPT
            raise SystemExit("not a script image (ih_type %d)" % raw[30])
        size = struct.unpack(">I", raw[64:68])[0]
        return raw[72:72 + size].decode("latin-1")
    return raw.decode("latin-1")


def boot(env_text, a=True, b=True, script=None):
    c = Card(boot_a=boot_piece("a") if a else None, boot_b=boot_piece("b") if b else None)
    if env_text is not None:
        c.esp["eternalos/env.txt"] = env_text
    ev = Sim(c).run_script(script)
    return (ev["bootargs"].split("eternalos.slot=")[1][0] if ev else None), c


def main(path):
    script = script_text(open(path, "rb").read())
    fails = []

    def want(what, got, exp):
        if got != exp:
            fails.append(f"{what}: got {got!r}, want {exp!r}")
    fresh = b"boot_slot=a\nboot_try=3\nboot_ok=1\n"
    want("fresh card", boot(fresh, b=False, script=script)[0], "a")
    for name, raw in (("missing", None), ("corrupt", bytes(range(256))), ("bad slot", b"boot_slot=q\nboot_try=3\nboot_ok=0\n")):
        want(f"{name} env", boot(raw, script=script)[0], "a")
    c = Card(boot_a=boot_piece("a"), boot_b=boot_piece("b"))
    c.esp["eternalos/env.txt"] = b"boot_slot=b\nboot_try=3\nboot_ok=0\nok_a=1\n"
    seen = []
    for _ in range(5):
        ev = Sim(c).run_script(script)
        seen.append(ev["bootargs"].split("eternalos.slot=")[1][0] if ev else None)
    want("update, never confirmed", seen, ["b", "b", "b", "a", "a"])
    want("bad flag after the fallback", c.env().get("bad_b"), "1")
    c.esp["eternalos/env.txt"] = b"boot_slot=b\nboot_try=3\nboot_ok=1\nok_b=1\n"
    want("confirmed b stays", [boot(c.esp["eternalos/env.txt"], script=script)[0] for _ in range(3)], ["b", "b", "b"])
    want("empty b falls back to a", boot(b"boot_slot=b\nboot_try=3\nboot_ok=0\n", b=False, script=script)[0], "a")
    # hang/panic recovery: the same words as the bench one-shot (boot-rocknix.cmd); the initramfs arms /dev/watchdog0 on eternalos.wdt=1, systemd takes it over
    args = (Sim(Card(boot_a=boot_piece("a"), boot_b=boot_piece("b"))).run_script(script) or {}).get("bootargs", "").split()
    for w in ("eternalos.wdt=1", "watchdog.handle_boot_enabled=0", "panic=5"):
        if w not in args:
            fails.append(f"kernel arguments lack {w} (a hung or panicked card would sit until the user holds power)")
    if fails:
        print("\n".join("boot.scr: " + f for f in fails)); return 1
    print("boot.scr slot logic ok (fresh, update + fallback, confirm, corrupt/missing/empty-slot), watchdog kernel arguments present"); return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]) if len(sys.argv) == 2 else print(__doc__) or 2)
