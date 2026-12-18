#!/usr/bin/env python3
"""Watch a booting VM from the host over QMP screendump (both heads). Records the first time each head shows the splash background
and keeps the frames at given times. usage: splashwatch.py <qmp.sock> <outdir> <t0 epoch|-> [seconds=40] [save_at,...]
t0 '-' starts the timer now. Reports first splash, any all-black gaps after it, and the longest sample interval.
A gap is measured from the first blank sample to the first nonblank one. Short blanks between samples can be missed.
A sampled frame with more than MAXBLACK (default 0.5) of its pixels black (every channel < 8) after the first splash pixel is a
black sample; black for MINSECS (default 0.1 s) on one head is a "BLACK-GAP" and the script exits 1. Shorter blips (40-50 ms, a fresh
swapchain buffer scanned out before llvmpipe has drawn it) are reported but tolerated; the kernel modeset is caught by the handoff check. The splash background 0C0C12 is not black and real frames have under 25% black.
Splash background = 0C0C12 (tools/splash_render.py); 'first splash pixel' = >50% of a frame is that colour."""
import os, sys, time
sys.path.insert(0, os.path.dirname(__file__)); from qmp import Q
sock, out, t0s = sys.argv[1:4]; dur = float(sys.argv[4]) if len(sys.argv) > 4 else 40
at = [float(x) for x in sys.argv[5].split(',')] if len(sys.argv) > 5 else []
t0 = time.time() if t0s == '-' else float(t0s); os.makedirs(out, exist_ok=True); q = Q(sock)
BG = bytes((0x0C, 0x0C, 0x12)); first = {}; blank = {}; saved = set()
last = {}; interval = {}; gaps = []; run = {}; bad = set(); MINSECS = float(os.environ.get('MINSECS', .1)); MAXBLACK = float(os.environ.get('MAXBLACK', .5))
def frame(head):
    p = f'{out}/_h{head}.ppm'
    r = q.cmd('screendump', filename=p, format='ppm', device='gpu0', head=head)
    if 'error' in r: return None
    for _ in range(40):
        if os.path.exists(p) and os.path.getsize(p) > 100: break
        time.sleep(0.01)
    d = open(p, 'rb').read(); os.remove(p); return d
while time.time() - t0 < dur:
    t = time.time() - t0
    for h in (0, 1):
        d = frame(h)
        if not d: continue
        t = time.time() - t0
        if h in first:
            interval[h] = max(interval.get(h, 0), t - last[h])
        last[h] = t
        body = d[d.index(b'255\n') + 4:]
        bgpx = sum(1 for k in range(0, len(body) - 2, 3 * 97) if body[k:k + 3] == BG); tot = len(range(0, len(body) - 2, 3 * 97))
        nblack = sum(1 for k in range(0, len(body) - 2, 3 * 97) if max(body[k:k + 3]) < 8)
        nonblack = nblack / tot <= MAXBLACK
        if nonblack or h not in first: run.pop(h, None)
        else:
            run.setdefault(h, t)
            if t - run[h] == 0: print(f'head {h} black sample at {t:.3f}: {nblack / tot:.0%} black', flush=True)
            if t - run[h] >= MINSECS and h not in bad:
                bad.add(h); gaps.append((h, t, nblack / tot)); print(f'head {h} BLACK-GAP from {run[h]:.3f}: black for {t - run[h]:.3f}s', flush=True)
        if h not in first and bgpx / tot > .5:
            first[h] = t
            print(f'head {h} first-splash-pixel {t:.3f}', flush=True)
        if h in first and not nonblack and h not in blank:
            blank[h] = t
            print(f'head {h} blank at {t:.3f}', flush=True)
        if h in blank and nonblack:
            print(f'head {h} blank duration {t - blank.pop(h):.3f}', flush=True)
        for a in at:
            if t >= a and (a, h) not in saved:
                saved.add((a, h)); open(f'{out}/t{a:g}-head{h}.ppm', 'wb').write(d)

    pass
for h in first:
    print(f'head {h} longest sample interval {interval.get(h, 0):.3f}')
sys.exit(1 if gaps else 0)
