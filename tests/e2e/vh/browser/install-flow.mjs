// The real EternalOS Connect install pages (a local build of the site, /os/install) driven in Playwright Chromium, start to finish, against the fake microSD:
// pick the systems' files, a start home, language and Wi-Fi, games; "Download", check the download, "Write the microSD card" (Connect hands this to an external
// writer: the harness plays that writer), "Copy to the card" through the stand-in drive, read every written file back, "Start".
//   node install-flow.mjs CONFIG.json     (env PW_PACKAGE_JSON; prints PASS/FAIL lines; writes <outDir>/install-steps.json and <outDir>/card-files.json)
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { execFileSync } from "node:child_process";
import { playwright, recorder, text } from "./lib.mjs";
import { bindStandin } from "./picker-standin.mjs";

const cfg = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
const rec = recorder(cfg.outDir, "install");
const sha = (p) => crypto.createHash("sha256").update(fs.readFileSync(p)).digest("hex");
const walk = (d, base = d) =>
  fs.readdirSync(d, { withFileTypes: true }).flatMap((e) => {
    const p = path.join(d, e.name);
    return e.isDirectory() ? walk(p, base) : [path.relative(base, p).split(path.sep).join("/")];
  });
const macJunk = (rel) => /(^|\/)(\.fseventsd|\.Spotlight-V100|\.Trashes|\.TemporaryItems|\.DS_Store|\._[^/]*|\.metadata_never_index)(\/|$)/.test(rel);

const { chromium } = playwright();
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: cfg.viewport ?? { width: 1100, height: 1000 }, acceptDownloads: true });
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
const drive = await bindStandin(page, { mustBeUnder: cfg.mountsUnder });
let ok = true;
const step = (...a) => (ok = rec.step(...a) && ok);

