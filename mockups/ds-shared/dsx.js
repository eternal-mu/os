// DS / DSi settings applet mockup engine. One page model (the shared C99 page engine's twin), two looks:
//   MODE "ds"  : stylus-first, big buttons on the lower screen, Back/OK bar (DS firmware settings feel).
//   MODE "dsi" : DSi Menu-like horizontal strip with a scroll bar, vertical scrolling lists.
// Needs ../eternalos-shared/applet.js (IC, MARK, esc, br, ev, bindInput, setTheme) loaded first, and a global MODE.
/* global MODE, IC, MARK, ICON24, esc, br, ev, bindInput, setTheme */
const SYS = MODE === "ds" ? "DS" : "DSi";
const OTHERS = ["3DS", "DS", "DSi"].filter(m => m !== SYS);
const MENU = MODE === "ds" ? "EternalOS launcher" : "DSi Menu";
const S = {
  get appearance() { return document.documentElement.dataset.theme === "light" ? "Light" : "Dark"; },
  set appearance(v) { setTheme(v.toLowerCase(), true); },
  version: "0.5.0", channel: "Stable", autoUpdate: "ON",
  scrTop: "Original", scrBot: "Original", res: "Auto", filter: "Nearest",
  interp: "Cubic", mic: "Device mic", overlay: "ON", hotkey: "Select + R", ffKey: "Select + L", ffSpeed: "2x",
  sshUsb: "ON", sshWifi: "OFF", adb: "OFF", password: "k7m3q9xt4pwd", lastBundle: "", switching: "",
  files: MODE === "ds" ? "Your BIOS and firmware" : "Your BIOS, firmware and NAND",
};
const BUNDLE = "/storage/eternalos/reports/report-2026-12-15-1042.tar.gz";
const onoff = [{ l: "ON" }, { l: "OFF" }];
const choice = (title, icon, key, desc, opts) => ({ kind: "choice", title, icon, key, label: title, desc, opts: opts.map(o => typeof o === "string" ? { l: o } : o) });
const modes = () => [
  { l: "Original", d: "The original 4:3 shape, as large as fits. Bars at the sides." },
  { l: "Fill", d: "Stretch to fill the whole panel. The shape changes." },
  { l: "Integer", d: "Whole-number scaling of 256x192 for the sharpest pixels. May leave a border." }];

