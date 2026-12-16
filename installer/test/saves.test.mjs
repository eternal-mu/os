// Save export / import through the site's BridgeClient against the real device-side service (usbbridge/rig.py + saves/). Run: node --test saves.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BridgeClient, ProtocolError, ERR, CMD } from '../site/lib/protocol.mjs';
import { PipeTransport } from './rig.mjs';

const Z = '0'.repeat(32);
const SAVE = `sdmc/Nintendo 3DS/${Z}/${Z}/title/00040000/0004000000055d00/data/00000001.sav`;

async function rig(fn) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'eternalos-saves-'));
  const d = (n) => path.join(dir, n);
  for (const n of ['games', 'transfer', 'azahar', 'saves', 'backups']) fs.mkdirSync(d(n));
  fs.mkdirSync(path.dirname(path.join(d('azahar'), SAVE)), { recursive: true });
  fs.writeFileSync(path.join(d('azahar'), SAVE), 'progress A');
  const profile = d('device.json');
  fs.writeFileSync(profile, JSON.stringify({ saves: { backups_dir: d('backups'), transfer_dir: d('transfer'), roots: {
    azahar: { path: d('azahar'), include: ['sdmc/Nintendo 3DS/*/*/title/00040000/*/data/**'] }, 'eternalos-saves': { path: d('saves'), include: ['**'] } } } }));
  const t = new PipeTransport([`games=${d('games')}`, `transfer=${d('transfer')}`], { maxChunk: 1000, profile });
  const c = new BridgeClient(t);
  try { await c.hello(); await fn(c, dir); } finally { t.close(); fs.rmSync(dir, { recursive: true, force: true }); }
}

test('the device says it serves saves', () => rig(async (c) => { assert.equal((await c.deviceInfo()).saves, true); }));

test('export, change the save, import the export: the old progress is back and the newer one is kept in a backup', () => rig(async (c, dir) => {
  const sav = path.join(dir, 'azahar', SAVE);
  const out = await c.exportSaves();
  assert.equal(out.files, 1);
  assert.equal(Buffer.from(await out.blob.arrayBuffer()).subarray(0, 2).toString(), 'PK');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'transfer')), []);                  // the export file is cleaned up
  fs.writeFileSync(sav, 'progress B (newer)');
  const r = await c.importSaves(out.blob);
  assert.equal(r.imported, 1);
  assert.equal(fs.readFileSync(sav, 'utf8'), 'progress A');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'transfer')), []);                  // and the upload
  const list = await c.saves('saves.list');
  assert.equal(list.count, 1);
  const safety = path.join(dir, 'backups', list.backups[0].id, 'data', 'azahar', SAVE);
  assert.equal(fs.readFileSync(safety, 'utf8'), 'progress B (newer)');
}));

test('a zip that is not a valid save export is refused and nothing changes', () => rig(async (c, dir) => {
  const sav = path.join(dir, 'azahar', SAVE);
  await assert.rejects(c.importSaves(new Blob([new TextEncoder().encode('not a zip at all')])), (e) => e instanceof ProtocolError && e.code === ERR.BAD_REQUEST);
  assert.equal(fs.readFileSync(sav, 'utf8'), 'progress A');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'backups')).filter((n) => n !== '.lock'), []);
  assert.deepEqual(fs.readdirSync(path.join(dir, 'transfer')), []);
}));

test('saves.* only: other commands through the SAVES verb are refused', () => rig(async (c) => {
  await assert.rejects(c.json(CMD.SAVES, { cmd: 'ota.apply' }), (e) => e instanceof ProtocolError && e.code === ERR.BAD_REQUEST);
}));
