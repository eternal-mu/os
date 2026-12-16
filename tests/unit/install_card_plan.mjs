// Test helper for test_install_card.py: runs the installer's real file check and plan builder on a fake set of files and
// writes the plan to <out>: `plan.json` ([{path, file}], `file` relative to <out>/blobs) and the file bodies. No device.
// Usage: node install_card_plan.mjs <out-dir>
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const here = path.dirname(fileURLToPath(import.meta.url));
const lib = path.join(here, '..', '..', 'installer', 'site', 'lib');
const { checkFiles } = await import(path.join(lib, 'checkfiles.mjs'));
const { installPlanFor } = await import(path.join(lib, 'cardpath.mjs')).catch(() => ({}));

const out = process.argv[2];
const item = (p, bytes) => ({ path: p, size: bytes.length, file: new Blob([bytes]) });
const cia = Buffer.alloc(70 * 1024, 1); cia.writeUInt32LE(0x2020, 0);
const keys = Buffer.from(Array.from({ length: 5 }, (_, i) => `key${i}=${'ab'.repeat(16)}`).join('\n') + '\n');
const three = await checkFiles([item('sysdata/aes_keys.txt', keys), item('firmware/home.cia', cia), item('sdmc/readme.txt', Buffer.from('x'))]);
if (!three.ok) { console.error(three.problems.join('\n')); process.exit(2); }

const body = (n, v) => Buffer.alloc(n, v);
const names = (process.argv[3] || 'ds,dsi,setup').split(',');
const extra = [];
if (names.includes('ds')) extra.push(['ds/bios9.bin', body(4096, 9)], ['ds/bios7.bin', body(16384, 7)], ['ds/firmware.bin', body(262144, 3)]);
if (names.includes('dsi')) extra.push(['dsi/bios9i.bin', body(65536, 4)], ['dsi/bios7i.bin', body(65536, 5)], ['dsi/firmware.bin', body(262144, 6)]);
const setup = Buffer.from(JSON.stringify({ start_home: 'ds', time_zone: 'Europe/Paris' }));
const files = new Map(three.plan.map((e) => [e.path, e.blob]));
const plan = [...three.plan.map((e) => ({ path: e.path, blob: e.blob }))];
const own = (rel, bytes) => ({ path: installPlanFor ? installPlanFor(rel) : 'system/' + rel, blob: new Blob([bytes]) });
for (const [rel, bytes] of extra) plan.push(own(rel, bytes));
if (names.includes('setup')) plan.push(own('setup.json', setup));

fs.mkdirSync(path.join(out, 'blobs'), { recursive: true });
const list = [];
for (const [i, e] of plan.entries()) {
  fs.writeFileSync(path.join(out, 'blobs', String(i)), Buffer.from(await e.blob.arrayBuffer()));
  list.push({ path: e.path, file: String(i) });
}
fs.writeFileSync(path.join(out, 'plan.json'), JSON.stringify(list));