const P = {
  home: { kind: "home", title: "Settings", items: [
    { id: "display", icon: "screen", l: "Display", d: "Screen fit, 3D resolution and the colour theme.", go: "display" },
    { id: "audio", icon: "volume", l: "Audio", d: "Sound quality and the microphone.", go: "audio" },
    { id: "controls", icon: "games", l: "Controls", d: "The overlay and its hotkey, fast forward.", go: "controls" },
    { id: "updates", icon: "updates", l: "Updates", d: "Update EternalOS, pick a channel, or go back a version.", go: "updates" },
    { id: "switch", icon: "swap", l: "Switch System", d: "Restart as a 3DS, DS or DSi.\nYour games and saves stay where they are.", go: "switch" },
    { id: "report", icon: "report", l: "Report a Problem", d: "Collect the logs into one file for a bug report.", go: "report" },
    { id: "developer", icon: "developer", l: "Developer", d: "SSH and adb over USB or Wi-Fi.", go: "developer" },
    { id: "about", icon: "about", l: "About", d: "Version, system files and licences.", go: "about" },
  ]},
  display: { kind: "menu", title: "Display", icon: "screen", items: [
    { l: "Upper Screen", v: () => S.scrTop, d: "How the upper screen's picture fits its panel.", go: "scrTop" },
    { l: "Lower Screen", v: () => S.scrBot, d: "How the lower screen's picture fits its panel.", go: "scrBot" },
    { l: "3D Resolution", v: () => S.res, d: "Draw 3D at a higher resolution than the original hardware.", go: "res" },
    { l: "Filter", v: () => S.filter, d: "Nearest keeps hard pixels. Smooth softens scaled pictures.", go: "filter" },
    { l: "Appearance", v: () => S.appearance, d: "Colour theme for Settings and the overlay, in every system.", go: "appearance" },
  ]},
  scrTop: choice("Upper Screen", "screen", "scrTop", "", modes()),
  scrBot: choice("Lower Screen", "screen", "scrBot", "", modes()),
  res: choice("3D Resolution", "res", "res", "", [
    { l: "Auto", d: "The highest that keeps full speed on this device. Recommended." },
    { l: "1x", d: "256x192, the original. Fastest." },
    { l: "2x", d: "512x384. Sharper 3D." },
    { l: "3x", d: "768x576. Some games may slow down." },
    { l: "4x", d: "1024x768. Light games only." }]),
  filter: choice("Filter", "screen", "filter", "How a scaled picture is smoothed.", ["Nearest", "Smooth"]),
  appearance: choice("Appearance", "screen", "appearance", "Colour theme for Settings and the overlay.", ["Dark", "Light"]),
  audio: { kind: "menu", title: "Audio", icon: "volume", items: [
    { l: "Sound Quality", v: () => S.interp, d: "Smoothing for the original sound chip.\nCubic sounds best; None is the original.", go: "interp" },
    { l: "Microphone", v: () => S.mic, d: "What games hear when they use the microphone.", go: "mic" },
  ]},
  interp: choice("Sound Quality", "volume", "interp", "", [
    { l: "None", d: "The original sound, with its hiss and edges." }, { l: "Linear", d: "Light smoothing." },
    { l: "Cosine", d: "Smoother." }, { l: "Cubic", d: "Smoothest. Recommended." }]),
  mic: choice("Microphone", "volume", "mic", "", [
    { l: "Device mic", d: "The device's own microphone." }, { l: "Blow", d: "A steady noise, for games you blow into." },
    { l: "Off", d: "Silence." }]),
  controls: { kind: "menu", title: "Controls", icon: "games", items: [
    { l: "Overlay", v: () => S.overlay, d: "Allow the overlay to open during games.", go: "ovl" },
    { l: "Overlay Hotkey", v: () => S.hotkey, d: "Press these together to open the overlay.", go: "hotkey", dim: () => S.overlay === "OFF" },
    { l: "Fast Forward Key", v: () => S.ffKey, d: "Hold to speed up. Release to return to normal.", go: "ffKey" },
    { l: "Fast Forward Speed", v: () => S.ffSpeed, d: "How fast the game runs while the key is held.", go: "ffSpeed" },
  ]},
  ovl: choice("Overlay", "overlay", "overlay", "Allow the overlay to open during games.", onoff),
  hotkey: choice("Overlay Hotkey", "overlay", "hotkey", "Buttons that open the overlay.", ["Select + R", "Select + L", "Start + Select", "L + R + Down"]),
  ffKey: choice("Fast Forward Key", "fast", "ffKey", "A reserved combination; the overlay's is unavailable.", ["Select + L", "Select + R", "Start + Select", "L + R + Down"]),
  ffSpeed: choice("Fast Forward Speed", "fast", "ffSpeed", "Unlimited runs as fast as this device allows.", ["2x", "3x", "Unlimited"]),
  updates: { kind: "menu", title: "Updates", icon: "updates", items: [
    { l: "Check for Updates", primary: true, d: "Look for a newer EternalOS on the current channel.",
      act() { msg("Connect to the Internet and\ncheck for an update?", { cancel: true, ok() { msg("EternalOS is up to date.\nVersion " + S.version + " is the latest\non the " + S.channel + " channel."); } }); } },
    { l: "Channel", v: () => S.channel, d: "Stable gets tested releases.\nBeta gets new features sooner and may have bugs.", go: "channel" },
    { l: "Automatic Updates", v: () => S.autoUpdate, d: "Download while charging.\nYou are always asked before one is applied.", go: "auto" },
    { l: "What's New", d: () => "What changed in version " + S.version + ".",
      act() { msg("What's new in " + S.version + "\n\n• DS and DSi systems\n• Integer scaling per screen\n• Faster overlay", { top: true }); } },
    { l: "Roll Back", d: "Go back to the version before the last update.\nGames and saves are kept.",
      act() { msg("Roll back to version 0.4.2?\nEternalOS will restart.", { cancel: true, ok() { msg("Rolled back. EternalOS restarts\nwhen you close Settings."); } }); } },
  ]},
  channel: choice("Channel", "updates", "channel", "Which releases this device receives.", ["Stable", "Beta"]),
  auto: choice("Automatic Updates", "updates", "autoUpdate", "Download updates while charging.", onoff),
  switch: { kind: "menu", title: "Switch System", icon: "swap", items: OTHERS.map(m => ({
    l: "Switch to " + m, d: "Restart as a " + m + ". Save your game first:\nan open game closes without saving.",
    act() { msg("Switch to " + m + "?\nSave your game first.", { cancel: true, ok() { S.switching = m; msg("Switching to " + m + "…\nSettings closes now."); } }); } })) },
  report: { kind: "menu", title: "Report a Problem", icon: "report", items: [
    { l: "Collect Logs", primary: true, d: "Gather the system and emulator logs into one file.\nNo game data, saves or system files.",
      act() { msg("Collect the logs now?", { cancel: true, ok() { S.lastBundle = BUNDLE; msg("The logs were saved to\n" + BUNDLE, { path: true }); } }); } },
    { l: "Where Is My Report?", d: () => S.lastBundle ? "Latest report:\n" + S.lastBundle : "No report yet. Choose Collect Logs first.",
      act() { msg(S.lastBundle ? "Latest report:\n" + S.lastBundle : "No report collected yet.", { path: !!S.lastBundle }); } },
  ]},
  developer: { kind: "menu", title: "Developer", icon: "developer", items: [
    { l: "SSH over USB", v: () => S.sshUsb, d: "SSH on the USB cable's network.\nOn by default.", go: "sshusb" },
    { l: "SSH over Wi-Fi", v: () => S.sshWifi, d: "Also allow SSH on Wi-Fi. Off by default.", go: "sshwifi" },
    { l: "USB Debugging", v: () => S.adb, d: "adb over the cable. No sign-in:\nanyone with the cable gets root.", go: "adb" },
    { l: "Addresses", d: "Where to connect: ssh root@<address>.",
      act() { msg("USB  169.254.170.2" + (S.sshWifi === "ON" ? "\nWi-Fi  192.168.1.23" : ""), { top: true }); } },
    { l: "Show Password", d: "Reveal this device's SSH password.",
      act() { msg("SSH password for root:\n\n" + S.password, { top: true }); } },
    { l: "New Password", d: "Make a new random password.\nThe old one stops working.",
      act() { msg("Make a new password?", { cancel: true, ok() { S.password = Array.from({ length: 12 }, () => "abcdefghijkmnpqrstuvwxyz23456789"[Math.random() * 32 | 0]).join(""); msg("SSH password for root:\n\n" + S.password, { top: true }); } }); } },
  ]},
  sshusb: choice("SSH over USB", "developer", "sshUsb", "SSH on the USB cable's network.", onoff),
  sshwifi: choice("SSH over Wi-Fi", "developer", "sshWifi", "Also allow SSH on Wi-Fi.", onoff),
  adb: choice("USB Debugging", "developer", "adb", "No sign-in: only for your own computer.", onoff),
  about: { kind: "menu", title: "About", icon: "about", items: [
    { l: "EternalOS Version", v: () => S.version, d: () => "EternalOS " + S.version + " (" + S.channel + ")." },
    { l: "System", v: () => SYS, d: "This is the " + SYS + " system.\nName, language and the other\n" + SYS + " settings are in the " + SYS + "'s own Settings." },
    { l: "System Files", v: () => "Yours", d: () => S.files + ", added in Connect.\nThey stay on this card only." },
    { l: "Licences", d: "Open-source software and its licences.", act() { msg("EternalOS uses melonDS (GPLv3),\nBlocksDS, Linux and others.\nFull texts: /usr/share/doc", { top: true }); } },
  ]},
};

