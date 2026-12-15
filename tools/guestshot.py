#!/usr/bin/env python3
"""Screenshot the guest's cage output with grim and pull it over the serial socket. usage: guestshot.py <ser.sock> out.png"""
import socket, sys, time, base64, re
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.settimeout(0.5)
def rd(t, until=None):
    out = b''; end = time.time() + t
    while time.time() < end:
        try: out += s.recv(1 << 20)
        except socket.timeout: pass
        if until and until in out: break
    return out
s.send(b'\n'); b = rd(1)
if b'login:' in b: s.send(b'root\n'); rd(2)
s.send(b'\n'); rd(1)
for attempt in range(4):
    s.send(b'runuser -u kiosk -- env XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 grim -l 3 /tmp/s.png; echo ===S; base64 -w 100 /tmp/s.png; echo ===E\n')
    o = rd(60, b'\n===E\r')
    body = o.split(b'===S\r\n')[-1].split(b'===E')[0].replace(b'\r', b'')
    try: data = base64.b64decode(b''.join(re.findall(rb'^[A-Za-z0-9+/=]+$', body, re.M)))
    except Exception: data = b''
    if data.endswith(b'IEND\xaeB`\x82'):
        open(sys.argv[2], 'wb').write(data); sys.exit(0)
    rd(2)
sys.exit('screenshot transfer failed')