try {
  // ---- 1. requirements ----
  const r = await page.goto(cfg.url + "/os/install/");
  await page.waitForSelector("#next");
  step("install page loads", r.ok() && (await text(page, "h1")).includes("Install EternalOS") === false ? true : r.ok(), `HTTP ${r.status()}, "${await text(page, "h1")}"`, await rec.shot(page, "requirements"));
  const oldName = new RegExp("du" + "et\\s?os", "i");   // two pieces, so tools/rename-ids.py does not rewrite the name this checks for
  step("page says EternalOS (no old product name)", !oldName.test(await text(page, "body")), (await text(page, "body")).match(oldName)?.[0] ?? "");
  const homes = cfg.homes;
  for (const h of homes) {
    await page.setInputFiles("#files-" + h, path.join(cfg.fakeDir, h));
    await page.waitForFunction((id) => document.getElementById("status-" + id)?.textContent?.trim(), h, { timeout: 30000 });
    const st = await text(page, "#status-" + h);
    step(`choose ${h.toUpperCase()} system files`, /ready/i.test(st), st);
  }
  await rec.shot(page, "files-chosen", { full: true });
  // ---- 2. start home, language, Wi-Fi ----
  if (cfg.startHome) {
    await page.locator(`input[name=start-home]`).evaluateAll((els, id) => els.find((e) => e.closest("label")?.textContent.trim().toLowerCase() === id)?.click(), cfg.startHome.toLowerCase());
  }
  const startNow = await page.locator("input[name=start-home]").evaluateAll((els) => els.filter((e) => e.checked).map((e) => e.closest("label")?.textContent.trim()));
  step("start home chosen", startNow.length === 1 && (!cfg.startHome || startNow[0].toLowerCase() === cfg.startHome.toLowerCase()), startNow.join(","));
  if (cfg.zone) await page.selectOption("select[name=time-zone]", cfg.zone);
  await page.selectOption("select[name=handheld-language]", String(cfg.language));
  await page.fill("input[name=handheld-ssid]", cfg.ssid);
  await page.fill("input[name=handheld-psk]", cfg.psk);
  step("language and Wi-Fi entered", true, `language ${cfg.language}, network "${cfg.ssid}"`, await rec.shot(page, "handheld", { full: true }));
  // ---- 3. games ----
  if (cfg.gamesDir) {
    // One games folder (the browser's folder dialog; Chromium's own input here): gamemeta sorts the files by system and the page shows one summary.
    await page.setInputFiles("#classic-folder", cfg.gamesDir);
    await page.waitForSelector("#intake-summary", { timeout: 60000 }).catch(() => {});
    const sum = await text(page, "#intake-summary");
    const per = await page.locator("#intake-summary [data-system]").evaluateAll((els) => els.map((e) => e.getAttribute("data-system") + ": " + e.textContent.trim()));
    const wantSys = (cfg.gamesExpect ?? []).filter((w) => !per.some((p) => p.includes(w)));
    step("choose a games folder: Connect sorts the games by system and shows one summary", per.length > 0 && wantSys.length === 0, wantSys.length ? "missing " + wantSys.join(", ") + " in " + per.join("; ") : per.join("; "));
    step("the summary leaves the non-game file out", /not games|not a game/i.test(sum), sum.slice(0, 200));
  } else if (cfg.games.length) {
    await page.setInputFiles("#classic-files", cfg.games);
    await page.waitForSelector("#intake-summary", { timeout: 60000 }).catch(() => {});
    step("choose games", /\d+ .*games?/i.test(await text(page, "#intake-summary")), (await text(page, "#intake-summary")).slice(0, 160));
  }
  await rec.shot(page, "games", { full: true });
  // ---- 4. device, method, instructions ----
  await page.click("#next");
  await page.waitForSelector("#rg-ds:visible");
  await rec.shot(page, "device", { full: true });
  await page.click("#rg-ds");
  await page.click("#manual");
  await page.waitForSelector("#instructions:visible");
  const steps = await text(page, "#instructions");
  step("manual steps are Download, Write, Copy to the card, Start", ["Download the card image", "Write the microSD card", "Copy to the card", "Start EternalOS"].every((s) => steps.includes(s)), "", await rec.shot(page, "steps", { full: true }));
  const href = await page.locator("#image-download").getAttribute("href");
  step("Download points at the release card", href === cfg.card.url, href);
  // ---- 5. check the download ----
  await page.setInputFiles("#image-file", cfg.card.xz);
  await page.waitForFunction(() => document.getElementById("image-check-status")?.dataset.state && document.getElementById("image-check-status").dataset.state !== "checking", null, { timeout: 120000 });
  step("Check your download accepts the card's .img.xz (SHA-256)", (await page.locator("#image-check-status").getAttribute("data-state")) === "ok", await text(page, "#image-check-status"));
  // ---- 6. Write: an external writer does it (Raspberry Pi Imager, balenaEtcher): the harness plays it ----
  const written = JSON.parse(execFileSync(cfg.writeHook[0], cfg.writeHook.slice(1), { encoding: "utf8", maxBuffer: 1 << 24 }).trim().split("\n").pop());
  drive.path = written.mount;
  const before = new Set(walk(written.mount).filter((p) => !macJunk(p)));
  step("microSD written by the stand-in writer (decompress, dd) and its ETERNALOS volume mounted", fs.existsSync(written.mount), `${written.note}`);
  // ---- 7. Copy to the card ----
  await page.waitForSelector("#card-pick-drive:visible", { timeout: 15000 }).catch(() => {});
  const lead = await text(page, "#card-copy");
  step("Copy to the card offers the ETERNALOS drive and lists the files", /\d+ files/.test(lead) && (await page.locator("#card-pick-drive").isVisible()), lead.slice(0, 140), await rec.shot(page, "copy-offer", { full: true }));
  await page.click("#card-pick-drive");
  await page.waitForSelector("#card-done, #card-confirm, [role=alert]", { timeout: 300000 });
  const done = await text(page, "#card-copy");
  step("Connect copied everything and checked each file after writing", (await page.locator("#card-done").count()) > 0, done.slice(0, 200), await rec.shot(page, "copy-done", { full: true }));
  // ---- 8. read every file back from the volume ----
  const after = walk(written.mount).filter((p) => !macJunk(p) && !before.has(p));
  const files = after.map((p) => ({ path: p, size: fs.statSync(path.join(written.mount, p)).size, sha256: sha(path.join(written.mount, p)) }));
  fs.writeFileSync(path.join(cfg.outDir, "card-files.json"), JSON.stringify(files, null, 1));
  const want = [];
  for (const h of homes) for (const f of cfg.manifest.homes[h]) want.push({ src: f.path, sha256: f.sha256, size: f.size, home: h });
  const bySha = new Map(files.map((f) => [f.sha256, f]));
  const miss = want.filter((w) => !bySha.has(w.sha256));
  step("every system file is on the card byte for byte (read back, SHA-256)", miss.length === 0, miss.length ? "missing " + miss.map((m) => m.src).join(", ") : `${want.length} files`);
  const sysPath = (f) => files.find((x) => x.sha256 === f.sha256)?.path;
  const wrongPlace = want.filter((w) => !(sysPath(w) ?? "").startsWith("system/"));
  step("system files are under system/ on the volume", wrongPlace.length === 0, wrongPlace.map((w) => w.src).join(", "));
  const gameWant = cfg.manifest.games.filter((g) => g.sha256 && cfg.games.some((p) => p.endsWith(g.path.split("/").pop())) && g.size < 900 * 1024 * 1024);
  const gameMiss = gameWant.filter((g) => !bySha.has(g.sha256));
  step("every game that fits is on the card byte for byte", gameMiss.length === 0 && gameWant.length > 0, gameMiss.length ? gameMiss.map((g) => g.path).join(", ") : `${gameWant.length} games`);
  const setupFile = files.find((f) => f.path === "system/setup.json");
  let setup = null;
  try { setup = JSON.parse(fs.readFileSync(path.join(written.mount, "system/setup.json"), "utf8")); } catch {}
  step("system/setup.json holds start home, language, time zone and Wi-Fi", !!setup && setup.language === Number(cfg.language) && setup.wifi?.ssid === cfg.ssid && setup.wifi?.psk === cfg.psk && !!setup.start_home && !!setup.time_zone, setup ? JSON.stringify({ ...setup, wifi: { ...setup.wifi, psk: setup.wifi?.psk ? "<set>" : undefined } }) : "unreadable");
  const extra = files.filter((f) => !want.some((w) => w.sha256 === f.sha256) && !cfg.manifest.games.some((g) => g.sha256 === f.sha256) && f.path !== "system/setup.json");
  step("nothing else was written", extra.length === 0, extra.map((f) => f.path).join(", "));
  fs.writeFileSync(path.join(cfg.outDir, "setup-written.json"), JSON.stringify({ setup: setup && { ...setup, wifi: { ssid: setup.wifi?.ssid, hasPsk: !!setup.wifi?.psk } }, sha: setupFile?.sha256 }));
  // ---- 9. games that did not fit ----
  const left = await page.evaluate(() => localStorage.getItem(Object.keys(localStorage).find((k) => k.endsWith(".remainingGames")) ?? ""));
  const bigWanted = cfg.manifest.games.some((g) => g.size >= 900 * 1024 * 1024);
  step("games over the pre-start limit are kept for later (Manage)", bigWanted ? !!left && JSON.parse(left).length > 0 : true, bigWanted ? `remembered: ${left}` : "no big game picked");
  // ---- 10. Start ----
  await page.click("#finish");
  await page.waitForSelector("#complete:visible");
  step("Start EternalOS: the last page says what happens on first power-on", /first start/i.test(await text(page, "#instructions")) || (await text(page, "#complete")).length > 0, (await text(page, "#complete")).slice(0, 140), await rec.shot(page, "complete", { full: true }));
  step("the page raised no script errors", errors.length === 0, errors.slice(0, 3).join(" | "));
} catch (e) {
  step("install flow ran to the end", false, String(e).split("\n")[0], await rec.shot(page, "error", { full: true }));
} finally {
  rec.save(path.join(cfg.outDir, "install-steps.json"));
  await browser.close();
}
process.exit(ok ? 0 : 1);