// ---- navigation ----
let stack = [{ id: "home", sel: 0 }];
let modal = null;
const cur = () => stack[stack.length - 1];
function msg(text, o = {}) { modal = { text, ...o }; }
function go(id) {
  const p = P[id], f = { id, sel: 0 };
  if (p.kind === "choice") { f.pending = S[p.key]; f.sel = Math.max(0, p.opts.findIndex(o => o.l === S[p.key])); }
  stack.push(f);
}
window.__eternalos = { S, stack: () => stack.map(f => f.id), modal: () => modal && modal.text, mode: MODE };
const VIS = 5;                       // rows that fit above the tab bar
const win = (n, sel) => Math.max(0, Math.min(n - VIS, sel - 2));   // first visible row

// ---- lower-screen layout: [{i, cls, x,y,w,h, html}] plus decorations ----
function layout() {
  const f = cur(), p = P[f.id], out = [], deco = [];
  const ic = k => IC[k] ? IC[k]("currentColor") : "";
  if (p.kind === "home" && MODE === "ds") {
    p.items.forEach((it, k) => out.push({ i: k, cls: "grid", x: 6 + (k % 2) * 124, y: 5 + Math.floor(k / 2) * 40, w: 120, h: 36, html: ic(it.icon) + `<span>${esc(it.l)}</span>` }));
  } else if (p.kind === "home") {
    // DSi Menu strip: the focused tile sits in the middle, neighbours to each side; a scroll bar below.
    const n = p.items.length;
    p.items.forEach((it, k) => {
      const d = k - f.sel; if (Math.abs(d) > 2) return;
      const c = d === 0, w = c ? 64 : 48;
      out.push({ i: k, cls: "tile" + (c ? " center" : ""), x: 128 + d * 60 - w / 2 + (d ? Math.sign(d) * 8 : 0), y: c ? 34 : 42, w, h: w, html: ic(it.icon) });
    });
    deco.push(`<div class="tname">${esc(p.items[f.sel].l)}</div>`);
    deco.push(`<div class="sbar" style="left:24px;top:146px;width:208px;height:8px"><i style="left:${f.sel * 208 / n}px;width:${208 / n}px;top:0;height:8px"></i></div>`);
  } else {
    const rows = p.kind === "choice" ? p.opts : p.items, n = rows.length, w0 = win(n, f.sel), dsi = MODE === "dsi";
    const top0 = p.kind === "choice" ? 18 : 6;
    rows.forEach((r, k) => {
      if (k < w0 || k >= w0 + VIS) return;
      const y = top0 + (k - w0) * 30;
      let cls = dsi ? "row" : "pill";
      if (r.primary) cls = "primary";
      if (p.kind === "choice" && r.l === f.pending) cls += " chosen";
      if (r.dim && r.dim()) cls += " dim";
      const icon = p.kind === "menu" && !dsi ? ic(p.icon) : "";
      out.push({ i: k, cls, x: dsi ? 4 : 10, y, w: dsi ? 236 : 236, h: 26, html: icon + esc(ev(r.l)) + (r.v ? `<span class="v">${esc(ev(r.v))}</span>` : "") });
    });
    if (p.kind === "choice") deco.push(`<div class="label">${esc(p.label)}</div>`);
    if (n > VIS) {
      if (dsi) deco.push(`<div class="sbar" style="right:3px;top:${top0}px;width:6px;height:${VIS * 30 - 4}px"><i style="left:0;width:6px;top:${w0 * (VIS * 30 - 4) / n}px;height:${VIS * (VIS * 30 - 4) / n}px"></i></div>`);
      else { if (w0 > 0) deco.push(`<div class="arrow" data-scroll="-1" style="top:2px">▲</div>`); if (w0 + VIS < n) deco.push(`<div class="arrow" data-scroll="1" style="top:146px">▼</div>`); }
    }
  }
  return { out, deco };
}

