#!/usr/bin/env python3
"""In the guest: is the Fold transition logo on one sway output? usage: logostat.py OUTPUT -> "OUTPUT logo|other <void fraction> <non-void-lit pixels>".
The logo screen is the splash void colour (12,12,18) nearly everywhere plus the violet panels or bottom highlight; an emulator frame is never that (black is
(0,0,0), menus are colourful), and a faded-in system has little void. Runs as root (eternalos-ctl wraps grim for the session)."""
import subprocess, sys
out = sys.argv[1]
d = subprocess.run(["eternalos-ctl", "grim", "-t", "ppm", "-o", out, "-"], capture_output=True).stdout
if not d.startswith(b"P6"):
    print(f"{out} none 0 0"); sys.exit(0)
parts = d.split(None, 4); w, h = int(parts[1]), int(parts[2]); px = d[len(d) - w * h * 3:]
void = lit = n = 0
for i in range(0, len(px), 3 * 5):
    r, g, b = px[i], px[i + 1], px[i + 2]; n += 1
    if abs(r - 12) <= 6 and abs(g - 12) <= 6 and abs(b - 18) <= 6: void += 1
    elif b > 70 and b > g + 32 and b > r + 15: lit += 1
f = void / max(n, 1)
print(f"{out} {'logo' if f > 0.85 and lit > 8 else 'other'} {f:.3f} {lit}")
