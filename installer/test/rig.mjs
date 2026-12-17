// A transport that talks to the real device-side service (usbbridge/rig.py) over a pipe: same bytes as USB, no USB.
import { spawn } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const RIG = path.join(path.dirname(fileURLToPath(import.meta.url)), '../../usbbridge/rig.py');

export class PipeTransport {
  constructor(roots, { maxChunk, profile, manageUrls } = {}) {
    this.p = spawn('python3', ['-I', RIG, ...roots], { env: { ...process.env, ...(maxChunk ? { RIG_MAX_CHUNK: String(maxChunk) } : {}), ...(profile ? { RIG_PROFILE: profile } : {}), ...(manageUrls ? { RIG_MANAGE_URLS: JSON.stringify(manageUrls) } : {}) }, stdio: ['pipe', 'pipe', 'inherit'] });
    this.buf = Buffer.alloc(0); this.waiters = []; this.frames = [];
    this.p.stdout.on('data', (d) => { this.buf = Buffer.concat([this.buf, d]); this.pump(); });
  }
  pump() {
    for (;;) {
      if (this.buf.length < 4) return;
      const n = this.buf.readUInt32LE(0); if (this.buf.length < 4 + n) return;
      const f = new Uint8Array(this.buf.subarray(4, 4 + n)); this.buf = this.buf.subarray(4 + n);
      const w = this.waiters.shift(); w ? w(f) : this.frames.push(f);
    }
  }
  async send(bytes) { const h = Buffer.alloc(4); h.writeUInt32LE(bytes.length); this.p.stdin.write(Buffer.concat([h, Buffer.from(bytes)])); }
  recv() { return this.frames.length ? Promise.resolve(this.frames.shift()) : new Promise((r) => this.waiters.push(r)); }
  async disconnect() { await this.send(new TextEncoder().encode('\xffDISCONNECT')); await this.recv(); } // the cable pulled: open uploads end, staging files stay
  close() { this.p.stdin.end(); }
}