function tabs() {
  const p = P[cur().id];
  if (modal) return modal.cancel ? [["l", "Cancel", "B"], ["r", "OK", "A"]] : [["full", "OK", "A"]];
  if (p.kind === "home") return MODE === "dsi" ? [["l", "Close", "B"], ["r", "Open", "A"]] : [["full", "Close", "B"]];
  if (p.kind === "choice") return [["l", "Cancel", "B"], ["r", "OK", "A"]];
  return [["full", "Back", "B"]];
}

function render(press) {
  const f = cur(), p = P[f.id];
  const top = document.getElementById("top"), bot = document.getElementById("bot");
  bot.parentElement.parentElement.className = "device " + MODE;
  const status = `<div class="x-status">${IC.signal("currentColor")}<span>${SYS}</span><span class="sp"></span><span>12/15 10:42</span>${IC.full("currentColor")}</div>`;
  const ic = k => IC[k] ? IC[k]("currentColor") : `<img src="${ICON24}">`;
  let body;
  if (p.kind === "home" && !modal && !f.moved) {
    body = `<div class="x-hero">${MARK}<span class="name">Settings</span><span class="tag">EternalOS ${S.version} · ${SYS}</span></div>`;
  } else {
    let title = p.title, icon = p.icon, d;
    if (p.kind === "home") { const it = p.items[f.sel]; title = it.l; icon = it.icon; }
    if (modal && modal.top) d = br(modal.text);
    else if (modal) d = esc(title);
    else if (p.kind === "home") d = br(p.items[f.sel].d);
    else if (p.kind === "choice") { const o = p.opts[f.sel] || {}; d = `${br(o.d || p.desc || "")}<span class="cv">Current: <b>${esc(S[p.key])}</b></span>`; }
    else d = br(ev(p.items[f.sel].d));
    if (p.icon === "about" && !modal) d += `<div class="credit">${UPSTREAM}<span><b>Made by upstream</b><br>eternal.mu</span></div>`;
    body = `<div class="x-title">${ic(icon)}<span>${esc(title)}</span></div><div class="x-panel">${d}</div>`;
  }
  top.innerHTML = status + body;
  let area;
  if (modal && !modal.top) area = `<div class="msg" data-msg>${modal.path ? br(modal.text).replace(/(\/[^<]+)/, '<span class="path">$1</span>') : br(modal.text)}</div>`;
  else if (modal) area = `<div class="msg">Shown on the upper screen.<br>Press OK to go back.</div>`;
  else {
    const { out, deco } = layout();
    area = deco.join("") + out.map(b => {
      const cls = ["btn", b.cls, b.i === f.sel && "focus", b.i === press && "press"].filter(Boolean).join(" ");
      return `<div class="${cls}" data-i="${b.i}" style="left:${b.x}px;top:${b.y}px;width:${b.w}px;height:${b.h}px">${b.html}</div>`;
    }).join("");
  }
  bot.innerHTML = `<div class="area">${area}</div><div class="tabs">${tabs().map(([pos, l, k]) =>
    `<div class="tab ${pos} ${press === k ? "press" : ""}" data-tab="${k}"><span class="k">${k}</span>${l}</div>`).join("")}</div>`;
}

