// Validate the user's 3DS files folder. Input: [{path, size, file}] with `/`-separated paths relative to the folder
// root and `file` a Blob (File System Access or <input webkitdirectory>). Output: {ok, problems[], plan[]}.
import { RULES } from './rules.mjs';
import { KIND } from './protocol.mjs';

/** Normalise picker output: strip a leading folder name that appears on every path (webkitRelativePath). */
export function normalise(items) {
  const paths = items.map((i) => i.path.replaceAll('\\', '/'));
  const first = paths[0]?.split('/')[0];
  const strip = paths.length > 0 && paths.every((p) => p.includes('/') && p.split('/')[0] === first) && !['sysdata', 'firmware', 'nand', 'sdmc'].includes(first);
  return items.map((i, n) => ({ ...i, path: strip ? paths[n].slice(first.length + 1) : paths[n] }));
}

const KEY_LINE = /^[A-Za-z0-9_\-]+\s*=\s*[0-9A-Fa-f]{16,}\s*$/;

export async function checkFiles(rawItems) {
  const items = normalise(rawItems);
  const problems = [];
  const R = RULES;
  const byPath = new Map(items.map((i) => [i.path, i]));
  if (items.length === 0) return { ok: false, problems: ['The folder is empty.'], plan: [] };
  if (items.length > R.maxFiles) problems.push(`The folder has ${items.length} files, which is more than expected. Did you pick the right folder?`);
  for (const i of items) if (i.path.split('/').some((c) => c === '..' || c === '.' || c === '')) problems.push(`Odd file name: ${i.path}`);

  const key = byPath.get(R.keyFile.path);
  if (!key) problems.push(`Missing ${R.keyFile.path}. It holds the keys your console data needs.`);
  else if (key.size < R.keyFile.minBytes || key.size > R.keyFile.maxBytes) problems.push(`${R.keyFile.path} has an unexpected size (${key.size} bytes).`);
  else {
    const lines = (await key.file.text()).split(/\r?\n/).map((l) => l.trim()).filter((l) => l && !l.startsWith('#'));
    const good = lines.filter((l) => KEY_LINE.test(l)).length;
    if (good < R.keyFile.minKeys || good !== lines.length) problems.push(`${R.keyFile.path} does not look like a key file (${good} of ${lines.length} lines are key lines).`);
  }

  const fw = items.filter((i) => i.path.startsWith(R.firmware.dir + '/') && i.path.toLowerCase().endsWith(R.firmware.ext));
  if (fw.length < R.firmware.minCount) problems.push(`Missing the firmware package files in ${R.firmware.dir}/ (${R.firmware.ext} files).`);
  for (const f of fw) {
    if (f.size < R.firmware.minBytes) { problems.push(`${f.path} is too small (${f.size} bytes); it looks cut off.`); continue; }
    if (f.size > R.firmware.maxBytes) { problems.push(`${f.path} is too large.`); continue; }
    const head = new DataView(await f.file.slice(0, R.cia.minHeaderBytes).arrayBuffer());
    if (head.byteLength < 4 || head.getUint32(0, true) !== R.cia.headerSize) problems.push(`${f.path} is not a valid package file. It may be renamed, zipped or damaged.`);
  }

  const keep = items.filter((i) => i.path === R.keyFile.path || fw.includes(i) || R.optionalDirs.some((d) => i.path.startsWith(d + '/')));
  const utf8 = new TextEncoder();
  for (const { path } of keep) {
    const target = R.destPrefix + path;
    const parts = target.split('/');
    const name = parts.pop();
    // The running bridge reserves five bytes in the final component for .part.
    if (utf8.encode(target).length > 1024 || utf8.encode(name).length > 250 ||
        parts.some((part) => utf8.encode(part).length > 255)) {
      problems.push(`File path is too long: ${path}`);
    }
  }
  const plan = problems.length ? [] : keep.map((i) => ({ kind: KIND.FILE, path: R.destPrefix + i.path, size: i.size, blob: i.file }));
  return { ok: problems.length === 0, problems, plan, counts: { files: keep.length, bytes: keep.reduce((a, i) => a + i.size, 0) } };
}
