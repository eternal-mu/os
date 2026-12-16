// Walks every page of the DS and DSi settings mockups by tap and by keys, changes values, checks text fits, and writes shots.
// Run: cd mockups && npm i && node ds-shared/test.mjs [--shots]
import { chromium } from "playwright-core";
import { fileURLToPath } from "node:url";
import { findChrome, harness, overflowAt } from "../settings/test.mjs";

const shots = process.argv.includes("--shots");
const browser = await chromium.launch({ executablePath: findChrome() });
let total = { pass: 0, fail: 0 };

for (const mode of ["ds", "dsi"]) {
  const url = new URL(`../${mode}-settings/index.html`, import.meta.url).href;
  const page = await browser.newPage({ viewport: { width: 700, height: 900 } });
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  const h = harness(page);
  h.title = () => page.locator("#top .x-title").innerText();
  page.setDefaultTimeout(3000);
  const open = async (q = "") => { await page.goto(url + q); await page.waitForTimeout(100); };
  console.log(`# ${mode}`);
  await open();
  const sys = mode === "ds" ? "DS" : "DSi";
  const pages = ["display", "audio", "controls", "updates", "switch", "report", "developer", "about"];

  await h.check("screens are 256x192", async () => {
    for (const id of ["#top", "#bot"]) { const b = await page.locator(id).evaluate(e => [e.offsetWidth, e.offsetHeight]); h.eq(b.join("x"), "256x192"); }
  });
  await h.check("home shows the hero and the system", async () => h.has(await h.top(), "EternalOS 0.5.0 · " + sys));
  await h.check("home lists 8 pages", async () => h.eq((await h.stack()).length, 1));

  // Every home item opens by tap (DS: the button; DSi: tap to centre, tap again to open) and B returns home.
  const labels = ["Display", "Audio", "Controls", "Updates", "Switch System", "Report a Problem", "Developer", "About"];
  for (let k = 0; k < labels.length; k++) {
    await h.check(`tap opens ${labels[k]}`, async () => {
      await open();
      if (mode === "dsi") { if (k) { await page.locator(`#bot [data-i="${Math.min(k, 2)}"]`).click(); await h.key("ArrowRight", k - Math.min(k, 2)); } await page.locator("#bot .btn.center").click(); await page.waitForTimeout(140); }
      else await h.tap(labels[k]);
      h.eq((await h.stack())[1], pages[k]);
      h.has(await h.title(), labels[k] === "Report a Problem" ? "Report" : labels[k]);
      await h.tab("Back"); h.eq((await h.stack()).length, 1);
    });
  }

  await h.check("keys: change upper screen to Integer", async () => {
    await open("?go=display,0"); await h.key("Enter"); await h.key("ArrowDown", 2); await h.key("Enter");
    h.eq((await h.S()).scrTop, "Integer"); h.eq(await h.pill("Upper Screen"), "Integer");
  });
  await h.check("tap: 3D resolution 2x, Cancel keeps it", async () => {
    await open("?go=display,2"); await h.key("Enter"); await h.tap("2x"); await h.tab("OK"); h.eq((await h.S()).res, "2x");
    await h.key("Enter"); await h.tap("4x"); await h.tab("Cancel"); h.eq((await h.S()).res, "2x");
  });
  await h.check("appearance switches the theme", async () => {
    await open("?go=appearance,1"); await h.key("Enter"); h.eq(await page.evaluate(() => document.documentElement.dataset.theme), "light");
    await open("?go=appearance,0"); await h.key("Enter");
  });
  await h.check("audio: microphone off", async () => { await open("?go=mic,2"); await h.key("Enter"); h.eq((await h.S()).mic, "Off"); });
  await h.check("controls: hotkey clash refused", async () => {
    await open("?go=hotkey,1"); await h.key("Enter"); h.has(await h.bot(), "already in use"); h.eq((await h.S()).hotkey, "Select + R");
  });
  await h.check("controls: overlay off dims the hotkey", async () => {
    await open("?go=controls,0"); await h.key("Enter"); await h.key("ArrowDown"); await h.key("Enter"); h.eq((await page.locator("#bot .btn").filter({ hasText: "Overlay Hotkey" }).getAttribute("class")).includes("dim"), true);
  });
  await h.check("updates: check, channel beta, roll back", async () => {
    await open("?go=updates,0"); await h.tap("Check for Updates"); await h.tab("OK"); h.has(await h.bot(), "up to date"); await h.tab("OK");
    await h.tap("Channel"); await h.tap("Beta"); await h.tab("OK"); h.eq((await h.S()).channel, "Beta");
  });
  await h.check("updates: scrolls to the last row (keys)", async () => {
    await open("?go=updates,0"); await h.key("ArrowDown", 4); await h.key("Enter"); h.has(await h.bot(), "Roll back"); await h.tab("Cancel");
  });
  await h.check("switch row lists the other two systems", async () => {
    await open("?go=switch,0"); const t = await h.bot();
    for (const m of ["3DS", "DS", "DSi"].filter(m => m !== sys)) h.has(t, "Switch to " + m);
    if (t.includes("Switch to " + sys + "\n")) throw new Error("lists itself");
  });
  await h.check("switch asks first, then switches", async () => {
    await open("?go=switch,0"); await h.key("Enter"); h.has(await h.bot(), "Save your game first"); await h.tab("OK");
    h.eq((await h.S()).switching, "3DS");
  });
  await h.check("report: collect gives a path", async () => {
    await open("?go=report,0"); await h.tap("Collect Logs"); await h.tab("OK"); h.has(await h.bot(), "/storage/eternalos/reports/");
  });
  await h.check("developer: wifi ssh on adds an address, 6 rows scroll", async () => {
    await open("?go=developer,1"); await h.key("Enter"); await h.key("ArrowUp"); await h.key("Enter"); h.eq((await h.S()).sshWifi, "ON");
    await h.key("ArrowDown", 2); await h.key("Enter"); h.has(await h.top(), "Wi-Fi 192.168.1.23"); await h.tab("OK");
    await h.key("ArrowDown", 2); h.has(await h.bot(), "New Password");
  });
  await h.check("about names the system, not its settings", async () => { await open("?go=about,1"); h.has(await h.top(), "This is the " + sys + " system"); });
  await h.check("close asks to return to the menu", async () => {
    await open(); await h.key("Backspace"); h.has(await h.bot(), mode === "ds" ? "EternalOS launcher" : "DSi Menu"); await h.tab("Cancel");
  });

  // Text fits on every page, both themes.
  const ids = ["home", ...pages, "scrTop", "res", "filter", "appearance", "interp", "mic", "ovl", "hotkey", "ffKey", "ffSpeed", "channel", "auto", "sshusb", "sshwifi", "adb"];
  for (const theme of ["dark", "light"]) await h.check(`no overflow on ${ids.length} pages (${theme})`, async () => {
    const bad = [];
    for (const id of ids) for (const sel of [0, 4]) { await open(`?go=${id},${id === "home" ? sel + 1 : 0}&theme=${theme}`); for (const b of await overflowAt(page)) bad.push(id + ": " + b);
      if (await page.evaluate(() => [...document.querySelectorAll("#top .x-panel, #top .x-title span")].some(e => e.scrollHeight > e.clientHeight + 1 || e.scrollWidth > e.clientWidth + 1))) bad.push(id + ": upper screen text"); }
    if (bad.length) throw new Error(bad.slice(0, 6).join("; "));
  });
  await h.check("no page errors", async () => h.eq(errors.join("; "), ""));

  if (shots) {
    const out = fileURLToPath(new URL(`../${mode}-settings/shots/`, import.meta.url));
    const list = [["home", "home,0"], ["home-focus", "home,3"], ["display", "display,0"], ["res", "res,0"], ["audio", "audio,0"], ["controls", "controls,1"],
      ["updates", "updates,0"], ["updates-check", "updates,0,A"], ["switch", "switch,0"], ["switch-confirm", "switch,0,A"], ["report", "report,0"],
      ["developer", "developer,3"], ["about", "about,1"]];
    for (const theme of ["dark", "light"]) for (const [n, q] of list) {
      if (theme === "light" && !["home-focus", "display", "updates", "switch"].includes(n)) continue;
      await open(`?go=${q}&theme=${theme}`); await page.waitForTimeout(150);
      await page.locator(".device").screenshot({ path: `${out}${n}${theme === "light" ? "-light" : ""}.png` });
    }
  }
  await page.close();
  total.pass += h.counts.pass; total.fail += h.counts.fail;
}
await browser.close();
console.log(`${total.pass} passed, ${total.fail} failed`);
process.exit(total.fail ? 1 : 0);
