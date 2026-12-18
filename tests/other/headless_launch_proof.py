#!/usr/bin/env python3
"""Headless proof of a guest launch on the patched Other (docs/spikes/other-other-menu.md, "Guest launch"): no window manager, no pointer, no keyboard.
  OTHER_BIN=<patched Other> FIRMWARE=<dir whose eternalos/system/other/mlc01 is the user's firmware> SAVEPROBE=<saveprobe.rpx from tests/other/guest/build.sh>
  SCRATCH=<scratch dir under /mnt/build, private: the firmware copy lives there, delete it after>   python3 tests/other/headless_launch_proof.py
Proves, in order: (1) a fresh store reaches the menu grid with no input (the first-run dialog is answered by the patch); (2) an installed homebrew title's tile
launches (tap tile, tap Start) and `press a` in the title returns to the menu; (3) its save counter survives the return, a menu restart and a Other restart
(the same as switching to another home and back); (4) the menu's "Link a Nintendo Network ID" prompt never shows: five launches over a restart, no tap
except the tile and Start (patch 0010 sets the menu's launch counter before each menu boot; status `menu_seeded`). SAVEPROBE may be the .rpx or the
.wuhb build (tests/other/guest/build.sh writes both): an .wuhb is unpacked by games/other.py and must show and launch the same way.
The firmware is copied, never modified in place; nothing here prints or keeps it."""
import os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, HERE); sys.path.insert(0, os.path.abspath(ROOT))
import headless  # noqa: E402
from games import other  # noqa: E402

TILE, START = (0.646, 0.455), (0.646, 0.54)
GID, TID_DIR = "abcdef0123456789", "00050000/dcabcdef"
results = []


def check(name, ok, **kw):
    results.append((name, bool(ok)))
    print(("ok   " if ok else "FAIL ") + name + ("  " + str(kw) if kw else ""), flush=True)
    return ok


def counter(mlc):
    try:
        with open(os.path.join(mlc, "usr/save", TID_DIR, "user/common/counter.txt")) as f: return int(f.read().strip() or 0)
    except (OSError, ValueError): return 0


BARISTA = "usr/save/00050010/10040100/user/80000001/BaristaAccountSaveFile.dat"      # the menu's own account save; byte 9635 counts its launches (patch 0010)


def barista(mlc):
    try:
        with open(os.path.join(mlc, BARISTA), "rb") as f:
            f.seek(9635); return f.read(1)[0]
    except (OSError, IndexError): return None


def start(h):
    for attempt in range(3):          # an Xvfb Vulkan present now and then aborts the first start; a second one is fine
        try:
            h.start(90); return True
        except RuntimeError as e:
            print("start failed:", e, flush=True); h.stop(False); time.sleep(2)
    return False


def in_menu(h): return lambda: (lambda s: s and s["in_menu"] and s["flips"] > 40 and s)(h.status())


def launch(h):
    """tap the first free tile, tap Start; the menu may still be animating (the taps are repeated). -> (title_id or None, rounds it took). A prompt in the way
    is NOT answered: the title never starts and the caller's check fails (screenshot prompt<n>.png)."""
    def started(t): return h.wait_for(lambda: (lambda s: s and not s["in_menu"] and s["title_id"].strip("0") and s)(h.status()), t=t)   # the id is 0 for a moment while it loads
    for rnd in range(4):
        h.ctl("tap %s %s 250" % TILE); time.sleep(3)
        h.ctl("tap %s %s 250" % START)
        st = started(20)
        if st: return st["title_id"], rnd
        h.shot(os.path.join(os.environ["SCRATCH"], "notstarted%d.png" % rnd), window="GamePad View")
    return None, 4


def main():
    binary, fw, probe, scratch = (os.environ[k] for k in ("OTHER_BIN", "FIRMWARE", "SAVEPROBE", "SCRATCH"))
    store = os.path.join(scratch, "store")
    for p in (store,):
        if os.path.isdir(p): subprocess.run(["find", p, "-mindepth", "1", "-delete"], check=True)
    os.makedirs(store, exist_ok=True)
    shutil.copytree(os.path.join(fw, "eternalos"), os.path.join(store, "eternalos"), symlinks=True, dirs_exist_ok=True)
    mlc = os.path.join(store, "eternalos/system/other/mlc01")
    rec = other.install(mlc, probe, GID, "Save Probe")
    check("installed_as_a_title", rec["title_id"].lower() == "00050000dcabcdef", id=rec["title_id"])
    work = os.path.join(scratch, "run"); os.makedirs(work, exist_ok=True)
    h = headless.Home(binary, store, work, settings=headless.two_windows)
    try:
        # (1) first run, no input
        if not check("other_starts_headless", start(h)): return 1
        st = h.wait_for(lambda: (lambda s: s and s["first_run_dismissed"] >= 1 and s)(h.status()), t=90)
        h.wait_for(in_menu(h), t=30)
        check("first_run_dialog_needs_no_input", st and st["first_run_dismissed"] >= 1 and st["pad_events"] == 0, pad_events=(st or {}).get("pad_events"))
        time.sleep(10)
        # (2) launch the tile, quit back to the menu
        tid, rnd = launch(h)
        check("tile_launches_the_title", tid == "00050000dcabcdef", title=tid, rounds=rnd)
        time.sleep(6); check("title_saved_launch_1", counter(mlc) == 1, counter=counter(mlc))
        h.shot(os.path.join(work, "title.png"), window="GamePad View")
        h.ctl("press a 300")
        st = h.wait_for(in_menu(h), t=60)
        check("quit_returns_to_the_menu", st and st["title_id"] != "00050000dcabcdef", title=(st or {}).get("title_id"))
        # (3) the next launches from the returned menu (in-process menu reboots); the save carries on and no prompt replaces a launch
        time.sleep(10)
        tid, rnd = launch(h); time.sleep(6)
        check("second_launch_keeps_the_save", tid == "00050000dcabcdef" and counter(mlc) == 2, counter=counter(mlc), rounds=rnd, title=tid)
        h.ctl("press a 300"); h.wait_for(in_menu(h), t=60); time.sleep(10)
        tid, rnd = launch(h); time.sleep(6)
        check("third_launch_has_no_account_prompt", tid == "00050000dcabcdef" and counter(mlc) == 3, counter=counter(mlc), rounds=rnd, title=tid)
        seeded = (h.status() or {}).get("menu_seeded", 0)
        check("menu_counter_was_seeded_before_a_menu_boot", seeded >= 1, menu_seeded=seeded)
        h.ctl("press a 300"); h.wait_for(in_menu(h), t=60)
        # Other restart = the home switched away and back
        h.stop(); time.sleep(3)
        check("other_restarts", start(h)); h.wait_for(in_menu(h), t=90); time.sleep(10)
        check("no_first_run_dialog_after_restart", (h.status() or {})["first_run_dismissed"] == 0)
        for n in (4, 5):
            tid, rnd = launch(h); time.sleep(6)
            check("launch_%d_after_restart_has_no_account_prompt" % n, tid == "00050000dcabcdef" and counter(mlc) == n, counter=counter(mlc), rounds=rnd, title=tid)
            h.ctl("press a 300"); h.wait_for(in_menu(h), t=60); time.sleep(10)
        check("save_survives_restart", counter(mlc) == 5, counter=counter(mlc))
        check("menu_counter_stays_at_asked", barista(mlc) == 3, barista=barista(mlc))
    finally:
        h.close()
    bad = [n for n, ok in results if not ok]
    print("%d checks, %d failed" % (len(results), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
