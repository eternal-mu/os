// ds-os installer wire protocol, host side. Spec: installer/PROTOCOL.md. The loader (installer/loader/eternalos-loader.c)
// is the other half. No browser or Node APIs here except Uint8Array/DataView/BigInt, so the page and the tests run the
// same module.

export const MAGIC = 0x31495344; // "DSI1" little endian
export const HEADER = 16;
export const VERSION = 1;
export const CMD = { HELLO: 1, BEGIN: 2, CHUNK: 3, END_ENTRY: 4, DONE: 5, ABORT: 6 };
export const REPLY_OK = 0x80; // reply cmd = request cmd | 0x80
export const REPLY_ERR = 0xff;
export const ERR = {
  BAD_MAGIC: 1, BAD_CRC: 2, BAD_STATE: 3, TOO_BIG: 4, IO: 5, BAD_PATH: 6, GAP: 7, VERIFY: 8, UNSUPPORTED: 9,
};
export const KIND = { RAW: 1, FILE: 2 };
export const DONE_REBOOT = 1;
export const ALIGN = 512; // a message whose size is a multiple of this gets one pad byte so it ends in a short packet

export class ProtocolError extends Error {
  constructor(code, aux, message) {
    super(message); this.name = 'ProtocolError'; this.code = code; this.aux = aux;
  }
}

// ---- CRC32 (IEEE, same as zlib) ----
const TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; }
  return t;
})();
export function crc32(data, crc = 0) {
  let c = ~crc >>> 0;
  for (let i = 0; i < data.length; i++) c = TABLE[(c ^ data[i]) & 0xff] ^ (c >>> 8);
  return ~c >>> 0;
}

// ---- framing ----
export function encode(cmd, seq, payload = new Uint8Array(0)) {
  const total = HEADER + payload.length;
  const pad = total % ALIGN === 0 ? 1 : 0;
  const out = new Uint8Array(total + pad);
  const v = new DataView(out.buffer);
  v.setUint32(0, MAGIC, true); out[4] = cmd; out[5] = 0; v.setUint16(6, seq & 0xffff, true);
  v.setUint32(8, payload.length, true); v.setUint32(12, payload.length ? crc32(payload) : 0, true);
  out.set(payload, HEADER);
  return out;
}

/** Parse one message. Throws ProtocolError(BAD_MAGIC/BAD_CRC) on a damaged one. */
export function decode(msg) {
  if (msg.length < HEADER) throw new ProtocolError(ERR.BAD_MAGIC, 0, 'short message');
  const v = new DataView(msg.buffer, msg.byteOffset, msg.byteLength);
  if (v.getUint32(0, true) !== MAGIC) throw new ProtocolError(ERR.BAD_MAGIC, 0, 'bad magic');
  const len = v.getUint32(8, true);
  if (HEADER + len > msg.length) throw new ProtocolError(ERR.BAD_MAGIC, 0, 'truncated message');
  const payload = msg.subarray(HEADER, HEADER + len);
  if ((len ? crc32(payload) : 0) !== v.getUint32(12, true)) throw new ProtocolError(ERR.BAD_CRC, 0, 'bad payload crc');
  return { cmd: msg[4], seq: v.getUint16(6, true), payload };
}

const te = new TextEncoder();
export function encodePlan(entries) {
  const parts = entries.map((e) => te.encode(e.path || ''));
  let n = 4; for (const p of parts) n += 24 + p.length;
  const out = new Uint8Array(n); const v = new DataView(out.buffer);
  v.setUint32(0, entries.length, true);
  let o = 4;
  entries.forEach((e, i) => {
    out[o] = e.kind; out[o + 1] = 0; v.setUint16(o + 2, parts[i].length, true);
    v.setBigUint64(o + 4, BigInt(e.size), true); v.setBigUint64(o + 12, BigInt(e.offset || 0), true);
    v.setUint32(o + 20, e.crc >>> 0, true);
    out.set(parts[i], o + 24); o += 24 + parts[i].length;
  });
  return out;
}

function parseError(payload) {
  const v = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  const msg = new TextDecoder().decode(payload.subarray(8));
  return new ProtocolError(v.getUint32(0, true), v.getUint32(4, true), msg);
}

/** A blob-like source: anything with .size and .slice(a, b).arrayBuffer() (Blob, File, or the page's RemoteBlob). */
export async function crcOfBlob(blob, onProgress, step = 4 << 20) {
  let c = 0;
  for (let o = 0; o < blob.size; o += step) {
    c = crc32(new Uint8Array(await blob.slice(o, Math.min(o + step, blob.size)).arrayBuffer()), c);
    onProgress?.(Math.min(o + step, blob.size));
  }
  return c;
}

/**
 * Talks to the loader over a transport: { send(Uint8Array): Promise, recv(): Promise<Uint8Array> }, one call per
 * USB transfer. All state that matters lives in the loader (committed byte counts), so a new client can resume.
 */
