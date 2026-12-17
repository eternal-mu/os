// The site's file-service client against the real device-side service (usbbridge/rig.py) over a pipe. Run: node --test bridge.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BridgeClient, ProtocolError, ERR, MODE, CAP, encode, decode, crc32 } from '../site/lib/protocol.mjs';
import { PipeTransport } from './rig.mjs';
import { randomBytes } from './fixtures.mjs';

const vectors = JSON.parse(fs.readFileSync(new URL('./wire-vectors.json', import.meta.url))).vectors;
const hex = (u) => Buffer.from(u).toString('hex');

async function rig(fn, { maxChunk = 1000, readonly = [], manageUrls } = {}) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'eternalos-bridge-'));
  const names = ['games', 'saves', 'states', 'screenshots', 'reports'];
  for (const n of names) fs.mkdirSync(path.join(dir, n));
  fs.mkdirSync(path.join(dir, 'outside')); fs.writeFileSync(path.join(dir, 'outside/victim.bin'), 'keep');
  const t = new PipeTransport(names.map((n) => `${n}=${path.join(dir, n)}${readonly.includes(n) ? ':ro' : ''}`), { maxChunk, manageUrls });
  const c = new BridgeClient(t);
  try { await c.hello(); await fn(c, dir, t); } finally { t.close(); fs.rmSync(dir, { recursive: true, force: true }); }
}
// made-up homebrew-shaped bytes: the magic the device checks, then noise. No real game data anywhere.
const hb = (n, seed) => { const b = randomBytes(n, seed); b.set([0x33, 0x44, 0x53, 0x58]); return b; };
const blob = (u8) => new Blob([u8]);
const refused = async (p, code) => assert.rejects(p, (e) => e instanceof ProtocolError && e.code === code, `expected error ${code}`);
const sink = () => { const parts = []; return { parts, write: (d, o) => parts.push([o, Uint8Array.from(d)]), bytes: () => Buffer.concat(parts.sort((a, b) => a[0] - b[0]).map((p) => p[1])) }; };

test('wire vectors: the JS encoder makes the same bytes as the device side', () => {
  for (const v of vectors) {
    assert.equal(hex(encode(v.cmd, v.seq, Buffer.from(v.payload, 'hex'))), v.hex, v.name);
    const d = decode(Buffer.from(v.hex, 'hex')); assert.equal(d.cmd, v.cmd); assert.equal(d.seq, v.seq);
  }
});

test('hello: protocol 2, running OS, file service; info lists the roots', () => rig(async (c) => {
  assert.equal(c.info.version, 2); assert.equal(c.info.mode, MODE.RUNNING); assert.equal(c.info.caps, CAP.FILES); assert.equal(c.maxChunk, 1000);
  const i = await c.deviceInfo();
  assert.deepEqual(i.roots.map((r) => r.name), ['games', 'saves', 'states', 'screenshots', 'reports']);
  assert.equal(i.proto, 2); assert.equal(i.model, 'rig');
}));

test('hello: manage_urls tell the page where to open Connect; none when the device does not serve it', async () => {
  await rig(async (c) => { assert.deepEqual(c.info.manageUrls, []); assert.equal(c.info.caps, CAP.FILES); });
  await rig(async (c) => {
    assert.deepEqual(c.info.manageUrls, ['http://eternalos.local:8731/', 'http://169.254.170.2:8731/']);
    assert.equal(c.info.version, 2); assert.equal(c.info.mode, MODE.RUNNING); assert.equal(c.info.caps, CAP.FILES);   // the fixed fields are untouched
    assert.equal((await c.deviceInfo()).roots.length, 5);
  }, { manageUrls: ['http://eternalos.local:8731/', 'http://169.254.170.2:8731/'] });
  await rig(async (c) => { assert.deepEqual(c.info.manageUrls, ['http://eternalos.local:8731/']); }, { manageUrls: ['http://eternalos.local:8731/', 'javascript:alert(1)', 'https://evil.example/'] });   // only plain-http device URLs are passed on
});

