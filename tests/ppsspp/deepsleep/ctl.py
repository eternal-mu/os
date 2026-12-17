"""One line to a unix socket, the answer printed:  ctl.py SOCKET 'status'   (the PPSSPP control line) or  ctl.py SOCKET '{"cmd":"harness.status"}' (the stand-in sysbridge)."""
import socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(float(sys.argv[3]) if len(sys.argv) > 3 else 40); s.connect(sys.argv[1]); s.sendall((sys.argv[2] + "\n").encode())
buf = b""
while not buf.endswith(b"\n"):
    d = s.recv(65536)
    if not d: break
    buf += d
print(buf.decode().strip())
