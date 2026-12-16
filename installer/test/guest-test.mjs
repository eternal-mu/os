// Runs INSIDE the VM (as root, after dummy_hcd/libcomposite/usb_f_fs are loaded). For each scenario: start a fresh
// loader on a virtual USB device controller, run client.mjs (the site's modules over WebUSB) against it, check the
// bytes. Prints "PASS name" / "FAIL name: why" and exits non-zero on any FAIL.
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { makeTree, randomBytes } from './fixtures.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const W = process.env.TEST_WORK || '/tmp/eternalos-test'; fs.rmSync(W, { recursive: true, force: true }); fs.mkdirSync(W, { recursive: true });
const LOADER = process.env.LOADER || path.join(here, '../build/eternalos-loader-x86_64');
const TARGET_SIZE = 24 << 20, SENT = 0x5a, IMG_OFF = 1 << 20, IMG_SIZE = (6 << 20) + 12345; // not a chunk multiple
const failures = []; const check = (name, cond, why) => { console.log(cond ? `PASS ${name}` : `FAIL ${name}: ${why}`); if (!cond) failures.push(name); };

makeTree(path.join(W, 'tree'));
const image = path.join(W, 'os.img'); fs.writeFileSync(image, randomBytes(IMG_SIZE, 4242));
const imgBuf = fs.readFileSync(image);

