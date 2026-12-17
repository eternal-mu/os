# builds a minimal homebrew PBP (PARAM.SFO + DATA.PSP = plain PRX/ELF) for the XMB's Game list
import struct, sys
src, out, title = sys.argv[1:4]
def sfo(items):
    keys=b''; data=b''; ents=b''
    for k,v in items:
        ko=len(keys); keys+=k.encode()+b'\0'
        if isinstance(v,int):
            b=struct.pack('<I',v); fmt=0x0404; ln=4; mx=4
        else:
            b=v.encode()+b'\0'; fmt=0x0204; ln=len(b); mx=(ln+3)&~3
            b=b.ljust(mx,b'\0')
        ents+=struct.pack('<HHIII',ko,fmt,ln,mx,len(data)); data+=b
    ks=20+len(items)*16
    ds=(ks+len(keys)+3)&~3
    return struct.pack('<4sIIII',b'\0PSF',0x101,ks,ds,len(items))+ents+keys.ljust(ds-ks,b'\0')+data
items=sorted([('BOOTABLE',1),('CATEGORY','MG'),('DISC_ID','HBSPIKE01'),('DISC_VERSION','1.00'),('REGION',32768),('PARENTAL_LEVEL',1),('PSP_SYSTEM_VER','1.00'),('TITLE',title)])
s=sfo(items); d=open(src,'rb').read()
hdr=40; offs=[hdr,hdr+len(s)]; 
o=hdr+len(s); offs=[hdr,o,o,o,o,o,o,o+0]
offs=[hdr]+[hdr+len(s)]*6+[hdr+len(s)]
# offsets: SFO, ICON0, ICON1, PIC0, PIC1, SND0, DATA.PSP, DATA.PSAR
offs=[hdr,hdr+len(s),hdr+len(s),hdr+len(s),hdr+len(s),hdr+len(s),hdr+len(s),hdr+len(s)+len(d)]
open(out,'wb').write(b'\0PBP'+struct.pack('<I',0x10000)+b''.join(struct.pack('<I',x) for x in offs)+s+d)
