#!/usr/bin/env python3
"""Headless proof of a guest launch on the patched Other (docs/spikes/other-other-menu.md, "Guest launch"): no window manager, no pointer, no keyboard.
  OTHER_BIN=<patched Other> FIRMWARE=<dir whose eternalos/system/other/mlc01 is the user's firmware> SAVEPROBE=<saveprobe.rpx from tests/other/guest/build.sh>
  SCRATCH=<scratch dir under /mnt/build, private: the firmware copy lives there, delete it after>   python3 tests/other/headless_launch_proof.py
Proves, in order: (1) a fresh store reaches the menu grid with no input (the first-run dialog is answered by the patch); (2) an installed homebrew title's tile
launches (tap tile, tap Start) and `press a` in the title returns to the menu; (3) its save counter survives the return, a menu restart and a Other restart
(the same as switching to another home and back); (4) the menu's "Link a Nintendo Network ID" prompt (it replaces the third launch of a fresh store) is
answered by taps. The firmware is copied, never modified in place; nothing here prints or keeps it."""
import os, shutil, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.join(HERE, "..", "..")
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "games"))
import headless, other  # noqa: E402

TILE, START, NEXT, LATER = (0.646, 0.455), (0.646, 0.54), (0.5, 0.87), (0.31, 0.81)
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


def start(h):
    for attempt in range(3):          # an Xvfb Vulkan present now and then aborts the first start; a second one is fine
        try:
            h.start(90); return True
        except RuntimeError as e:
            print("start failed:", e, flush=True); h.stop(False); time.sleep(2)
    return False


def in_menu(h): return lambda: (lambda s: s and s["in_menu"] and s["flips"] > 40 and s)(h.status())


def launch(h):
    """tap the first free tile, tap Start; when the title has not started the menu is either still animating (the taps are repeated) or showing its
    "Link a Nintendo Network ID" prompt: Next, then Later answer it and the title starts. -> (title_id or None, prompt answered)"""
    def started(t): return h.wait_for(lambda: (lambda s: s and not s["in_menu"] and s)(h.status()), t=t)
    prompt = False
    for rnd in range(4):
        h.ctl("tap %s %s 250" % TILE); time.sleep(3)
        h.ctl("tap %s %s 250" % START)
        st = started(20)
        if st: return st["title_id"], prompt
        h.shot(os.path.join(os.environ["SCRATCH"], "prompt%d.png" % rnd), window="GamePad View")
        prompt = True
        h.ctl("tap %s %s 250" % NEXT); time.sleep(3)
        h.ctl("tap %s %s 250" % LATER)
        st = started(20)
        if st: return st["title_id"], prompt
    return None, prompt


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
        tid, prompt = launch(h)
        check("tile_launches_the_title", tid == "00050000dcabcdef" and not prompt, title=tid, prompt=prompt)
        time.sleep(6); check("title_saved_launch_1", counter(mlc) == 1, counter=counter(mlc))
        h.shot(os.path.join(work, "title.png"), window="GamePad View")
        h.ctl("press a 300")
        st = h.wait_for(in_menu(h), t=60)
        check("quit_returns_to_the_menu", st and st["title_id"] != "00050000dcabcdef", title=(st or {}).get("title_id"))
        # (3) a second launch from the returned menu; the save carries on
        time.sleep(10)
        tid, prompt = launch(h); time.sleep(6)
        check("second_launch_keeps_the_save", tid == "00050000dcabcdef" and counter(mlc) == 2, counter=counter(mlc), prompt=prompt)
        h.ctl("press a 300"); h.wait_for(in_menu(h), t=60)
        # Other restart = the home switched away and back
        h.stop(); time.sleep(3)
        check("other_restarts", start(h)); h.wait_for(in_menu(h), t=90); time.sleep(10)
        check("no_first_run_dialog_after_restart", (h.status() or {})["first_run_dismissed"] == 0)
        # (4) the third launch of a fresh store is the NNID prompt
        tid, prompt = launch(h); time.sleep(6)
        check("nnid_prompt_answered_by_taps", prompt and tid == "00050000dcabcdef", prompt=prompt)
        check("save_survives_restart", counter(mlc) == 3, counter=counter(mlc))
        h.ctl("press a 300"); h.wait_for(in_menu(h), t=60)
    finally:
        h.close()
    bad = [n for n, ok in results if not ok]
    print("%d checks, %d failed" % (len(results), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