// ---- input ----
function flash(press, then) { render(press); setTimeout(() => { then && then(); render(); }, 80); }
function A(i) {
  const f = cur(), p = P[f.id];
  if (modal) { const m = modal; return flash("A", () => { modal = null; m.ok && m.ok(); }); }
  if (p.kind === "home" && MODE === "dsi" && i !== undefined && i !== f.sel) { f.sel = i; f.moved = true; return render(); }  // tap a side tile = scroll to it
  if (p.kind === "choice") {
    if (i !== undefined) { f.sel = i; f.pending = p.opts[i].l; return render(); }    // tap picks, OK confirms
    if ((p.key === "ffKey" && f.pending === S.hotkey) || (p.key === "hotkey" && f.pending === S.ffKey)) { msg("That combination is already in use."); return render(); }
    return flash("A", () => { S[p.key] = f.pending; stack.pop(); });
  }
  if (i !== undefined) f.sel = i;
  f.moved = true;
  const it = p.items[f.sel];
  flash(f.sel, () => { if (it.act) it.act(); else if (it.go && !(it.dim && it.dim())) go(it.go); });
}
function B() {
  if (modal) { if (!modal.cancel && !modal.top) return A(); return flash("B", () => { modal = null; }); }
  if (stack.length === 1) return flash("B", () => msg("Close Settings and return\nto the " + MENU + "?", { cancel: true }));
  flash("B", () => stack.pop());
}
function move(dx, dy) {
  if (modal) return;
  const f = cur(), p = P[f.id], n = (p.opts || p.items).length;
  f.moved = true;
  if (p.kind === "home" && MODE === "ds") {
    let s = f.sel + dx + dy * 2; if (dx && Math.floor(s / 2) !== Math.floor(f.sel / 2)) s = f.sel;
    if (s >= 0 && s < n) f.sel = s;
  } else if (p.kind === "home") f.sel = Math.min(n - 1, Math.max(0, f.sel + (dx || dy)));
  else if (dy) f.sel = Math.min(n - 1, Math.max(0, f.sel + dy));
  if (p.kind === "choice") f.pending = p.opts[f.sel].l;
  render();
}
bindInput({ A, B, move });
document.getElementById("bot").addEventListener("pointerdown", e => {
  const a = e.target.closest("[data-scroll]"); if (a) { e.stopPropagation(); move(0, +a.dataset.scroll * VIS); }
}, true);
// screenshot hook: ?go=page,sel[,A]
const q = new URLSearchParams(location.search).get("go");
if (q) { const [id, sel, a] = q.split(","); if (id !== "home") go(id); cur().sel = +sel || 0; cur().moved = id !== "home" || +sel > 0;
  if (P[id].kind === "choice") cur().pending = P[id].opts[cur().sel].l; if (a) { A(); setTimeout(render, 120); } }
render();
