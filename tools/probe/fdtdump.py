import struct,sys
d=open(sys.argv[1],'rb').read()
magic,tot,offs,offstr,_,ver,_,_,szstr,szs=struct.unpack('>10I',d[:40])
def cs(o):
    e=d.index(b'\0',o); return d[o:e].decode()
p=offs; depth=0; out=[]
def fmt(v):
    if len(v)>=1 and v[-1]==0 and all(32<=c<127 or c==0 for c in v) and len(v)>1: return '"'+v.rstrip(b'\0').replace(b'\0',b'","').decode()+'"'
    if len(v)%4==0 and len(v)<=64: return '<'+' '.join(hex(x) for x in struct.unpack('>%dI'%(len(v)//4),v))+'>'
    return '[%d bytes]'%len(v)
while True:
    t=struct.unpack('>I',d[p:p+4])[0]; p+=4
    if t==1:
        n=cs(p); p=(p+len(n)+1+3)&~3; out.append('  '*depth+n+' {'); depth+=1
    elif t==2: depth-=1; out.append('  '*depth+'}')
    elif t==3:
        l,no=struct.unpack('>II',d[p:p+8]); p+=8; v=d[p:p+l]; p=(p+l+3)&~3
        out.append('  '*depth+cs(offstr+no)+' = '+fmt(v))
    elif t==4: pass
    elif t==9: break
print('\n'.join(out))