function files(dir, rel = '') { // sorted [relpath, Buffer]
  const o = [];
  for (const d of fs.readdirSync(path.join(dir, rel), { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const r = rel ? `${rel}/${d.name}` : d.name;
    d.isDirectory() ? o.push(...files(dir, r)) : o.push([r, fs.readFileSync(path.join(dir, r))]);
  }
  return o;
}
const treeFiles = (tree) => files(tree).filter(([p]) => !p.startsWith('sdmc/zero.bin') || true).map(([p, b]) => ['system/3ds/' + p, b]);

async function withLoader(name, fn, { maxChunk = 262144 } = {}) {
  const target = path.join(W, `${name}.target`), root = path.join(W, `${name}.files`);
  fs.writeFileSync(target, Buffer.alloc(TARGET_SIZE, SENT)); fs.mkdirSync(root, { recursive: true });
  const log = []; const p = spawn(LOADER, ['--target', target, '--files-root', root, '--max-chunk', String(maxChunk)]);
  p.stdout.on('data', (d) => log.push(d.toString())); p.stderr.on('data', (d) => log.push(d.toString()));
  for (let i = 0; i < 100 && !log.join('').includes('ready'); i++) await new Promise((r) => setTimeout(r, 100));
  if (!log.join('').includes('ready')) { check(`${name}: loader starts`, false, log.join('')); p.kill(); return null; }
  const ctx = { target, root, log: () => log.join('') };
  try { await fn(ctx); } finally { p.kill('SIGTERM'); await new Promise((r) => p.once('exit', r)); }
  return ctx;
}
const settle = () => new Promise((r) => setTimeout(r, 400)); // spawnSync blocks this loop: let the loader's log lines arrive
function client(args, ctx) {
  const r = spawnSync('node', [path.join(here, 'client.mjs'), ...args], { encoding: 'utf8', timeout: 180000 });
  const line = (r.stdout || '').split('\n').find((l) => l.startsWith('RESULT '));
  if (!line) return { error: `no result (exit ${r.status}) ${r.stderr?.slice(-400)} ${r.stdout?.slice(-300)}` };
  return JSON.parse(line.slice(7));
}
const std = (tree, extra = []) => ['--tree', tree, '--image', image, '--image-offset', String(IMG_OFF), ...extra];
function verifyTarget(name, ctx) {
  const t = fs.readFileSync(ctx.target);
  check(`${name}: image byte-exact at offset`, Buffer.compare(t.subarray(IMG_OFF, IMG_OFF + IMG_SIZE), imgBuf) === 0, 'image bytes differ');
  check(`${name}: bytes outside the image untouched`, t.subarray(0, IMG_OFF).every((x) => x === SENT) && t.subarray(IMG_OFF + IMG_SIZE).every((x) => x === SENT), 'target changed outside the image extent');
  const want = treeFiles(path.join(W, 'tree')), got = files(ctx.root);
  check(`${name}: ${want.length} files byte-exact`, want.length === got.length && want.every(([p, b], i) => got[i][0] === p && Buffer.compare(got[i][1], b) === 0), `want ${want.map((x) => x[0])} got ${got.map((x) => x[0])}`);
}

// 0. descriptors Windows reads
await withLoader('probe', async (ctx) => {
  const r = client(['--probe'], ctx); await settle();
  check('descriptors: MSFT100 string at 0xEE, vendor code 0xCD', r.sig === 'MSFT100' && r.vendorCode === 0xcd, JSON.stringify(r));
  check('descriptors: compat ID is WINUSB', r.compatId === 'WINUSB', JSON.stringify(r));
});

// 1. happy path
await withLoader('happy', async (ctx) => {
  const r = client(std(path.join(W, 'tree')), ctx); await settle();
  check('happy: install reports ok', r.ok === true && r.retries === 0, JSON.stringify(r));
  verifyTarget('happy', ctx);
  check('happy: loader logged the plan and "all done"', ctx.log().includes('plan: 9 entries') && ctx.log().includes('all done'), ctx.log().slice(-300));
});

// 2. a corrupted chunk is retried
await withLoader('corrupt', async (ctx) => {
  const r = client(std(path.join(W, 'tree'), ['--corrupt-chunk', '3']), ctx); await settle();
  check('corrupt: install ok after retry', r.ok === true && r.retries === 1, JSON.stringify(r));
  check('corrupt: loader rejected the bad chunk', ctx.log().includes('payload crc mismatch'), ctx.log().slice(-300));
  verifyTarget('corrupt', ctx);
});

// 3. a missing required file is refused before any write
for (const [label, mutate] of [
  ['missing key file', (t) => fs.rmSync(path.join(t, 'sysdata/aes_keys.txt'))],
  ['missing firmware set', (t) => fs.rmSync(path.join(t, 'firmware'), { recursive: true })],
  ['truncated package', (t) => fs.truncateSync(path.join(t, 'firmware/part0.cia'), 1000)],
  ['renamed non-package', (t) => fs.writeFileSync(path.join(t, 'firmware/part1.cia'), randomBytes(200000, 9))],
  ['key file is not keys', (t) => fs.writeFileSync(path.join(t, 'sysdata/aes_keys.txt'), 'hello world, this is not a key file at all. '.repeat(10))],
]) {
  const t2 = path.join(W, 'tree-bad'); fs.rmSync(t2, { recursive: true, force: true }); makeTree(t2); mutate(t2);
  await withLoader('refuse', async (ctx) => {
    const r = client(std(t2), ctx); await settle();
    check(`refuse (${label}): site refuses`, r.refused === true && r.problems.length > 0, JSON.stringify(r));
    check(`refuse (${label}): no plan reached the loader`, !ctx.log().includes('plan:'), ctx.log().slice(-200));
    check(`refuse (${label}): target untouched`, fs.readFileSync(ctx.target).every((x) => x === SENT) && files(ctx.root).length === 0, 'target or files changed');
  });
}

// 4. an interrupted transfer resumes (client process dies mid-way; loader keeps its state)
await withLoader('resume', async (ctx) => {
  const a = client(std(path.join(W, 'tree'), ['--stop-after', '9']), ctx);
  check('resume: first run stops part-way', a.ok === false && /stopped/.test(a.error), JSON.stringify(a));
  const mid = fs.readFileSync(ctx.target);
  check('resume: target holds a partial image', mid.subarray(IMG_OFF, IMG_OFF + 9 * 262144).every((x, i) => x === imgBuf[i]) && mid[IMG_OFF + IMG_SIZE - 1] === SENT, 'partial state wrong');
  const b = client(std(path.join(W, 'tree')), ctx);
  const full = Math.ceil(IMG_SIZE / 262144);
  check('resume: second run skips what the loader holds', b.ok === true && b.resumedBytes >= 9 * 262144 && b.chunksSent < full + 20 && b.chunksSent > 0, JSON.stringify(b));
  verifyTarget('resume', ctx);
});

// 5. loader-side refusals and the end-of-entry readback check
await withLoader('wrongcrc', async (ctx) => {
  const r = client(std(path.join(W, 'tree'), ['--wrong-crc']), ctx);
  check('readback: entry with the wrong checksum is rejected', r.ok === false && r.code === 8, JSON.stringify(r));
});
await withLoader('toobig', async (ctx) => {
  const r = client(['--tree', path.join(W, 'tree'), '--image', image, '--image-offset', String(TARGET_SIZE - 1000)], ctx);
  check('too big: image past the end of the target is refused', r.ok === false && r.code === 4, JSON.stringify(r));
  check('too big: nothing written', fs.readFileSync(ctx.target).every((x) => x === SENT), 'target changed');
});

console.log(failures.length ? `FAILED ${failures.length}: ${failures.join(', ')}` : 'ALL PASS');
process.exit(failures.length ? 1 : 0);
