import re,sys
lines=open('u.dis').read().split('\n')
tgt=int(sys.argv[1],16); page=tgt&~0xfff; low=tgt&0xfff
for i,l in enumerate(lines):
    m=re.search(r'adrp\s+(x\d+), 0x([0-9a-f]+)',l)
    if m and int(m.group(2),16)==page:
        for j in range(i+1,min(i+6,len(lines))):
            m2=re.search(r'add\s+x\d+, '+m.group(1)+r', #0x([0-9a-f]+)',lines[j])
            if m2 and int(m2.group(1),16)==low:
                print(lines[i].split()[0].rstrip(':')); break
