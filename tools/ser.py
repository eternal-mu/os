#!/usr/bin/env python3
"""Run shell commands in the guest over the serial unix socket (root has no password). usage: ser.py <sock> '<cmd>'"""
import socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(0.5)
def rd(t):
    out = b''; end = time.time() + t
    while time.time() < end:
        try: out += s.recv(65536)
        except socket.timeout: pass
    return out.decode(errors='replace')
s.send(b'\n'); b = rd(1)
if 'login:' in b: s.send(b'root\n'); rd(2)
s.send(b'\n'); rd(1)
s.send((sys.argv[2] + '; echo __DONE__\n').encode())
o = ''
for _ in range(int(sys.argv[3]) if len(sys.argv) > 3 else 20):
    o += rd(1)
    if '__DONE__' in o.split(sys.argv[2])[-1]: break
print(o)