test('install commands are refused by the running OS', () => rig(async (c) => {
  await refused(c.begin([]), ERR.UNSUPPORTED);
}));

test('put then get: chunked, byte-exact, whole-file CRC checked, listed and stat-ed', () => rig(async (c, dir) => {
  const data = hb(7321, 3);
  const r = await c.put('games', 'sub/dir/a.3dsx', blob(data));
  assert.equal(r.resumedFrom, 0); assert.ok(c.stats.chunksSent >= 8, `chunks ${c.stats.chunksSent}`);
  assert.deepEqual(fs.readdirSync(path.join(dir, 'games/sub/dir')), ['a.3dsx']);
  const s = sink(); const total = await c.download('games', 'sub/dir/a.3dsx', s);
  assert.equal(total, 7321); assert.equal(Buffer.compare(s.bytes(), Buffer.from(data)), 0); assert.ok(s.parts.length >= 8);
  assert.deepEqual((await c.list('games', 'sub/dir')).map((e) => [e.name, e.type, e.size]), [['a.3dsx', 'file', 7321]]);
  assert.equal((await c.stat('games', 'sub/dir/a.3dsx')).size, 7321);
  assert.ok((await c.free('games')).free > 0);
}));

test('an interrupted put resumes from what the device holds', () => rig(async (c, dir, t) => {
  const data = randomBytes(5000, 8);
  await assert.rejects(c.put('saves', 'g.sav', blob(data), { stopAfterChunks: 2 }), /stopped/);
  await t.disconnect();
  const staged = fs.readdirSync(path.join(dir, 'saves')).filter((name) => name.startsWith('.eternalos-upload-'));
  assert.equal(staged.length, 1);
  assert.equal(fs.statSync(path.join(dir, 'saves', staged[0])).size, 2000);
  assert.deepEqual(await c.list('saves'), []);
  await refused(c.stat('saves', staged[0]), ERR.BAD_PATH);
  assert.equal(fs.existsSync(path.join(dir, 'saves/g.sav')), false);
  const r = await c.put('saves', 'g.sav', blob(data));
  assert.equal(r.resumedFrom, 2000); assert.equal(Buffer.compare(fs.readFileSync(path.join(dir, 'saves/g.sav')), Buffer.from(data)), 0);
}));

test('put never replaces an existing file unless asked', () => rig(async (c, dir) => {
  fs.writeFileSync(path.join(dir, 'games/x.3dsx'), 'original');
  await refused(c.put('games', 'x.3dsx', blob(hb(10, 1))), ERR.EXISTS);
  assert.equal(fs.readFileSync(path.join(dir, 'games/x.3dsx'), 'utf8'), 'original');
  await c.put('games', 'x.3dsx', blob(hb(10, 1)), { overwrite: true });
  assert.equal(fs.statSync(path.join(dir, 'games/x.3dsx')).size, 10);
}));

test('a corrupted chunk is retried; a wrong whole-file CRC is rejected and discarded', () => rig(async (c, dir, t) => {
  const send = t.send.bind(t); let n = 0;
  t.send = async (b) => { if (b[4] === 0x15 && ++n === 2) { b = Uint8Array.from(b); b[40] ^= 0xff; } return send(b); };
  await c.put('games', 'r.3dsx', blob(hb(3000, 2)));
  assert.equal(c.stats.retries, 1);
  await refused(c.put('games', 'bad.3dsx', blob(hb(100, 2)), { crc: 0x12345678 }), ERR.VERIFY);
  assert.deepEqual(fs.readdirSync(path.join(dir, 'games')).sort(), ['r.3dsx']);
}));

