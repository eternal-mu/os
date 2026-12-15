// A read-only Blob-like over HTTP range requests, so a multi-GB OS image never sits in browser memory and a resumed
// install can start at any offset. The server must support Range (any static host does).
export class RemoteBlob {
  constructor(url, size, fetchImpl = (...a) => fetch(...a)) { this.url = url; this.size = size; this.f = fetchImpl; }
  slice(a, b) {
    const url = this.url, f = this.f;
    return {
      size: b - a,
      async arrayBuffer() {
        const r = await f(url, { headers: { Range: `bytes=${a}-${b - 1}` }, cache: 'no-store' });
        if (r.status !== 206 && !(r.status === 200 && a === 0)) throw new Error('The download server does not support partial downloads');
        const buf = new Uint8Array(await r.arrayBuffer());
        if (buf.length < b - a) throw new Error('Download ended early');
        return buf.subarray(0, b - a).buffer.slice(0);
      },
    };
  }
}
