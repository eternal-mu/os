// Runs INSIDE the VM (root, dummy_hcd/libcomposite/usb_f_fs/usb_f_ncm loaded). Starts the real running-OS daemon (usbbridge/usbd.py:
// NCM + FunctionFS gadget on a virtual UDC) and drives it with the site's BridgeClient over WebUSB (bridge-client.mjs).
// Prints "PASS name" / "FAIL name: why"; ends with ALL PASS or FAILED.
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { randomBytes } from './fixtures.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const W = process.env.TEST_WORK || '/tmp/eternalos-test'; fs.rmSync(W, { recursive: true, force: true }); fs.mkdirSync(W, { recursive: true });
const failures = []; const check = (name, cond, why) => { console.log(cond ? `PASS ${name}` : `FAIL ${name}: ${why}`); if (!cond) failures.push(name); };
const R = (n) => path.join(W, 'roots', n);
for (const n of ['games', 'saves', 'states', 'screenshots', 'reports', 'outside']) fs.mkdirSync(R(n), { recursive: true });
const GAME = path.join(W, 'game.bin'); fs.writeFileSync(GAME, Buffer.concat([Buffer.from('3DSX'), randomBytes((3 << 20) + 773, 11)])); // not a chunk multiple; made-up bytes, no real game
const SAVE = randomBytes(150000, 12); fs.mkdirSync(path.join(R('saves'), 'slot'), { recursive: true }); fs.writeFileSync(path.join(R('saves'), 'slot/0.sav'), SAVE);
fs.writeFileSync(path.join(R('outside'), 'victim.bin'), 'keep me');
const profile = path.join(W, 'device.json');
fs.writeFileSync(profile, JSON.stringify({ name: 'vm-test', usb_bridge: {
  model: 'Test device', roots: Object.fromEntries(['games', 'saves', 'states', 'screenshots', 'reports'].map((n) => [n, { path: R(n) }])),
  gadget: { ncm: { host_addr: '02:64:73:00:00:01', dev_addr: '02:64:73:00:00:02' }, max_speed: 'high-speed', ffs_dir: path.join(W, 'ffs'), serial: 'vmtest' } } }));
fs.writeFileSync(path.join(W, 'ota.json'), JSON.stringify({ release: path.join(W, 'release.json'), state_dir: W, channel_default: 'stable' }));
fs.writeFileSync(path.join(W, 'release.json'), JSON.stringify({ version: '1.2.3', build: 7 }));

const USBD = path.join(here, '../../usbbridge/usbd.py');
const log = []; const d = spawn('python3', ['-I', USBD, '--profile', profile, '--ota', path.join(W, 'ota.json')], { stdio: ['ignore', 'pipe', 'pipe'] });
d.stdout.on('data', (x) => log.push(x.toString())); d.stderr.on('data', (x) => log.push(x.toString()));
for (let i = 0; i < 100 && !log.join('').includes('ready'); i++) await new Promise((r) => setTimeout(r, 100));
check('daemon starts and binds the gadget', log.join('').includes('ready') && log.join('').includes('gadget up on'), log.join('').slice(-400));

const client = (args) => {
  const r = spawnSync('node', [path.join(here, 'bridge-client.mjs'), ...args], { encoding: 'utf8', timeout: 180000 });
  const line = (r.stdout || '').split('\n').find((l) => l.startsWith('RESULT '));
  return line ? JSON.parse(line.slice(7)) : { error: `no result (exit ${r.status}) ${r.stderr?.slice(-400)} ${r.stdout?.slice(-300)}` };
};
const rd = (...p) => fs.readFileSync(path.join(...p));

// 1. descriptors: composite order, WebUSB, MS OS 1.0, bcdUSB
const pr = client(['--op', 'probe']);
check('descriptors: bcdUSB >= 0x0201 (BOS exists), product EternalOS', pr.bcdUSB >= 0x0201 && pr.product === 'EternalOS' && pr.manufacturer === 'EternalOS', JSON.stringify(pr));
const vendorIdx = (pr.ifaces || []).findIndex((i) => i.cls === 0xff && i.sub === 0x44 && i.proto === 0x53);
check('composite: NCM (CDC comm, data) first, vendor interface last', pr.ifaces?.[0]?.cls === 0x02 && pr.ifaces?.[0]?.n === 0 && pr.ifaces?.[1]?.cls === 0x0a && vendorIdx === pr.ifaces.length - 1 && vendorIdx >= 2, JSON.stringify(pr.ifaces));
check('WebUSB: BOS capability with landing page https://eternal.mu/os/connect/', pr.webusb?.landing?.scheme === 1 && pr.webusb.landing.url === 'eternal.mu/os/connect/', JSON.stringify(pr.webusb));
check('Windows: MSFT100 string, compat ID WINUSB on the vendor interface (not on NCM)', pr.msftSig === 'MSFT100' && pr.msftCode === 0xcd && pr.compat?.some((c) => c.id === 'WINUSB' && c.iface === pr.ifaces?.[vendorIdx]?.n) && pr.compat.filter((c) => c.id === 'WINUSB').length === 1, JSON.stringify(pr.compat));
check('Windows: no MS OS 2.0 platform capability is served (kernel cannot, docs/usb-bridge.md)', !(pr.caps || []).some((c) => c.uuid === 'df60ddd88945c74c9cd2659d9e648a9f'), JSON.stringify(pr.caps));
check('coexistence: the NCM function created usb0', fs.existsSync('/sys/class/net/usb0'), 'no /sys/class/net/usb0');

