# Feed zeros to a U-Boot fastboot gadget stuck mid-"download:" until it answers (host-side USB only, no storage writes).
import fcntl, os, ctypes, sys, time
dev=sys.argv[1]; fd=os.open(dev, os.O_RDWR)
class BT(ctypes.Structure): _fields_=[('ep',ctypes.c_uint),('len',ctypes.c_uint),('timeout',ctypes.c_uint),('data',ctypes.c_void_p)]
BULK=0xC0185502
fcntl.ioctl(fd,0x8004550F,ctypes.c_uint(0))
def xfer(ep,buf,n,to):
    bt=BT(ep,n,to,ctypes.cast(buf,ctypes.c_void_p).value)
    try: return fcntl.ioctl(fd,BULK,bt)
    except OSError as e: return -e.errno
out=ctypes.create_string_buffer(16384); inb=ctypes.create_string_buffer(512)
sent=0
while sent<80*1048576:
    r=xfer(0x02,out,16384,2000)
    if r<0: print('out err',r,'after',sent); break
    sent+=r
    if sent%(256*1024)==0:
        r=xfer(0x81,inb,512,20)
        if r>0: print('reply after',sent,inb.raw[:r]); break
else: print('no reply after',sent)
r=xfer(0x81,inb,512,500); print('final in',r, inb.raw[:max(r,0)])
