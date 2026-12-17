// The hosted Manage page (/os/manage/, the site's simulated handheld: ?fake=1) walked the way a person finishes setup over the USB cable:
// connect, the PSP system update, the games that did not fit before the first start, Games, then the update check and the update.
// The real page only speaks WebUSB, which no headless browser has, so this runs the page's own simulated handheld (the same code path above the transport).
//   node manage-flow.mjs CONFIG.json     (env PW_PACKAGE_JSON; prints PASS/FAIL lines; writes <outDir>/manage-steps.json)
import fs from "node:fs";
import path from "node:path";
import { playwright, recorder, text } from "./lib.mjs";

const cfg = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const rec = recorder(cfg.outDir, "manage");
const { chromium } = playwright();
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: cfg.viewport ?? { width: 1100, height: 1000 } });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
let ok = true;
const step = (...a) => (ok = rec.step(...a) && ok);
const button = (name) => page.getByRole("button", { name, exact: true });
const go = async (name) => {
  if (!(await page.locator("#os-app nav").isVisible())) await page.locator("#os-app").getByRole("button", { name: /menu/i }).first().click().catch(() => {});
  await page.locator("#os-app nav").getByText(name, { exact: true }).click();
  await page.getByRole("heading", { name, exact: true }).first().waitFor({ timeout: 10000 });
};
// what the install flow left in the browser: the games that did not fit before the first start
const left = (cfg.manifest.games ?? []).filter((g) => g.size >= 900 * 1024 * 1024);
await page.addInitScript((l) => l.length && localStorage.setItem("eternalos.remainingGames", JSON.stringify(l.map((g) => ({ path: g.path, size: g.size })))), left);

try {
  const r = await page.goto(cfg.url + "/os/manage/?fake=1");
  await page.waitForSelector("#os-app", { state: "attached" });
  step("Manage page loads", r.ok(), `HTTP ${r.status()}, "${await text(page, "h1")}"`, await rec.shot(page, "start", { full: true }));
  await button("Connect device").click();
  await page.getByRole("dialog").getByText("Running EternalOS").click();
  await page.getByRole("heading", { name: "Device home", exact: true }).first().waitFor({ timeout: 10000 });
  step("connect the handheld (simulated)", true, await text(page, "#os-app h2"), await rec.shot(page, "home", { full: true }));
  // the games that did not fit
  const card = await text(page, "#remaining");
  step("the page offers the games that did not fit (kept by the install page)", left.length === 0 || /Add the remaining 1 game/.test(card), card.slice(0, 160), await rec.shot(page, "remaining", { full: true }));
  if (left.length) {
    // the page asks for the games again, because a browser does not keep file access across pages
    await page.locator("#remaining-files").setInputFiles(left.map((g) => path.join(cfg.fakeDir, g.path)));
    await page.waitForSelector("#remaining-done", { timeout: 300000 });
    step("the remaining game goes over the connection and the card goes away", (await page.getByRole("heading", { name: /Add the remaining/ }).count()) === 0 && (await page.evaluate(() => localStorage.getItem("eternalos.remainingGames"))) === null, (await text(page, "#remaining-done")).slice(0, 160), await rec.shot(page, "remaining-done", { full: true }));
  }
  // PSP system update
  const psp = cfg.manifest.homes.psp?.[0];
  if (psp) {
    const pick = page.waitForEvent("filechooser");
    await button("Add files · PSP").click();
    await (await pick).setFiles(path.join(cfg.fakeDir, "psp"));
    await page.waitForFunction(() => /PSP\s*·\s*On/.test(document.getElementById("os-app")?.innerText ?? ""), null, { timeout: 30000 }).catch(() => {});
    const homes = await text(page, "#os-app");
    step("PSP system update: Add files turns the PSP home on", /PSP\s*·\s*On/.test(homes), (homes.match(/PSP\s*·\s*\w+/) ?? [""])[0], await rec.shot(page, "psp", { full: true }));
  }
  await go("Games");
  step("Games lists the game that was added", left.length === 0 || /fake-big-game/.test(await text(page, "#os-app")), (await text(page, "#os-app")).slice(0, 200), await rec.shot(page, "games", { full: true }));
  // update check
  await go("Update");
  const upd = await text(page, "#os-app");
  step("Update shows the current and the latest version", /Current version\s*EternalOS \d/.test(upd) && /Latest version\s*EternalOS \d/.test(upd), upd.slice(0, 200), await rec.shot(page, "update", { full: true }));
  await button("Update now").click();
  await rec.shot(page, "update-confirm", { full: true });
  await button("Install update").click();
  await page.locator(".good").waitFor({ timeout: 30000 });
  step("Update now installs and the page says it is up to date", /up to date/i.test(await text(page, ".good")), await text(page, ".good"), await rec.shot(page, "update-done", { full: true }));
  const oldName = new RegExp("du" + "et\\s?os", "i");   // two pieces, so tools/rename-ids.py does not rewrite the name this checks for
  const pages = [];
  for (const route of ["/os/", "/os/start/", "/os/install/", "/os/manage/", "/os/connect/", "/os/privacy/"]) {
    await page.goto(cfg.url + route);
    const t = await text(page, "body");
    if (oldName.test(t)) pages.push(route + " says " + t.match(oldName)[0]);
  }
  step("no page says the old product name (EternalOS everywhere)", pages.length === 0, pages.join("; "));
  step("the page raised no script errors", errors.length === 0, errors.slice(0, 3).join(" | "));
} catch (e) {
  step("manage flow ran to the end", false, String(e).split("\n")[0], await rec.shot(page, "error", { full: true }));
} finally {
  rec.save(path.join(cfg.outDir, "manage-steps.json"));
  await browser.close();
}
process.exit(ok ? 0 : 1);
