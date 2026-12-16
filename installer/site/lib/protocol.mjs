// EternalOS USB bridge wire protocol (v2), host side. Spec: installer/PROTOCOL.md. The installer loader
// (installer/loader/eternalos-loader.c) and the running OS (usbbridge/) are the other half. No browser or Node APIs here except Uint8Array/DataView/BigInt, so the page and the tests run the
// same module.

export const MAGIC = 0x31495344; // "DSI1" little endian
export const HEADER = 16;
export const VERSION = 2;
export const CMD = {
  HELLO: 1, BEGIN: 2, CHUNK: 3, END_ENTRY: 4, DONE: 5, ABORT: 6,
  INFO: 0x10, LIST: 0x11, STAT: 0x12, GET: 0x13, PUT_BEGIN: 0x14, PUT_CHUNK: 0x15, PUT_END: 0x16, DELETE: 0x17, FREE: 0x18, SAVES: 0x19, HOMES: 0x1A, MUSIC: 0x1B, CRASHES: 0x1C, LOGS: 0x1D, CRASH_SEND: 0x1E, THEMES: 0x1F, AUTH_BEGIN: 0x20, AUTH: 0x21, STORAGE: 0x22, CLASSIC: 0x23,
};
export const MODE = { INSTALL: 1, RUNNING: 2 };
export const CAP = { INSTALL: 1, FILES: 2 };
export const ROOTS = ['games', 'saves', 'states', 'screenshots', 'reports'];
export const REPLY_OK = 0x80; // reply cmd = request cmd | 0x80
export const REPLY_ERR = 0xff;
export const ERR = {
  BAD_MAGIC: 1, BAD_CRC: 2, BAD_STATE: 3, TOO_BIG: 4, IO: 5, BAD_PATH: 6, GAP: 7, VERIFY: 8, UNSUPPORTED: 9,
  NOT_FOUND: 10, EXISTS: 11, IS_DIR: 12, BAD_ROOT: 13, READONLY: 14, NO_SPACE: 15, BAD_REQUEST: 16, GAME_REFUSED: 17,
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
  const code = v.getUint32(0, true);
  if (code === ERR.GAME_REFUSED) { // the message is JSON {reason, message}: see PROTOCOL.md "Game checks"
    try {
      const o = JSON.parse(msg);
      const e = new ProtocolError(code, v.getUint32(4, true), o.message);
      e.error = 'game_refused'; e.reason = o.reason;
      return e;
    } catch { /* fall through: a damaged message is still an error */ }
  }
  return new ProtocolError(code, v.getUint32(4, true), msg);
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
    if (info.version === VERSION && p.length >= 32) { info.mode = v.getUint32(24, true); info.caps = v.getUint32(28, true); }
    // After the 32 fixed bytes the running OS may add a JSON object {manage_urls: [...]}: where the device serves the Connect manage app (Wi-Fi / USB network).
    info.manageUrls = [];
    if (info.version === VERSION && p.length > 32) { try { const j = JSON.parse(new TextDecoder().decode(p.subarray(32))); if (Array.isArray(j.manage_urls)) info.manageUrls = j.manage_urls.filter((u) => typeof u === 'string' && /^http:\/\//.test(u)); } catch { /* ignore: older or odd peer */ } }
    if (info.version !== VERSION) throw new ProtocolError(ERR.UNSUPPORTED, info.version, `loader speaks protocol ${info.version}, page speaks ${VERSION}`);
    this.maxChunk = info.maxChunk; this.info = info;
    if ('recvSize' in this.t) this.t.recvSize = info.maxChunk + 4096; // GET replies carry up to maxChunk bytes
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

const td = new TextDecoder();
const jreq = (o) => te.encode(JSON.stringify(o));

/**
 * File service of the running OS: named roots (ROOTS), paths relative to a root ('/' separated, no '..'). The device does
 * the enforcing; the client only speaks the protocol. Install-mode loaders answer these commands with UNSUPPORTED.
 */
export class BridgeClient extends InstallerClient {
  async json(cmd, o) { return JSON.parse(td.decode(await this.request(cmd, jreq(o)))); }

  /** { model, os_version, channel, proto, max_chunk, roots: [{name, readonly}] } */
  async deviceInfo() { return JSON.parse(td.decode(await this.request(CMD.INFO))); }

  /** All entries of a directory: [{name, type: 'file'|'dir', size, mtime}]. */
  async list(root, path = '') {
    const out = []; let offset = 0;
    for (;;) {
      const r = await this.json(CMD.LIST, { root, path, offset });
      out.push(...r.entries);
      if (r.next === null || r.next === undefined) return out;
      offset = r.next;
    }
  }

  stat(root, path) { return this.json(CMD.STAT, { root, path }); }
  free(root) { return this.json(CMD.FREE, { root }); }
  async delete(root, path) { await this.request(CMD.DELETE, jreq({ root, path })); }

  /** Read one chunk: { size (whole file), data }. Empty data at or past the end. */
  async readAt(root, path, offset, length = this.maxChunk) {
    const p = await this.request(CMD.GET, jreq({ root, path, offset, length }));
    return { size: Number(new DataView(p.buffer, p.byteOffset, p.byteLength).getBigUint64(0, true)), data: p.subarray(8) };
  }

  /**
   * Download to sink.write(Uint8Array, offset) (a File System Access writable, an array, ...). opts.offset resumes;
   * opts.onProgress({sent, total}). Returns the file size.
   */
  async download(root, path, sink, opts = {}) {
    let off = opts.offset || 0, total = 0;
    for (;;) {
      const { size, data } = await this.readAt(root, path, off);
      total = size;
      if (data.length) { await sink.write(data, off); off += data.length; opts.onProgress?.({ sent: off, total }); }
      if (off >= total || !data.length) return total;
    }
  }

  /**
   * Upload a Blob/File to root/path. The device writes `<path>.part` and renames it when the whole-file CRC matches;
   * it never replaces an existing file unless opts.overwrite. Resumes from what a previous attempt left (opts.resume,
   * default true). opts.onProgress({sent, total}); opts.stopAfterChunks stops abruptly (tests: a pulled cable).
   */
  async put(root, path, blob, opts = {}) {
    const crc = opts.crc ?? await crcOfBlob(blob);
    const p = await this.request(CMD.PUT_BEGIN, jreq({ root, path, size: blob.size, crc, overwrite: !!opts.overwrite, resume: opts.resume !== false }));
    const v = new DataView(p.buffer, p.byteOffset, p.byteLength);
    const handle = v.getUint32(0, true); let off = Number(v.getBigUint64(4, true)); const resumedFrom = off; let chunks = 0;
    while (off < blob.size) {
      const data = new Uint8Array(await blob.slice(off, Math.min(off + this.maxChunk, blob.size)).arrayBuffer());
      const payload = new Uint8Array(12 + data.length); const pv = new DataView(payload.buffer);
      pv.setUint32(0, handle, true); pv.setBigUint64(4, BigInt(off), true); payload.set(data, 12);
      off = await this.retry(async () => {
        const r = await this.request(CMD.PUT_CHUNK, payload);
        this.stats.chunksSent++; this.stats.bytesSent += data.length;
        return Number(new DataView(r.buffer, r.byteOffset, r.byteLength).getBigUint64(0, true));
      }, { handle, offset: off });
      opts.onProgress?.({ sent: off, total: blob.size });
      if (opts.stopAfterChunks && ++chunks >= opts.stopAfterChunks) throw new ProtocolError(ERR.IO, 0, 'stopped (test)');
    }
    await this.request(CMD.PUT_END, (() => { const b = new Uint8Array(4); new DataView(b.buffer).setUint32(0, handle, true); return b; })());
    return { size: blob.size, resumedFrom, crc };
  }

  /** Which homes are on (read-only): {ready, homes:[{id, label, enabled, missing:[role...]}]}. Copy a missing file into the `system` root, then ask again. */
  homes() { return this.json(CMD.HOMES, {}); }

  /** Recent crash/error summaries (read-only): {records:[{code,title,kind,signature,created,count,state,auto}]}. No log text. */
  crashes() { return this.json(CMD.CRASHES, {}); }

  /** Scrubbed device log bundle for a Connect error report: {files:{name:text}, release:{version,build}}. Only call after the user agreed to send it. */
  logs() { return this.json(CMD.LOGS, {}); }

  /** Ask the device to send one crash record (the applet's Send, any `reports.auto` choice): -> {state: sent|queued|refused|none, code, message}.
   *  `id` is a record code from crashes(); includeLogs false sends it without log files. Errors: BAD_REQUEST (malformed id), NOT_FOUND (unknown id), UNSUPPORTED (older device). */
  classicBios() { return this.json(CMD.CLASSIC, {}); } // which older consoles need a BIOS file and whether it is on the card (installer/PROTOCOL.md 0x23)
  storage(top = 10) { return this.json(CMD.STORAGE, { top }); } // sizes by category + the largest items (installer/PROTOCOL.md, usbbridge/storage.py)
  themes(cmd, args = {}) { return this.json(CMD.THEMES, { ...args, cmd }); } // themes.list / install / activate / reset / remove / preview (docs/themes.md)
  crashSend(id, includeLogs) { return this.json(CMD.CRASH_SEND, { id, include_logs: !!includeLogs }); }

  /** One saves.* command (device `saves/api.py`): saves.list | saves.backup | saves.restore {number|id} | saves.export {id?} | saves.import {path}. */
  saves(cmd, args = {}) { return this.json(CMD.SAVES, { ...args, cmd }); }
  musicStatus() { return this.json(CMD.MUSIC, { cmd: 'music.status' }); }

  /**
   * Export the saves (or backup `opts.backup`) as a zip. The device writes it to its `transfer` root; this reads it
   * off and removes it. Returns { blob, files, size }. opts.onProgress({sent, total}).
   */
  async exportSaves(opts = {}) {
    const r = await this.saves('saves.export', opts.backup ? { id: opts.backup } : {});
    const parts = [];
    try { await this.download(r.root, r.path, { write: (d, o) => { parts.push([o, Uint8Array.from(d)]); } }, { onProgress: opts.onProgress }); }
    finally { try { await this.delete(r.root, r.path); } catch {} }
    parts.sort((a, b) => a[0] - b[0]);
    return { blob: new Blob(parts.map((p) => p[1]), { type: 'application/zip' }), files: r.files, size: r.size };
  }

  /**
   * Import a zip made by exportSaves. It goes to the `transfer` root, then the device validates it (manifest, sha256, paths),
   * backs up the current saves and places the files. Returns { imported, safety, message }. Nothing on the device changes if it is refused.
   */
  async importSaves(file, opts = {}) {
    const name = 'saves-import.zip';
    await this.put('transfer', name, file, { overwrite: true, resume: false, onProgress: opts.onProgress });
    return this.saves('saves.import', { path: name });
  }

  async retry(fn, ctx) {
    for (let attempt = 0; ; attempt++) {
      try { return await fn(); } catch (e) {
        if (!(e instanceof ProtocolError) || e.code !== ERR.BAD_CRC || attempt >= this.retries) throw e;
        this.stats.retries++; this.onEvent({ type: 'retry', ...ctx, attempt, error: e.message });
      }
    }
  }
}
