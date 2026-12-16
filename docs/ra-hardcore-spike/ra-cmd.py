import socket,sys,time
s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.settimeout(1)
for c in sys.argv[1:]:
    s.sendto(c.encode(),('127.0.0.1',55355))
    try: r=s.recvfrom(512)[0].decode().strip()
    except Exception as e: r='(no reply)'
    print(c,'->',r,flush=True); time.sleep(0.7)
