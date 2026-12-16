// The "Saves" panel of the Connect device page: Export and Import buttons, plus the manual steps for the card's own
// exFAT partition (always shown, and the only route when the browser has no WebUSB). Pure DOM, no network: the page
// passes `getClient` (async, returns a connected BridgeClient). Saves never leave this computer except as the file the user saves.

export const MANUAL_STEPS = [
  'Turn the device off and take the SD card out. Put it in a card reader.',
  'Open the large partition (the one your computer can read, named ETERNALOS).',
  'To export: copy the folder eternalos/saves, and the 3DS save folders if you have them, to a safe place.',
  'To import: put a saves zip made by Export at eternalos/transfer/saves-import.zip, put the card back and start the device. Then open Settings > Saves > Import from card.',
  'Backups the device made before each update are in eternalos/backups. Copy a whole folder out to keep it.',
];

const el = (doc, tag, props = {}, ...kids) => { const e = Object.assign(doc.createElement(tag), props); e.append(...kids); return e; };

/** Error text for the user: a ProtocolError message or a device `saves.*` error object. */
export function friendly(e) {
  const m = (e && (e.message || e.error || e.code)) || String(e);
  if (/no_space/.test(m)) return 'The device has not got enough free space. Free up some room and try again.';
  if (/bad_archive|damaged/.test(m)) return 'That file is not a valid saves backup. Nothing on the device was changed.';
  if (/busy/.test(m)) return 'The device is busy with another backup. Try again in a minute.';
  return m;
}

export function mountSavesPanel(root, getClient, { doc = root.ownerDocument, save = downloadBlob, canUsb = 'usb' in (doc.defaultView?.navigator || {}) } = {}) {
  const status = el(doc, 'p', { className: 'muted', role: 'status' });
  const bar = el(doc, 'progress', { max: 100, value: 0, hidden: true });
  const exportBtn = el(doc, 'button', { textContent: 'Export saves', disabled: !canUsb });
  const input = el(doc, 'input', { type: 'file', accept: '.zip,application/zip', hidden: true });
  const importBtn = el(doc, 'button', { textContent: 'Import saves…', disabled: !canUsb });
  const say = (t, cls = '') => { status.textContent = t; status.className = `muted ${cls}`.trim(); };
  const progress = ({ sent, total }) => { bar.hidden = false; bar.value = total ? Math.round((100 * sent) / total) : 0; };
  const busy = (on) => { exportBtn.disabled = importBtn.disabled = on || !canUsb; if (!on) bar.hidden = true; };

  exportBtn.onclick = async () => {
    busy(true); say('Exporting…');
    try {
      const client = await getClient();
      const r = await client.exportSaves({ onProgress: progress });
      save(r.blob, `eternalos-saves-${new Date().toISOString().slice(0, 10)}.zip`);
      say(`Saved ${r.files} files. Keep the zip somewhere safe.`, 'ok');
    } catch (e) { say(friendly(e), 'bad'); } finally { busy(false); }
  };
  importBtn.onclick = () => input.click();
  input.onchange = async () => {
    const f = input.files?.[0]; input.value = '';
    if (!f) return;
    if (!/\.zip$/i.test(f.name)) { say('Pick a .zip made by Export.', 'bad'); return; }
    busy(true); say('Importing… your current saves are backed up first.');
    try {
      const client = await getClient();
      const r = await client.importSaves(f, { onProgress: progress });
      say(r.message || 'Imported. The saves that were here before are in the backups.', 'ok');
    } catch (e) { say(friendly(e), 'bad'); } finally { busy(false); }
  };

  const manual = el(doc, 'details', { open: !canUsb }, el(doc, 'summary', { textContent: 'Without a cable: use the card' }),
    el(doc, 'ol', {}, ...MANUAL_STEPS.map((t) => el(doc, 'li', { textContent: t }))));
  root.replaceChildren(el(doc, 'h2', { textContent: 'Saves' }),
    el(doc, 'p', { textContent: 'Your saves are backed up on the device before every update. Export copies them to this computer; Import puts a copy back (the current saves are backed up first).' }),
    el(doc, 'p', {}, exportBtn, ' ', importBtn, input), bar, status,
    ...(canUsb ? [] : [el(doc, 'p', { className: 'muted', textContent: 'This browser cannot talk to the device over USB. Use Chrome or Edge, or the steps below.' })]), manual);
  return { exportBtn, importBtn, input, status, manual };
}

function downloadBlob(blob, name) {
  const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: name });
  document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
