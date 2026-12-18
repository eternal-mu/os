#!/usr/bin/env python3
"""Tiny QMP client. usage: qmp.py <sock> shot out.png | key <qcode>[,<qcode>..] [hold_ms] | tap x y | cmd '<json>'
   | mtap <gpu-id> <head> <fx> <fy> | ptap <gpu-id> <head> <fx> <fy>   (multitouch / pointer tap on one display head, fx,fy in 0..1 of that panel)"""
import json, socket, sys, time, subprocess, os, tempfile

class Q:
    def __init__(self, path, tries=100):
        self.s = socket.socket(socket.AF_UNIX)
        for _ in range(tries):
            try: self.s.connect(path); break
            except OSError: time.sleep(0.2)
        else: raise SystemExit('no qmp socket')
        self.f = self.s.makefile('rw'); self.f.readline(); self.events = []
        self.cmd('qmp_capabilities')
    def cmd(self, name, **args):
        self.f.write(json.dumps({'execute': name, 'arguments': args}) + '\n'); self.f.flush()
        while True:
            r = json.loads(self.f.readline())
            if 'event' in r: self.events.append(r)
            if 'return' in r or 'error' in r: return r
    def shot(self, png):
        ppm = tempfile.mktemp(suffix='.ppm', dir='/tmp')
        r = self.cmd('screendump', filename=ppm, format='ppm')
        if 'error' in r: raise SystemExit(r)
        for _ in range(50):
            if os.path.exists(ppm) and os.path.getsize(ppm) > 100: break
            time.sleep(0.1)
        subprocess.run(['convert', ppm, png], check=True); os.unlink(ppm)
    def key(self, keys, hold_ms=120):
        ev = lambda down: [{'type': 'key', 'data': {'down': down, 'key': {'type': 'qcode', 'data': k}}} for k in keys]
        self.cmd('input-send-event', events=ev(True)); time.sleep(hold_ms / 1000)
        self.cmd('input-send-event', events=ev(False))

def tap(self, x, y, w=1280, h=800, hold_ms=150):
        ax = lambda v, m: int(v * 32767 / m)
        pos = [{'type': 'abs', 'data': {'axis': 'x', 'value': ax(x, w)}}, {'type': 'abs', 'data': {'axis': 'y', 'value': ax(y, h)}}]
        self.cmd('input-send-event', events=pos); time.sleep(0.1)
        self.cmd('input-send-event', events=[{'type': 'btn', 'data': {'down': True, 'button': 'left'}}]); time.sleep(hold_ms / 1000)
        self.cmd('input-send-event', events=[{'type': 'btn', 'data': {'down': False, 'button': 'left'}}])
Q.tap = tap

def mtap(self, gpu, head, fx, fy, hold_ms=150):
    # multitouch tap (virtio-multitouch): begin, x/y data, [hold], end; all addressed to one gpu head (QMP routes by display device + head)
    ev = lambda t, a='x', v=0: {'type': 'mtt', 'data': {'type': t, 'slot': 0, 'tracking-id': -1 if t == 'end' else 1, 'axis': a, 'value': int(v * 32767)}}  # virtio forwards the id as is: end needs -1
    self.cmd('input-send-event', device=gpu, head=head, events=[ev('begin'), ev('data', 'x', fx), ev('data', 'y', fy)]); time.sleep(hold_ms / 1000)
    self.cmd('input-send-event', device=gpu, head=head, events=[ev('end')])
Q.mtap = mtap

def ptap(self, gpu, head, fx, fy, hold_ms=150):
    # absolute-pointer tap (virtio-tablet) on one gpu head (QMP routes by display device + head)
    ax = lambda a, v: {'type': 'abs', 'data': {'axis': a, 'value': int(v * 32767)}}
    self.cmd('input-send-event', device=gpu, head=head, events=[ax('x', fx), ax('y', fy)]); time.sleep(0.1)
    self.cmd('input-send-event', device=gpu, head=head, events=[{'type': 'btn', 'data': {'down': True, 'button': 'left'}}]); time.sleep(hold_ms / 1000)
    self.cmd('input-send-event', device=gpu, head=head, events=[{'type': 'btn', 'data': {'down': False, 'button': 'left'}}])
Q.ptap = ptap

if __name__ == '__main__':
    q = Q(sys.argv[1]); a = sys.argv[2:]
    if a[0] == 'shot': q.shot(a[1])
    elif a[0] == 'key': q.key(a[1].split(','), int(a[2]) if len(a) > 2 else 120)
    elif a[0] == 'tap': q.tap(int(a[1]), int(a[2]))
    elif a[0] == 'mtap': q.mtap(a[1], int(a[2]), float(a[3]), float(a[4]))
    elif a[0] == 'ptap': q.ptap(a[1], int(a[2]), float(a[3]), float(a[4]))
    elif a[0] == 'cmd': print(q.cmd(**json.loads(a[1])))
