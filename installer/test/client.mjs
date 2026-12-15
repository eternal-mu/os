// One client run, in the VM: the page's own modules (protocol, checkfiles, WebUSB transport) driving the loader through
// the `usb` package's WebUSB implementation. Prints one JSON line. Flags:
//   --tree DIR --image FILE [--image-offset N] [--stop-after N] [--corrupt-chunk N] [--wrong-crc] [--probe]
import fs from 'node:fs';
import { WebUSB } from 'usb';
import { InstallerClient, KIND, ProtocolError, encode, CMD, decode } from '../site/lib/protocol.mjs';
import { WebUsbTransport, LOADER_IDS } from '../site/lib/transport-webusb.mjs';
import { checkFiles } from '../site/lib/checkfiles.mjs';
import { readTree } from './fixtures.mjs';

const arg = (n, d) => { const i = process.argv.indexOf('--' + n); return i < 0 ? d : (process.argv[i + 1]?.startsWith('--') || i + 1 >= process.argv.length ? true : process.argv[i + 1]); };
const out = (o) => { console.log('RESULT ' + JSON.stringify(o)); };

const webusb = new WebUSB({ allowAllDevices: true });
let dev;
for (let i = 0; i < 100 && !dev; i++) {
  dev = (await webusb.getDevices()).find((d) => d.vendorId === LOADER_IDS.vendorId && d.productId === LOADER_IDS.productId);
  if (!dev) await new Promise((r) => setTimeout(r, 100));
}
if (!dev) { out({ error: 'loader not enumerated' }); process.exit(3); }

if (arg('probe')) { // descriptors the way Windows reads them: string 0xEE, then the extended compat ID
  await dev.open();
  const s = await dev.controlTransferIn({ requestType: 'standard', recipient: 'device', request: 6, value: 0x03ee, index: 0 }, 18);
  const str = Buffer.from(s.data.buffer, s.data.byteOffset, s.data.byteLength);
  const sig = str.subarray(2, 16).toString('utf16le'); const code = str[16];
  const c = await dev.controlTransferIn({ requestType: 'vendor', recipient: 'device', request: code, value: 0, index: 4 }, 40);
  const cb = Buffer.from(c.data.buffer, c.data.byteOffset, c.data.byteLength);
  out({ probe: true, sig, vendorCode: code, compatId: cb.subarray(18, 26).toString('latin1').replace(/\0+$/, ''), manufacturer: dev.manufacturerName, product: dev.productName });
  await dev.close(); process.exit(0);
}

const t = await new WebUsbTransport(dev, { timeoutMs: 15000 }).open();
if (arg('corrupt-chunk')) { // flip one payload byte of the Nth CHUNK message on the wire, once
  const n = Number(arg('corrupt-chunk')); let seen = 0; const send = t.send.bind(t);
  t.send = async (b) => { if (b[4] === CMD.CHUNK && ++seen === n) { b = Uint8Array.from(b); b[40] ^= 0xff; } return send(b); };
}
const events = [];
const client = new InstallerClient(t, { onEvent: (e) => events.push(e) });

const items = await readTree(arg('tree'));
const checked = await checkFiles(items);
if (!checked.ok) { out({ refused: true, problems: checked.problems }); process.exit(0); }
const imageBlob = await fs.openAsBlob(arg('image'));
const plan = [{ kind: KIND.RAW, path: 'os.img', size: imageBlob.size, offset: Number(arg('image-offset', 0)), blob: imageBlob }, ...checked.plan];
if (arg('wrong-crc')) plan[0].crc = 0xdeadbeef;
try {
  const r = await client.install(plan, { stopAfterChunks: Number(arg('stop-after', 0)) || 0 });
  out({ ok: true, ...r, retryEvents: events.length, entries: plan.length });
} catch (e) {
  out({ ok: false, error: e.message, code: e instanceof ProtocolError ? e.code : undefined, stats: client.stats });
}
process.exit(0);
