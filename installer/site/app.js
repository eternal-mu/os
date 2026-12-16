// The installer page. State machine in four steps: device, files, connect (fastboot boot of the loader), install.
// Everything stays in the browser; the only network traffic is the manifest and the OS/loader downloads from this origin.
import { FastbootDevice } from './vendor/android-fastboot.min.mjs';
import { InstallerClient, KIND, ProtocolError, crcOfBlob } from './lib/protocol.mjs';
import { WebUsbTransport, LOADER_IDS } from './lib/transport-webusb.mjs';
import { checkFiles } from './lib/checkfiles.mjs';
import { RemoteBlob } from './lib/remoteblob.mjs';

const $ = (id) => document.getElementById(id);
const state = { manifest: null, device: null, files: null, plan: null, loaderUsb: null };
const MB = 1024 * 1024;
const human = (n) => (n >= 1024 * MB ? `${(n / (1024 * MB)).toFixed(1)} GB` : `${Math.max(1, Math.round(n / MB))} MB`);
const enable = (step, on) => { $(step).setAttribute('aria-disabled', String(!on)); };

// ---- 0. browser check ----
if (!('usb' in navigator)) {
  $('browser-warning').hidden = false;
  $('steps').hidden = true;
} else init();

async function init() {
  try {
    state.manifest = await (await fetch('images/manifest.json', { cache: 'no-store' })).json();
  } catch {
    $('device-note').textContent = 'Could not load the list of devices. Check your connection and reload.';
    return;
  }
  const sel = $('device');
  for (const d of state.manifest.devices) sel.add(new Option(d.available ? d.name : `${d.name} (coming soon)`, d.id));
  sel.onchange = pickDevice; pickDevice();
  $('pick-folder').hidden = !('showDirectoryPicker' in window);
  $('pick-folder').onclick = chooseFolder;
  $('pick-input').onchange = (e) => handleItems([...e.target.files].map((f) => ({ path: f.webkitRelativePath || f.name, size: f.size, file: f })));
  $('connect').onclick = connect;
  $('install').onclick = install;
}

function pickDevice() {
  state.device = state.manifest.devices.find((d) => d.id === $('device').value);
  $('device-note').textContent = state.device.available ? '' : 'This device is not ready to install yet.';
  const ol = $('install-mode'); ol.replaceChildren(...state.device.enterInstallMode.map((t) => Object.assign(document.createElement('li'), { textContent: t })));
  refresh();
}

// ---- 2. the user's files ----
async function chooseFolder() {
  let dir;
  try { dir = await window.showDirectoryPicker({ id: 'eternalos-3ds-files', mode: 'read' }); } catch { return; } // cancelled
  const items = [];
  async function walk(h, prefix) {
    for await (const [name, child] of h.entries()) {
      if (child.kind === 'directory') await walk(child, `${prefix}${name}/`);
      else { const f = await child.getFile(); items.push({ path: prefix + name, size: f.size, file: f }); }
    }
  }
  $('files-result').textContent = 'Reading the folder…'; $('files-result').className = 'result';
  await walk(dir, '');
  handleItems(items);
}

async function handleItems(items) {
  const out = $('files-result'); out.className = 'result'; out.textContent = 'Checking your files…';
  const r = await checkFiles(items);
  if (r.ok) {
    out.className = 'result ok'; out.textContent = `Looks good: ${r.counts.files} files, ${human(r.counts.bytes)}.`;
    state.files = r;
  } else {
    out.className = 'result bad'; state.files = null;
    out.replaceChildren(document.createTextNode('These files cannot be used yet:'), Object.assign(document.createElement('ul'), {}));
    out.querySelector('ul').append(...r.problems.slice(0, 8).map((p) => Object.assign(document.createElement('li'), { textContent: p })));
  }
  refresh();
}

function refresh() {
  const ready = state.device?.available && state.files;
  enable('step-connect', !!ready); $('connect').disabled = !ready;
  enable('step-install', !!state.loaderUsb); $('install').disabled = !state.loaderUsb;
}

// ---- 3. fastboot boot of the loader, then the loader's own USB interface ----
async function connect() {
  const st = $('connect-status'); const d = state.device;
  try {
    st.textContent = 'Choose your device in the box your browser shows…';
    const fb = new FastbootDevice(); await fb.connect();
    const product = await fb.getVariable('product');
    if (d.fastbootProduct && product !== d.fastbootProduct) throw new Error(`This is not an ${d.name} (it says "${product}").`);
    st.textContent = 'Preparing the installer on your device…';
    const loader = await (await fetch(d.loader.url, { cache: 'no-store' })).blob();
    if (d.loader.size && loader.size !== d.loader.size) throw new Error('The installer download is damaged. Reload the page and try again.');
    await fb.bootBlob(loader);
    st.textContent = 'The device is restarting into the installer. Click "Connect device" again when it has appeared.';
    $('connect').textContent = 'Connect device';
    $('connect').onclick = connectLoader;
  } catch (e) { st.textContent = friendly(e); }
}

async function connectLoader() {
  const st = $('connect-status');
  try {
    const dev = await navigator.usb.requestDevice({ filters: [LOADER_IDS] });
    state.loaderUsb = dev; st.textContent = 'Connected.'; refresh();
  } catch (e) { st.textContent = friendly(e); }
}

// ---- 4. install ----
async function install() {
  const st = $('install-status'), bar = $('progress'), d = state.device;
  $('install').disabled = true; bar.hidden = false; bar.value = 0;
  try {
    const t = await new WebUsbTransport(state.loaderUsb).open();
    const client = new InstallerClient(t, { onEvent: (e) => { if (e.type === 'retry') st.textContent = 'A part of the transfer was damaged and is being sent again…'; } });
    const os = new RemoteBlob(d.os.url, d.os.size);
    const plan = [{ kind: KIND.RAW, path: 'eternalos.img', size: d.os.size, offset: d.os.offset || 0, crc: d.os.crc32, blob: os }, ...state.files.plan];
    const r = await client.install(plan, {
      reboot: true,
      onProgress: ({ phase, sent, total }) => { bar.value = Math.floor((100 * sent) / total); st.textContent = phase === 'checksum' ? 'Checking your files…' : `Copying… ${human(sent)} of ${human(total)}`; },
    });
    bar.value = 100; st.textContent = `Done. Your device is restarting into EternalOS. (${r.chunksSent} pieces sent${r.retries ? `, ${r.retries} resent` : ''}.)`;
  } catch (e) {
    st.textContent = `${friendly(e)} Your progress is kept: plug the device back in if needed and press Install again to continue.`;
    $('install').disabled = false;
  }
}

function friendly(e) {
  if (e instanceof ProtocolError) {
    if (e.code === 4) return `There is not enough room on the device: ${e.message}.`;
    return `The device refused something: ${e.message}.`;
  }
  if (e?.name === 'NotFoundError') return 'No device was chosen.';
  if (e?.name === 'SecurityError') return 'Your browser blocked access to the device.';
  return `${e?.message || e}.`;
}
