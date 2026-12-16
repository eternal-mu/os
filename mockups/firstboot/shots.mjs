// Regenerates the first-boot review PNGs and a gallery. Run: cd mockups && node firstboot/shots.mjs
import { findChrome } from "../settings/test.mjs";
import { chromium } from "playwright-core";
import { writeFileSync } from "node:fs";

export const STATES = {
  "welcome": ["welcome", "Welcome"], "language": ["language,0", "Language"], "language-3": ["language,5", "Language, page 2"], "language-light": ["language,3&theme=light", "Language, light"],
  "wifi": ["wifi,0", "Wi-Fi networks"], "wifi-off": ["wifi&wifi=off", "Wi-Fi off"], "wifipw": ["wifipw&net=0", "Wi-Fi password"], "wifipw-typed": ["wifipw&net=0&pw=hunter2", "Wi-Fi password typed"],
  "wifi-connected": ["wifipw&net=0&pw=hunter2&modal=ok", "Connected"], "wifi-failed": ["wifipw&net=0&modal=fail", "Wrong password"],
  "tz": ["tz", "Time zone (detected)"], "tz-manual": ["tz,1&auto=0&wifi=off", "Time zone (manual)"], "tzlist": ["tzlist,4", "Choose time zone"],
  "files-none": ["files&files=none", "System files: none"], "files-3ds": ["files,3&files=3ds", "System files: 3DS found"], "files-all": ["files,3&files=all", "System files: all found"],
  "files-usb": ["files&files=none&modal=usb", "How: USB"], "files-card": ["files&files=none&modal=card", "How: card"],
  "setup": ["setup&files=3ds", "Setting up"], "done": ["done&files=3ds", "Done"], "done-light": ["done&files=all&theme=light", "Done, light"],
  "files-nostorage": ["files&files=none&storage=off", "Files step, card storage not mounted"], "missing-nostorage": ["missing&files=none&storage=off", "Missing screen, card storage not mounted"],
  "missing": ["missing&files=none", "Missing-files screen (any later boot)"], "missing-light": ["missing&files=none&theme=light", "Missing-files screen, light"],
};
if (import.meta.url === `file://${process.argv[1]}`) {
  const b = await chromium.launch({ executablePath: findChrome() });
  const p = await b.newPage({ viewport: { width: 900, height: 1100 } });
  const cards = [];
  for (const [id, [go, label]] of Object.entries(STATES)) {
    await p.goto(new URL("index.html?go=" + go, import.meta.url).href);
    await p.locator("#bot").waitFor({ state: "visible" }); await p.waitForTimeout(60);
    await p.screenshot({ path: new URL("shots/" + id + ".png", import.meta.url).pathname });
    cards.push(`<figure><a href="${id}.png"><img loading="lazy" src="${id}.png" alt="${label}"></a><figcaption><a href="../index.html?go=${go}">${label}</a></figcaption></figure>`);
  }
  writeFileSync(new URL("shots/index.html", import.meta.url), `<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EternalOS · first-boot previews</title>
<link rel="stylesheet" href="../../eternalos-shared/applet.css">
<style>body{max-width:1460px;margin:auto}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:20px;width:100%}
figure{margin:0;padding:10px;background:var(--surface);border-radius:14px}img{width:100%;border-radius:8px}figcaption{padding-top:8px;font-size:13px}a{color:var(--lilac)}</style>
<h1 style="font:600 28px Outfit">First-boot setup</h1><main>${cards.join("")}</main>`);
  await b.close(); console.log(cards.length + " shots");
}
