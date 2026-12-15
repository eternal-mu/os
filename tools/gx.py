#!/usr/bin/env python3
"""Run a shell command in the guest over the serial socket, print its output, exit with its status.
usage: gx.py [-t SECS] <cmd>   (socket: $R/ser.sock; root shell, no echo, marker-framed so output is exact)"""
import os, re, socket, sys, time
R = os.environ.get("R", "/mnt/build/eternalos")
args = sys.argv[1:]; tmo = 60
if args[:1] == ["-t"]: tmo = float(args[1]); args = args[2:]
cmd = args[0]
s = socket.socket(socket.AF_UNIX); s.connect(R + "/ser.sock"); s.settimeout(0.3)
def rd(t):
    out = b""; end = time.time() + t
    while time.time() < end:
        try: out += s.recv(65536)
        except socket.timeout: pass
    return out.decode(errors="replace")
s.send(b"\n"); b = rd(0.8)
if "login:" in b: s.send(b"root\n"); rd(1.5)
s.send(b"\n"); rd(0.3)
s.send(b"stty -echo cols 400; bind 'set enable-bracketed-paste off' 2>/dev/null\n"); rd(0.5)
tag = "%x" % int(time.time() * 1000)
s.send(("export TERM=dumb; { %s; } 2>&1; echo \"@@E\"ND%s:$?\n" % (cmd, tag)).encode())
o = ""; end = time.time() + tmo; m = None
while time.time() < end and not m:
    o += rd(0.5); m = re.search(r"@@END%s:(\d+)" % tag, o)
if not m: sys.stdout.write(o); sys.stderr.write("gx: timeout\n"); sys.exit(124)
sys.stdout.write(o[:m.start()].replace("\r", "")); sys.exit(int(m.group(1)))
