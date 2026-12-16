// One bridge-client run, in the VM: the site's BridgeClient over WebUsbTransport (the `usb` package's WebUSB API) against the
// running OS's gadget. Prints one JSON line. --op info|list|put|get|delete|probe, plus: --root R --path P [--file F]
// [--overwrite] [--stop-after N] (put stops abruptly after N chunks, a pulled cable) [--out F] (get).
import fs from 'node:fs';
import { WebUSB } from 'usb';
import { BridgeClient, ProtocolError, MODE } from '../site/lib/protocol.mjs';
import { WebUsbTransport, RUNNING_IDS } from '../site/lib/transport-webusb.mjs';

const arg = (n, d) => { const i = process.argv.indexOf('--' + n); return i < 0 ? d : (process.argv[i + 1]?.startsWith('--') || i + 1 >= process.argv.length ? true : process.argv[i + 1]); };
const out = (o) => console.log('RESULT ' + JSON.stringify(o, (k, v) => (typeof v === 'bigint' ? v.toString() : v)));

const webusb = new WebUSB({ allowAllDevices: true });
let dev;
for (let i = 0; i < 100 && !dev; i++) {
  dev = (await webusb.getDevices()).find((d) => d.vendorId === RUNNING_IDS.vendorId && d.productId === RUNNING_IDS.productId);
  if (!dev) await new Promise((r) => setTimeout(r, 100));
}
if (!dev) { out({ error: 'bridge device not enumerated' }); process.exit(3); }
const buf = (r) => Buffer.from(r.data.buffer, r.data.byteOffset, r.data.byteLength);

if (arg('op') === 'probe') { // what Windows and Chrome read: device, configuration, BOS, WebUSB landing page, MS OS 1.0
  await dev.open();
  const get = async (value, len, index = 0) => buf(await dev.controlTransferIn({ requestType: 'standard', recipient: 'device', request: 6, value, index }, len));
  const cfg = await get(0x0200, 1024);
  const ifaces = []; for (let o = 0; o < cfg.length; o += cfg[o]) if (cfg[o + 1] === 4) ifaces.push({ n: cfg[o + 2], cls: cfg[o + 5], sub: cfg[o + 6], proto: cfg[o + 7] });
  const bosHead = await get(0x0f00, 5); const bos = await get(0x0f00, bosHead.readUInt16LE(2));
  const caps = []; for (let o = 5; o < bos.length; o += bos[o]) {
    const c = { type: bos[o + 2] };
    if (c.type === 5) { c.uuid = bos.subarray(o + 4, o + 20).toString('hex'); c.data = bos.subarray(o + 20, o + bos[o]).toString('hex'); }
    caps.push(c);
  }
  const web = caps.find((c) => c.uuid === '38b60834a909a0478bfda0768815b665'); // WebUSB platform capability UUID, byte order as sent
  let landing = null;
  if (web) {
    const vendor = Buffer.from(web.data, 'hex')[2], idx = Buffer.from(web.data, 'hex')[3];
    const u = buf(await dev.controlTransferIn({ requestType: 'vendor', recipient: 'device', request: vendor, value: idx, index: 2 }, 255));
    landing = { scheme: u[2], url: u.subarray(3, u[0]).toString('latin1') };
  }
  const s = await dev.controlTransferIn({ requestType: 'standard', recipient: 'device', request: 6, value: 0x03ee, index: 0 }, 18);
  const sb = buf(s); const code = sb[16];
  const c = buf(await dev.controlTransferIn({ requestType: 'vendor', recipient: 'device', request: code, value: 0, index: 4 }, 64));
  const dd = await get(0x0100, 18);
  out({ probe: true, bcdUSB: dd.readUInt16LE(2), manufacturer: dev.manufacturerName, product: dev.productName, ifaces, caps,
    webusb: web ? { bcd: Buffer.from(web.data, 'hex').readUInt16LE(0), landing } : null,
    msftSig: sb.subarray(2, 16).toString('utf16le'), msftCode: code, compat: Array.from({ length: c[8] }, (_, k) => ({ iface: c[16 + 24 * k], id: c.subarray(18 + 24 * k, 26 + 24 * k).toString('latin1').replace(/\0+$/, '') })) });
  await dev.close(); process.exit(0);
}

const t = await new WebUsbTransport(dev, { timeoutMs: 15000 }).open();
const client = new BridgeClient(t);
try {
  const hello = await client.hello();
  const op = arg('op'); let r = {};
  if (op === 'info') r = { hello: { version: hello.version, mode: hello.mode, caps: hello.caps }, ...(await client.deviceInfo()), runningMode: hello.mode === MODE.RUNNING };
  else if (op === 'list') r = { entries: await client.list(arg('root'), arg('path', '')) };
  else if (op === 'put') r = await client.put(arg('root'), arg('path'), await fs.openAsBlob(arg('file')), { overwrite: !!arg('overwrite'), stopAfterChunks: Number(arg('stop-after', 0)) || 0 });
  else if (op === 'get') { const chunks = []; const size = await client.download(arg('root'), arg('path'), { write: (d, o) => chunks.push([o, Buffer.from(d)]) }); fs.writeFileSync(arg('out'), Buffer.concat(chunks.sort((a, b) => a[0] - b[0]).map((c) => c[1]))); r = { size }; }
  else if (op === 'delete') await client.delete(arg('root'), arg('path'));
  out({ ok: true, ...r, stats: client.stats });
} catch (e) {
  out({ ok: false, error: e.message, code: e instanceof ProtocolError ? e.code : undefined });
}
process.exit(0);
