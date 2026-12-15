#!/usr/bin/env python3
"""Wait on the guest serial socket for the first HOME frame (firstframe probe line 'FF <uptime> <n>' with 1500<n<6500).
usage: boottime.py <ser.sock> <t0 epoch> [timeout]  -> prints seconds from t0 to that line"""
import socket, sys, time, re
sock, t0 = sys.argv[1], float(sys.argv[2]); to = float(sys.argv[3]) if len(sys.argv) > 3 else 120
s = socket.socket(socket.AF_UNIX)
for _ in range(100):
    try: s.connect(sock); break
    except OSError: time.sleep(0.1)
s.settimeout(0.2); buf = b''; end = t0 + to
while time.time() < end:
    try: buf += s.recv(65536)
    except socket.timeout: continue
    for m in re.finditer(rb'FF (\d+\.\d+) (\d+)', buf):
        if 1500 < int(m.group(2)) < 6500:
            print(f'{time.time() - t0:.2f} {m.group(1).decode()}'); sys.exit(0)
    buf = buf[-200:]
sys.exit('no HOME frame seen')
