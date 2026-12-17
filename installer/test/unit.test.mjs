// Fast host-side checks of the site's pure modules (no USB). Run: node --test unit.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import zlib from 'node:zlib';
import { crc32, encode, decode, encodePlan, KIND, ALIGN, HEADER, ProtocolError, ERR } from '../site/lib/protocol.mjs';
import { checkFiles, normalise } from '../site/lib/checkfiles.mjs';
import { makeTree, readTree, randomBytes } from './fixtures.mjs';

test('crc32 matches zlib and the known check value', () => {
  assert.equal(crc32(new TextEncoder().encode('123456789')), 0xcbf43926);
  const b = randomBytes(100003, 5); assert.equal(crc32(b), zlib.crc32(b));
  assert.equal(crc32(b.subarray(50000), crc32(b.subarray(0, 50000))), zlib.crc32(b)); // incremental
});

test('framing round-trips and never ends on a packet boundary', () => {
  for (const n of [0, 1, 100, ALIGN - HEADER, ALIGN - HEADER + 1, 4 * ALIGN - HEADER]) {
    const m = encode(3, 7, randomBytes(n, n + 1));
    assert.notEqual(m.length % ALIGN, 0, `len ${n}`);
    const d = decode(m); assert.equal(d.cmd, 3); assert.equal(d.seq, 7); assert.equal(d.payload.length, n);
  }
});

test('a damaged message is detected', () => {
  const m = encode(3, 1, randomBytes(300, 1)); m[100] ^= 1;
  assert.throws(() => decode(m), (e) => e instanceof ProtocolError && e.code === ERR.BAD_CRC);
  assert.throws(() => decode(new Uint8Array(20)), (e) => e.code === ERR.BAD_MAGIC);
});

test('plan encoding layout', () => {
  const p = encodePlan([{ kind: KIND.FILE, path: 'a/b', size: 5, crc: 0xdeadbeef }]);
  const v = new DataView(p.buffer);
  assert.equal(v.getUint32(0, true), 1); assert.equal(p[4], KIND.FILE); assert.equal(v.getUint16(6, true), 3);
  assert.equal(v.getBigUint64(8, true), 5n); assert.equal(v.getUint32(24, true), 0xdeadbeef); assert.equal(p.length, 4 + 24 + 3);
});

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'eternalos-unit-'));
test('a complete fake tree passes and plans every file under system/3ds/', async () => {
  const d = tmp(); makeTree(d);
  const r = await checkFiles(await readTree(d));
  assert.deepEqual(r.problems, []); assert.equal(r.ok, true);
  assert.ok(r.plan.every((e) => e.path.startsWith('system/3ds/') && e.kind === KIND.FILE));
  assert.ok(r.plan.some((e) => e.path === 'system/3ds/sysdata/aes_keys.txt'));
});

test('the folder name picked by the user is stripped (webkitRelativePath style)', async () => {
  const d = tmp(); makeTree(d);
  const items = (await readTree(d)).map((i) => ({ ...i, path: 'My 3DS files/' + i.path }));
  assert.equal(normalise(items)[0].path.startsWith('My 3DS files'), false);
  assert.equal((await checkFiles(items)).ok, true);
});

test('system-file plans preserve names with spaces and Unicode and refuse oversized paths', async (t) => {
  const d = tmp(); makeTree(d);
  t.after(() => fs.rmSync(d, { recursive: true, force: true }));
  const items = await readTree(d);
  const file = new Blob(['sample']);
  const validName = 'sdmc/My ' + 'é'.repeat(121) + '.bin';
  const valid = await checkFiles([...items, { path: validName, size: file.size, file }]);
  assert.equal(valid.ok, true);
  assert.ok(valid.plan.some((entry) => entry.path === 'system/3ds/' + validName));
  for (const path of ['sdmc/' + 'é'.repeat(124) + '.bin', 'sdmc/' + ('a'.repeat(210) + '/').repeat(5) + 'a.bin']) {
    const result = await checkFiles([...items, { path, size: file.size, file }]);
    assert.equal(result.ok, false);
    assert.deepEqual(result.plan, []);
  }
});

test('refusals', async () => {
  const cases = {
    'missing key file': (d) => fs.rmSync(path.join(d, 'sysdata/aes_keys.txt')),
    'no firmware': (d) => fs.rmSync(path.join(d, 'firmware'), { recursive: true }),
    'truncated': (d) => fs.truncateSync(path.join(d, 'firmware/part0.cia'), 100),
    'wrong container': (d) => fs.writeFileSync(path.join(d, 'firmware/part2.cia'), randomBytes(200000, 3)),
    'empty': (d) => fs.rmSync(d, { recursive: true }) || fs.mkdirSync(d),
  };
  for (const [name, f] of Object.entries(cases)) {
    const d = tmp(); makeTree(d); f(d);
    const r = await checkFiles(await readTree(d));
    assert.equal(r.ok, false, name); assert.ok(r.problems.length > 0, name); assert.equal(r.plan.length, 0, name);
  }
});

import { rootAndPath, installPlanFor } from '../site/lib/cardpath.mjs';
test('plan paths are paths on the ETERNALOS volume; the Connect system root is its system/ folder', () => {
  assert.equal(installPlanFor('3ds/sysdata/aes_keys.txt'), 'system/3ds/sysdata/aes_keys.txt');
  assert.deepEqual(rootAndPath('system/ds/bios9.bin'), { root: 'system', path: 'ds/bios9.bin' });
  assert.deepEqual(rootAndPath('system/setup.json'), { root: 'system', path: 'setup.json' });
  assert.equal(rootAndPath('private/ds/bios9.bin'), null);
  assert.equal(rootAndPath('system/'), null);
});
