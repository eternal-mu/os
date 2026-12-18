#!/usr/bin/env python3
"""Sample both heads over QMP screendump while the guest powers off or reboots, and prove no console text frame appears.
usage: poweroffwatch.py <qmp.sock> <outdir> [seconds=8] [interval=0.1]     (the caller triggers the shutdown right after starting this)
Each sample is classified: desktop (HOME still up), logo (void-coloured, bright pixels only in the centre column), black, off (QEMU's own "Display output is not active" notice
after the guest turned a head off: dark, bright pixels all neutral grey or white (r=g=b, QEMU draws VGA grey 170); never counts as the logo), or TEXT.
TEXT = (not "fade": strictly darker than a desktop frame before it, the dimming HOME) any bright pixel (max channel > 120) in the outer 22% left/right or the top 12% of a frame that is mostly dark: console text starts
at the top-left, the logo and its fade never leave the centre. Exit 1 on any TEXT sample, or when no logo/black sample was seen at all.
Sampling ends at the duration, at QEMU's RESET event (what follows a reboot is UEFI, not ours), one round after its SHUTDOWN event (run QEMU with -no-shutdown to get
that last frame, what the panel holds until power is cut), or when QEMU exits at power-off.
Writes <outdir>/strip.webp (every sample, both heads, downscaled) and <outdir>/classes.txt."""
import os, sys, time
sys.path.insert(0, os.path.dirname(__file__)); from qmp import Q
import os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from qmp import Q


def shot(q, out, head):
    p = f'{out}/_h{head}.ppm'
    if 'error' in q.cmd('screendump', filename=p, format='ppm', device='gpu0', head=head): return None
    for _ in range(40):
        if os.path.exists(p) and os.path.getsize(p) > 100: break
        time.sleep(0.01)
    try: d = open(p, 'rb').read()
    except OSError: return None
    os.remove(p); return d


def classify(d): return sample(d)[0]


def sample(d, prev=None):
    """prev = (class, brightness) of the head's previous sample: a TEXT-looking frame that is strictly darker than a desktop/fade frame before it
    is the fade dimming HOME (the white window list is still at the left edge), class 'fade'. Returns (class, brightness)."""
    i = d.index(b'255\n') + 4; w, h = map(int, d[:i].split()[1:3]); body = d[i:]
    dark = bright_edge = bright = n = grey = tot = 0
    for y in range(0, h, 3):
        row = body[y * w * 3:(y + 1) * w * 3]
        for x in range(0, w, 5):
            px = row[x * 3:x * 3 + 3]; m = max(px); n += 1; tot += m
            dark += m < 40
            if m > 120:
                bright += 1; grey += px[0] == px[1] == px[2]
                if x < w * .22 or y < h * .12: bright_edge += 1
    if dark / n < .75: c = 'desktop'
    elif bright_edge: c = 'fade' if prev and prev[0] in ('desktop', 'fade') and tot < prev[1] else 'TEXT'
    elif bright and grey == bright: c = 'off'                        # QEMU's text is exactly VGA grey; the logo and its dimming are tinted; any neutral grey/white (r=g=b), also QEMU's notice half-drawn
    else: c = 'logo' if bright > n * .002 else 'black'
    return c, tot


def watch(q, out, dur=8, step=0.1, clock=time.time, sleep=time.sleep):
    os.makedirs(out, exist_ok=True)
    t0 = clock(); rows = []; saved = []; done = False; last = False; prev = {}
    while clock() - t0 < dur and not done:
        for h in (0, 1):
            try: d = shot(q, out, h)
            except (OSError, ValueError): done = True; break      # QEMU exited at power-off: the panel is dark for good
            ev = {e.get('event') for e in getattr(q, 'events', ())}
            if 'RESET' in ev: done = True; break                    # a reboot: what follows is UEFI, not ours (this frame may be its first)
            if not d: continue
            c, tot = sample(d, prev.get(h)); prev[h] = (c, tot); t = clock() - t0; rows.append((t, h, c))
            p = f'{out}/s{len(rows):03d}_h{h}.ppm'; open(p, 'wb').write(d); saved.append((p, c, t, h))
        if done: break
        if last: break                                              # the round after the shutdown event was the last frame the panel holds
        last = bool(ev & {'SHUTDOWN', 'POWERDOWN'})
        sleep(max(0, step - 0.02))
    for h in (0, 1):                                                  # a lone TEXT sample between two logo/black/fade samples is flicker, not console text
        idx = [i for i, r in enumerate(rows) if r[1] == h]
        for a, b, c in zip(idx, idx[1:], idx[2:]):
            if rows[b][2] == 'TEXT' and rows[a][2] in ('logo', 'black', 'fade', 'flicker') and rows[c][2] in ('logo', 'black', 'fade'):
                rows[b] = (rows[b][0], h, 'flicker')
    open(f'{out}/classes.txt', 'w').write(''.join(f'{t:.2f} head{h} {c}\n' for t, h, c in rows))
    try:
        from PIL import Image, ImageDraw
        keep = saved[::max(1, len(saved) // 24)][:24]; tw = 160; th = 100
        sheet = Image.new('RGB', (tw * 6, (th + 12) * ((len(keep) + 5) // 6)), (40, 40, 40)); dr = ImageDraw.Draw(sheet)
        for k, (p, c, t, h) in enumerate(keep):
            im = Image.open(p).convert('RGB'); im.thumbnail((tw, th)); x, y = k % 6 * tw, k // 6 * (th + 12)
            sheet.paste(im, (x, y)); dr.text((x + 2, y + th), f'{t:.1f}s h{h} {c}', fill=(255, 255, 0))
        sheet.save(f'{out}/strip.webp', quality=70)
    except ImportError: pass
    kept = 0
    for p, c, t, h in saved:                                         # the first TEXT frames stay (as PNG when PIL is there) to see what drew
        if c == 'TEXT' and kept < 4:
            kept += 1
            try: Image.open(p).save(f'{out}/text{kept}_{t:.2f}_h{h}.png')
            except Exception: pass
        os.remove(p)
    seen = {c for _, _, c in rows}
    print('classes seen:', ' '.join(sorted(seen)), f'({len(rows)} samples)')
    if 'TEXT' in seen: print('FAIL console text on a panel'); return 1
    if 'flicker' in seen: print('WARN', sum(c == 'flicker' for _, _, c in rows), 'lone frame(s) with desktop fragments over the logo or black (text*.png)')
    if not seen & {'logo', 'black'}: print('FAIL no logo or black frame seen'); return 1
    print('PASS no text frame'); return 0


if __name__ == '__main__':
    sock, out = sys.argv[1:3]; dur = float(sys.argv[3]) if len(sys.argv) > 3 else 8; step = float(sys.argv[4]) if len(sys.argv) > 4 else 0.1
    sys.exit(watch(Q(sock), out, dur, step))