test('paths that leave the root are refused for every command, and nothing moves', () => rig(async (c, dir) => {
  const bad = ['../outside/victim.bin', '/etc/passwd', 'a/../../outside/victim.bin', '', 'a//b', './a', 'a\\b'];
  for (const p of bad) {
    await refused(c.delete('games', p), ERR.BAD_PATH);
    await refused(c.put('games', p, blob(new Uint8Array(3))), ERR.BAD_PATH);
    await refused(c.readAt('games', p, 0), ERR.BAD_PATH);
  }
  await refused(c.list('games', '../outside'), ERR.BAD_PATH);
  await refused(c.delete('nope', 'x'), ERR.BAD_ROOT);
  fs.symlinkSync(path.join(dir, 'outside'), path.join(dir, 'games/escape'));
  fs.symlinkSync(path.join(dir, 'outside/victim.bin'), path.join(dir, 'games/l.bin'));
  await refused(c.delete('games', 'escape/victim.bin'), ERR.BAD_PATH);
  await refused(c.delete('games', 'l.bin'), ERR.BAD_PATH);
  await refused(c.readAt('games', 'l.bin', 0), ERR.BAD_PATH);
  await refused(c.put('games', 'escape/new.3dsx', blob(new Uint8Array(3))), ERR.BAD_PATH);
  assert.equal(fs.readFileSync(path.join(dir, 'outside/victim.bin'), 'utf8'), 'keep');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'outside')), ['victim.bin']);
}));

test('delete removes one file; directories and read-only roots are refused', () => rig(async (c, dir) => {
  fs.writeFileSync(path.join(dir, 'games/a.bin'), 'a'); fs.writeFileSync(path.join(dir, 'games/b.bin'), 'b'); fs.mkdirSync(path.join(dir, 'games/d'));
  fs.writeFileSync(path.join(dir, 'reports/r.txt'), 'r');
  await c.delete('games', 'a.bin');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'games')).sort(), ['b.bin', 'd']);
  await refused(c.delete('games', 'd'), ERR.IS_DIR);
  await refused(c.delete('games', 'a.bin'), ERR.NOT_FOUND);
  await refused(c.delete('reports', 'r.txt'), ERR.READONLY);
  assert.ok(fs.existsSync(path.join(dir, 'reports/r.txt')));
}, { readonly: ['reports'] }));

test('list pages through a big directory', () => rig(async (c, dir) => {
  for (let i = 0; i < 300; i++) fs.writeFileSync(path.join(dir, 'screenshots', `s${String(i).padStart(3, '0')}.png`), 'x');
  const l = await c.list('screenshots');
  assert.equal(l.length, 300); assert.equal(l[299].name, 's299.png');
}));

// A made-up NCSD header whose partition 0 is an NCCH; flags[7] is the crypto byte (0x04 = NoCrypto).
const ncsd = (flag7, extra = 0) => { const b = new Uint8Array(0x600 + extra); b.set([0x4e, 0x43, 0x53, 0x44], 0x100); b[0x120] = 1; b[0x124] = 4; b.set([0x4e, 0x43, 0x43, 0x48], 0x200 + 0x100); b[0x200 + 0x188 + 7] = flag7; return b; };

test('games: an encrypted image is refused with a typed reason, before the rest is sent, and nothing is left behind', () => rig(async (c, dir) => {
  const e = await c.put('games', 'x.3ds', blob(ncsd(0, 50000))).then(() => null, (err) => err);
  assert.ok(e instanceof ProtocolError && e.code === ERR.GAME_REFUSED, String(e));
  assert.equal(e.error, 'game_refused'); assert.equal(e.reason, 'encrypted');
  assert.equal(e.message, 'This game is encrypted. Decrypt it on your own console first.');
  assert.ok(c.stats.chunksSent <= 2, `sent ${c.stats.chunksSent} chunks`);
  assert.deepEqual(fs.readdirSync(path.join(dir, 'games')), []);
  await c.put('games', 'ok.3ds', blob(ncsd(4)));
  assert.deepEqual(fs.readdirSync(path.join(dir, 'games')), ['ok.3ds']);
}));

test('games: a malformed DS file is refused as a mismatch', () => rig(async (c, dir) => {
  const d = await c.put('games', 'x.nds', blob(new Uint8Array(512))).then(() => null, (err) => err);
  assert.ok(d instanceof ProtocolError && d.code === ERR.GAME_REFUSED, String(d));
  assert.equal(d.reason, 'mismatch');
  assert.deepEqual(fs.readdirSync(path.join(dir, 'games')), []);
}));