// 2. info
const info = client(['--op', 'info']);
check('info: v2, running OS, model/version/channel/roots', info.ok && info.hello.version === 2 && info.runningMode && info.model === 'Test device' && info.os_version === '1.2.3' && info.channel === 'stable' && info.roots.length === 5, JSON.stringify(info));

// 3. copy a game file onto the device
const put = client(['--op', 'put', '--root', 'games', '--path', 'lib/test game.3dsx', '--file', GAME]);
check('put: game copied on, byte-exact, no staging file left', put.ok && Buffer.compare(rd(R('games'), 'lib/test game.3dsx'), fs.readFileSync(GAME)) === 0 && fs.readdirSync(path.join(R('games'), 'lib')).length === 1, JSON.stringify(put));
const ov = client(['--op', 'put', '--root', 'games', '--path', 'lib/test game.3dsx', '--file', GAME]);
check('put: second put of the same name refused (EXISTS), original intact', ov.ok === false && ov.code === 11 && Buffer.compare(rd(R('games'), 'lib/test game.3dsx'), fs.readFileSync(GAME)) === 0, JSON.stringify(ov));

// 4. copy a save off the device
const got = client(['--op', 'get', '--root', 'saves', '--path', 'slot/0.sav', '--out', path.join(W, 'save.out')]);
check('get: save copied off, byte-exact', got.ok && got.size === SAVE.length && Buffer.compare(fs.readFileSync(path.join(W, 'save.out')), SAVE) === 0, JSON.stringify(got));
const ls = client(['--op', 'list', '--root', 'saves', '--path', '']);
check('list: saves root shows the file and the folder', ls.ok && ls.entries.some((e) => e.name === 'slot' && e.type === 'dir'), JSON.stringify(ls));

// 5. delete refused outside the root; allowed inside
fs.symlinkSync(R('outside'), path.join(R('games'), 'escape'));
for (const p of ['../outside/victim.bin', 'lib/../../outside/victim.bin', '/etc/passwd', 'escape/victim.bin']) {
  const r = client(['--op', 'delete', '--root', 'games', '--path', p]);
  check(`delete refused: ${p}`, r.ok === false && r.code === 6, JSON.stringify(r));
}
check('delete refused: the file outside the root is still there', rd(R('outside'), 'victim.bin').toString() === 'keep me', 'victim changed');
const dd = client(['--op', 'delete', '--root', 'games', '--path', 'lib/test game.3dsx']);
check('delete: a file inside the root goes', dd.ok && !fs.existsSync(path.join(R('games'), 'lib/test game.3dsx')), JSON.stringify(dd));

// 6. a pulled cable: the client dies mid-put; a new client resumes from staging
const cut = client(['--op', 'put', '--root', 'games', '--path', 'resume.3dsx', '--file', GAME, '--stop-after', '4']);
check('resume: first put stops part-way', cut.ok === false && /stopped/.test(cut.error), JSON.stringify(cut));
const staged = fs.readdirSync(R('games')).filter((name) => name.startsWith('.eternalos-upload-'));
check('resume: staging holds the first 4 chunks, no final file', staged.length === 1 && fs.statSync(path.join(R('games'), staged[0])).size === 4 * 262144 && !fs.existsSync(path.join(R('games'), 'resume.3dsx')), 'staging state wrong');
const res = client(['--op', 'put', '--root', 'games', '--path', 'resume.3dsx', '--file', GAME]);
check('resume: second put continues from 4 chunks and completes byte-exact', res.ok && res.resumedFrom === 4 * 262144 && Buffer.compare(rd(R('games'), 'resume.3dsx'), fs.readFileSync(GAME)) === 0, JSON.stringify(res));

d.kill('SIGTERM'); await new Promise((r) => d.once('exit', r));
check('daemon stops and removes the gadget', !fs.existsSync('/sys/kernel/config/usb_gadget/eternalos'), 'gadget dir remains');
console.log(failures.length ? `FAILED ${failures.length}: ${failures.join(', ')}` : 'ALL PASS');
process.exit(failures.length ? 1 : 0);
