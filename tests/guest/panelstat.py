#!/usr/bin/env python3
"""In the guest: fraction of non-black pixels on one sway output (grim ppm, no files kept). usage: panelstat.py OUTPUT [X Y W H]  -> "OUTPUT <fraction> <distinct colours> <region checksum>" (the checksum covers the region only) """
import subprocess, sys
out = sys.argv[1]
d = subprocess.run(["eternalos-ctl", "grim", "-t", "ppm", "-o", out, "-"], capture_output=True).stdout
if not d.startswith(b"P6"): sys.exit(f"{out} no image")
parts = d.split(None, 4); w, h = int(parts[1]), int(parts[2]); px = parts[4] if len(parts) > 4 else b""
px = d[len(d) - w * h * 3:]
nb = 0; seen = set()
for i in range(0, len(px), 3 * 7):                    # sample every 7th pixel
    r, g, b = px[i], px[i + 1], px[i + 2]
    if r > 24 or g > 24 or b > 24: nb += 1
    seen.add((r >> 4, g >> 4, b >> 4))
n = len(range(0, len(px), 21))
reg = 0
if len(sys.argv) > 5:
    x0, y0, rw, rh = map(int, sys.argv[2:6])
    for y in range(y0, min(h, y0 + rh)): reg = (reg * 31 + sum(px[(y * w + x0) * 3:(y * w + min(w, x0 + rw)) * 3])) % 1000000007
print(f"{out} {nb / n:.3f} {len(seen)} {reg}")
