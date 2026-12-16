#!/usr/bin/env python3
"""Watch a booting VM from the host over QMP screendump (both heads). Records the first time each head shows the splash background
and keeps the frames at given times. usage: splashwatch.py <qmp.sock> <outdir> <t0 epoch|-> [seconds=40] [save_at,...]
t0 '-' = the moment this starts. Prints 'head N first-splash-pixel T' / 'head N first-nonbg T' lines, T seconds since t0.
Splash background = 0B0814 (tools/splash_render.py); 'first splash pixel' = >90% of a 640x480 frame is that colour or the mark."""
import os, sys, time
sys.path.insert(0, os.path.dirname(__file__)); from qmp import Q
sock, out, t0s = sys.argv[1:4]; dur = float(sys.argv[4]) if len(sys.argv) > 4 else 40
at = [float(x) for x in sys.argv[5].split(',')] if len(sys.argv) > 5 else []
t0 = time.time() if t0s == '-' else float(t0s); os.makedirs(out, exist_ok=True); q = Q(sock)
BG = bytes((0x0B, 0x08, 0x14)); first = {}; last_bg = {}; saved = set(); i = 0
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
        body = d[d.index(b'255\n') + 4:]; n = len(body) // 3
        bgpx = sum(1 for k in range(0, len(body) - 2, 3 * 97) if body[k:k + 3] == BG); tot = len(range(0, len(body) - 2, 3 * 97))
        nonblack = any(body[k] or body[k + 1] or body[k + 2] for k in range(0, len(body) - 2, 3 * 97))
        if h == 0 and t > 5: print(f'series {t:.2f} {bgpx / tot:.3f}', flush=True)
        if 'bg%d' % h not in first and bgpx / tot > .5: first['bg%d' % h] = t; print(f'head {h} first-splash-pixel {t:.2f}', flush=True)
        if 'nb%d' % h not in first and nonblack: first['nb%d' % h] = t; print(f'head {h} first-nonblack {t:.2f}', flush=True)
        for a in at:
            if t >= a and (a, h) not in saved:
                saved.add((a, h)); open(f'{out}/t{a:g}-head{h}.ppm', 'wb').write(d)
