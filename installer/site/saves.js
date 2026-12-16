// Standalone saves page: connect to the running device (USB bridge, protocol v2) and mount the Saves panel.
import { BridgeClient } from './lib/protocol.mjs';
import { WebUsbTransport, RUNNING_IDS } from './lib/transport-webusb.mjs';
import { mountSavesPanel } from './lib/saves-panel.mjs';

let client = null;
const $ = (id) => document.getElementById(id);

async function getClient() {
  if (client) return client;
  const dev = await navigator.usb.requestDevice({ filters: [RUNNING_IDS] });
  const t = await new WebUsbTransport(dev).open();
  const c = new BridgeClient(t);
  const info = await c.deviceInfo();
  if (!info.saves) throw new Error('This EternalOS version cannot export saves yet. Update it first.');
  $('connect-status').textContent = `Connected to ${info.model}.`;
  return (client = c);
}

mountSavesPanel($('saves'), getClient);
$('connect').onclick = async () => { try { await getClient(); } catch (e) { $('connect-status').textContent = e.message; } };
$('connect').hidden = !('usb' in navigator);
