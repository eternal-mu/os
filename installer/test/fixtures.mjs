// Made-up fixtures. Nothing here is, derives from or imitates the contents of any real console file: the bytes are a
// seeded PRNG, only the layout (folder names, container header word) matches what the site's rules check.
import fs from 'node:fs';
import path from 'node:path';

export function prng(seed) {
  let s = seed >>> 0 || 1;
  return () => { s ^= s << 13; s >>>= 0; s ^= s >>> 17; s ^= s << 5; s >>>= 0; return s; };
}
export function randomBytes(n, seed) {
  const r = prng(seed), b = Buffer.alloc(n);
  for (let i = 0; i + 4 <= n; i += 4) b.writeUInt32LE(r(), i);
  for (let i = n - (n % 4); i < n; i++) b[i] = r() & 0xff;
  return b;
}

/** Fake "3DS files folder": same layout the site's rules expect, made-up bytes. */
export function makeTree(root) {
  const w = (rel, buf) => { const p = path.join(root, rel); fs.mkdirSync(path.dirname(p), { recursive: true }); fs.writeFileSync(p, buf); };
  const keys = []; const r = prng(77);
  for (let i = 0; i < 8; i++) keys.push(`fake_key_${i}=${[r(), r(), r(), r()].map((x) => x.toString(16).padStart(8, '0')).join('')}`);
  w('sysdata/aes_keys.txt', '# made-up keys\n' + keys.join('\n') + '\n');
  [[100 * 1024, 1], [333 * 1024 + 17, 2], [512 * 1024 - 16, 3]].forEach(([n, seed], i) => {
    const b = randomBytes(n, seed); b.writeUInt32LE(0x2020, 0); w(`firmware/part${i}.cia`, b);
  });
  w('nand/dbs/example.bin', randomBytes(70000, 11));
  w('nand/data/empty-ish.bin', randomBytes(5, 12));
  w('sdmc/deep/er/tree/blob.bin', randomBytes(1 << 20, 13)); // exactly 1 MiB: chunk boundary case
  w('sdmc/zero.bin', Buffer.alloc(0));
}

/** Folder -> [{path, size, file}] with file-backed Blobs, the same shape the page builds from the pickers. */
export async function readTree(root, rel = '') {
  const out = [];
  for (const d of fs.readdirSync(path.join(root, rel), { withFileTypes: true })) {
    const r = rel ? `${rel}/${d.name}` : d.name;
    if (d.isDirectory()) out.push(...(await readTree(root, r)));
    else { const p = path.join(root, r); out.push({ path: r, size: fs.statSync(p).size, file: await fs.openAsBlob(p) }); }
  }
  return out;
}
