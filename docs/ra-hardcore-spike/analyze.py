import sys,subprocess,numpy as np
# prints time (s since RA launch) of first non-black frame, and of each large change (>thresh) after it
tag=sys.argv[1]; H=__import__('os').path.expanduser('~/spike-ra')
t=dict(kv.split('=') for kv in open(f'{H}/logs/{tag}.times').read().split())
off=float(t['ra_start'])-float(t['ffmpeg_start'])
w,h=64,96
raw=subprocess.run(['ffmpeg','-loglevel','error','-i',f'{H}/vid/{tag}.mp4','-vf',f'fps=20,scale={w}:{h},format=gray','-f','rawvideo','-'],capture_output=True).stdout
a=np.frombuffer(raw,np.uint8).reshape(-1,h,w).astype(float)
m=a.mean((1,2)); 
nb=[i for i,x in enumerate(m) if x>3]
print(f'frames={len(a)} ra_offset={off:.2f}s')
if nb: print(f'first non-black frame at {nb[0]/20-off:.2f}s after RA launch')
# black gaps after first non-black
if nb:
    bl=[i for i in range(nb[0],len(m)) if m[i]<=3]
    print('black frames after first content:',len(bl), ('ranges '+str([(round(bl[0]/20-off,2),round(bl[-1]/20-off,2))]) if bl else ''))
d=np.abs(np.diff(a,axis=0)).mean((1,2))
ch=[(round((i+1)/20-off,2),round(x,1)) for i,x in enumerate(d) if x>4]
print('big changes (t,delta):',ch[:25])
if len(sys.argv)>3:
    rv,rt=sys.argv[2],sys.argv[3]
    ref=np.frombuffer(subprocess.run(['ffmpeg','-loglevel','error','-ss',rt,'-i',f'{H}/vid/{rv}.mp4','-frames:v','1','-vf',f'scale={w}:{h},format=gray','-f','rawvideo','-'],capture_output=True).stdout,np.uint8).reshape(h,w).astype(float)
    dd=np.abs(a[:,10:,:]-ref[10:,:]).mean((1,2))
    ok=[k for k,x in enumerate(dd) if x<2.0 and a[k].mean()>3 and a[k].mean()<60]
    print('ref mean %.1f'%ref.mean(), 'first frame matching reference app screen:', f'{ok[0]/20-off:.2f}s after RA launch' if ok else 'none')
