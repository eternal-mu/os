// The Saves panel of the Connect page, against a tiny fake DOM (no browser) and a fake bridge client.
import test from 'node:test';
import assert from 'node:assert/strict';
import { mountSavesPanel, friendly, MANUAL_STEPS } from '../site/lib/saves-panel.mjs';

class Node { constructor(tag) { this.tag = tag; this.kids = []; this.hidden = false; this.disabled = false; this.value = ''; }
  append(...k) { this.kids.push(...k); } replaceChildren(...k) { this.kids = k; } click() { this.clicked = true; } }
const doc = { createElement: (t) => new Node(t), defaultView: { navigator: {} } };
const text = (n) => (typeof n === 'string' ? n : [n.textContent ?? '', ...n.kids.map(text)].join(' '));

const mount = (client, extra = {}) => {
  const saved = [];
  const root = new Node('section'); root.ownerDocument = doc;
  const p = mountSavesPanel(root, async () => client, { doc, save: (b, n) => saved.push([b, n]), canUsb: true, ...extra });
  return { root, p, saved };
};

test('export hands the zip to the save function and reports the count', async () => {
  const blob = { size: 3 };
  const { p, saved } = mount({ exportSaves: async (o) => { o.onProgress({ sent: 1, total: 2 }); return { blob, files: 4, size: 3 }; } });
  await p.exportBtn.onclick();
  assert.equal(saved.length, 1); assert.equal(saved[0][0], blob); assert.match(saved[0][1], /^eternalos-saves-\d{4}-\d\d-\d\d\.zip$/);
  assert.match(p.status.textContent, /Saved 4 files/);
  assert.equal(p.exportBtn.disabled, false);
});

test('a refused import shows a plain message and re-enables the buttons', async () => {
  const { p } = mount({ importSaves: async () => { throw new Error('bad_archive'); } });
  p.input.files = [{ name: 'x.zip' }];
  await p.input.onchange();
  assert.match(p.status.textContent, /not a valid saves backup/);
  assert.equal(p.importBtn.disabled, false);
});

test('a file that is not a zip never reaches the device', async () => {
  let called = false;
  const { p } = mount({ importSaves: async () => { called = true; } });
  p.input.files = [{ name: 'notes.txt' }];
  await p.input.onchange();
  assert.equal(called, false); assert.match(p.status.textContent, /\.zip/);
});

test('import success shows the device message', async () => {
  const { p } = mount({ importSaves: async () => ({ message: 'Imported 3 files.' }) });
  p.input.files = [{ name: 'a.zip' }];
  await p.input.onchange();
  assert.equal(p.status.textContent, 'Imported 3 files.');
});

test('without WebUSB the buttons are off and the manual steps are open', () => {
  const { p, root } = mount(null, { canUsb: false });
  assert.equal(p.exportBtn.disabled, true); assert.equal(p.importBtn.disabled, true);
  assert.equal(p.manual.open, true);
  for (const s of MANUAL_STEPS) assert.ok(text(root).includes(s));
});

test('manual steps are offered even with WebUSB', () => {
  const { p, root } = mount(null);
  assert.equal(p.manual.open, false);
  assert.ok(text(root).includes(MANUAL_STEPS[0]));
});

test('friendly maps device codes', () => {
  assert.match(friendly(new Error('saves: no_space')), /free space/);
  assert.equal(friendly(new Error('plain')), 'plain');
});