export class InstallerClient {
  constructor(transport, { retries = 5, onEvent = () => {} } = {}) {
    this.t = transport; this.seq = 0; this.retries = retries; this.onEvent = onEvent;
    this.maxChunk = 0; this.stats = { chunksSent: 0, retries: 0, bytesSent: 0 };
  }

  async request(cmd, payload) {
    const seq = ++this.seq;
    await this.t.send(encode(cmd, seq, payload));
    for (;;) {
      const r = decode(await this.t.recv());
      if (r.seq !== seq) continue; // a stale reply from an earlier timed-out request
      if (r.cmd === REPLY_ERR) throw parseError(r.payload);
      if (r.cmd !== (cmd | REPLY_OK)) throw new ProtocolError(ERR.BAD_STATE, 0, `unexpected reply ${r.cmd}`);
      return r.payload;
    }
  }

  async hello() {
    const p = await this.request(CMD.HELLO);
    const v = new DataView(p.buffer, p.byteOffset, p.byteLength);
    const info = { version: v.getUint32(0, true), maxChunk: v.getUint32(4, true), targetBytes: v.getBigUint64(8, true), filesFreeBytes: v.getBigUint64(16, true) };
    if (info.version !== VERSION) throw new ProtocolError(ERR.UNSUPPORTED, info.version, `loader speaks protocol ${info.version}, page speaks ${VERSION}`);
    this.maxChunk = info.maxChunk; this.info = info;
    return info;
  }

  /** Declare the plan; returns [{committed, complete}] per entry (all zero on a fresh loader, the resume point otherwise). */
  async begin(entries) {
    const p = await this.request(CMD.BEGIN, encodePlan(entries));
    const v = new DataView(p.buffer, p.byteOffset, p.byteLength);
    const n = v.getUint32(0, true); const out = [];
    for (let i = 0; i < n; i++) out.push({ committed: Number(v.getBigUint64(4 + i * 16, true)), complete: v.getUint8(12 + i * 16) === 1 });
    return out;
  }

  /** One chunk, retried when the loader says the payload arrived damaged. Returns the loader's committed byte count. */
  async chunk(index, offset, data) {
    const payload = new Uint8Array(12 + data.length); const v = new DataView(payload.buffer);
    v.setUint32(0, index, true); v.setBigUint64(4, BigInt(offset), true); payload.set(data, 12);
    for (let attempt = 0; ; attempt++) {
      try {
        const r = await this.request(CMD.CHUNK, payload);
        this.stats.chunksSent++; this.stats.bytesSent += data.length;
        return Number(new DataView(r.buffer, r.byteOffset, r.byteLength).getBigUint64(0, true));
      } catch (e) {
        if (e instanceof ProtocolError && e.code === ERR.GAP) throw e;
        if (attempt >= this.retries) throw e;
        this.stats.retries++; this.onEvent({ type: 'retry', index, offset, attempt, error: e.message });
      }
    }
  }

  async endEntry(index) {
    const p = new Uint8Array(4); new DataView(p.buffer).setUint32(0, index, true);
    await this.request(CMD.END_ENTRY, p);
  }

  async done({ reboot = false } = {}) {
    const p = new Uint8Array(4); new DataView(p.buffer).setUint32(0, reboot ? DONE_REBOOT : 0, true);
    await this.request(CMD.DONE, p);
  }

  async abort() { await this.request(CMD.ABORT); }

  /**
   * Whole install. entries: [{kind, path, size, offset?, crc?, blob}]. Skips what the loader already holds.
   * opts.onProgress({sent, total, entry}); opts.stopAfterChunks aborts abruptly (tests: a pulled cable).
   */
  async install(entries, opts = {}) {
    for (const e of entries) if (e.crc === undefined) e.crc = await crcOfBlob(e.blob, (n) => opts.onProgress?.({ phase: 'checksum', entry: e, sent: n, total: e.size }));
    await this.hello();
    const state = await this.begin(entries);
    const total = entries.reduce((a, e) => a + e.size, 0);
    let chunks = 0, before = 0; // before = bytes of the entries ahead of the current one
    for (let i = 0; i < entries.length; i++) {
      const e = entries[i]; let off = state[i].committed;
      if (!state[i].complete) {
        for (; off < e.size; ) {
          const end = Math.min(off + this.maxChunk, e.size);
          const data = new Uint8Array(await e.blob.slice(off, end).arrayBuffer());
          const committed = await this.chunk(i, off, data);
          off = committed; // the loader's count is authoritative
          opts.onProgress?.({ phase: 'send', entry: e, sent: before + off, total });
          if (opts.stopAfterChunks && ++chunks >= opts.stopAfterChunks) throw new ProtocolError(ERR.IO, 0, 'stopped (test)');
        }
        await this.endEntry(i);
      }
      before += e.size;
    }
    await this.done({ reboot: opts.reboot });
    return { chunksSent: this.stats.chunksSent, retries: this.stats.retries, resumedBytes: state.reduce((a, s) => a + s.committed, 0), total };
  }
}
