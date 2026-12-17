// The post-install Connect steps against the running virtual handheld: the page the handheld serves itself, over the network transport (the bridge WebSocket on
// the forwarded port), which is the transport Connect's Wi-Fi path uses on a real RG DS.   node connect-flow.mjs CONFIG.json
// CONFIG: {url, outDir, password, homes, games:[names that must be listed], upload:{path,name}, openUpdate}. Writes <outDir>/connect-steps.json.
import fs from "node:fs";
import path from "node:path";
import { playwright, recorder, text } from "./lib.mjs";

const cfg = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const { chromium } = playwright();
const rec = recorder(cfg.outDir, "connect");
const step = rec.step;
const host = new URL(cfg.url);
const browser = await chromium.launch({ args: [`--host-resolver-rules=MAP ${host.hostname} 127.0.0.1`] });
const page = await browser.newPage({ viewport: { width: 1100, height: 1000 } });
const errors = [];
let wsOpened = false;
page.on("pageerror", (e) => errors.push(e.message));
page.on("websocket", (ws) => { if (ws.url().endsWith("/bridge")) wsOpened = true; });
const body = async () => (await page.locator("body").innerText()).replace(/\s+/g, " ");
try {
  await page.goto(cfg.url);
  await page.waitForSelector("dialog[id$='-login'] input", { timeout: 20000 }).catch(() => {});
  step("the handheld serves its own Connect page, which asks for the password it shows", (await page.locator("dialog[id$='-login'] input").count()) > 0, (await body()).slice(0, 120), await rec.shot(page, "login"));
  const input = page.locator("dialog[id$='-login'] input").first();
  await input.fill(cfg.password);
  await input.press("Enter");
  await page.waitForFunction(() => /Connected/.test(document.body.innerText), null, { timeout: 30000 }).catch(() => {});
  const t = await body();
  step("logged in; Connect says Connected over Wi-Fi (network transport, not WebUSB)", /Connected · Wi-Fi/.test(t) && wsOpened, `${/Connected[^|]{0,20}/.exec(t)?.[0] ?? t.slice(0, 80)}; websocket ${wsOpened ? "opened" : "not seen"}`, await rec.shot(page, "home"));
  const label = { ds: "DS", dsi: "DSi", "3ds": "3DS" };
  const offered = cfg.homes.filter((h) => new RegExp(`${label[h]} · On`).test(t));
  step("device home lists each home whose system files were copied as On", offered.length === cfg.homes.length, cfg.homes.map((h) => `${label[h]} ${offered.includes(h) ? "On" : "not on"}`).join(", "));
  step("device home reports free space on the card", /free of/.test(t), /[\d.]+ \w+ free of [\d.]+ \w+/.exec(t)?.[0] ?? "");
  // Games: what Connect copied to the card is what the handheld lists
  await page.locator("a:has-text('Games')").first().click();
  await page.waitForFunction(() => /\d+ games?/.test(document.body.innerText), null, { timeout: 20000 }).catch(() => {});
  const g = await body();
  const missing = cfg.games.filter((n) => !g.includes(n));
  step("Games lists every game the install copied", missing.length === 0, missing.length ? "missing " + missing.join(", ") : `${cfg.games.length} games`, await rec.shot(page, "games"));
  if (cfg.upload) {
    const before = (g.match(/(\d+) games?/) ?? [])[1];
    await page.locator("input[type=file]").first().setInputFiles(cfg.upload.path);
    await page.waitForFunction((n) => document.body.innerText.includes(n), cfg.upload.name, { timeout: 60000 }).catch(() => {});
    const after = await body();
    step("a game sent from the browser (what the remaining-games card sends) is stored and listed", after.includes(cfg.upload.name), `${cfg.upload.name}; ${before} -> ${(after.match(/(\d+) games?/) ?? [])[1]} games`, await rec.shot(page, "games-after-send"));
  }
  // Updates: the home page offers the check once the handheld knows its version
  await page.locator("a:has-text('Device home')").first().click();
  await page.waitForTimeout(1500);
  const link = page.locator("a.update-link");
  if (await link.count()) {
    await link.first().click();
    await page.waitForFunction(() => /Update/.test(document.body.innerText), null, { timeout: 30000 }).catch(() => {});
    step("Update check opens and answers", /Current|latest|Latest|unavailable|Check/.test(await body()), (await body()).replace(/.*Update/, "Update").slice(0, 160), await rec.shot(page, "update"));
  } else {
    const v = /EternalOS version \| ?([^|]*)/.exec((await page.locator("body").innerText()).replace(/\n+/g, " | "))?.[1]?.trim();
    step("Update check on the device home", "skip", `not offered: the VM has no RG DS device pack (ota.json, release file), so the handheld reports its version as "${v ?? "?"}"; the update check needs the RG DS or a pack`, await rec.shot(page, "update-missing"));
  }
  step("no script errors on the device page", errors.length === 0, errors.join("; "));
} catch (e) {
  step("connect flow ran to the end", false, e.message);
} finally {
  rec.save(path.join(cfg.outDir, "connect-steps.json"));
  await browser.close();
}
