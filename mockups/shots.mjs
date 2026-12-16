// Regenerate both review galleries and their PNGs, including the new mockup-only screens.
import { findChrome } from "./settings/test.mjs";
import { chromium } from "playwright-core";
import { writeFileSync } from "node:fs";

const screens = {
  settings: {
    "home-0":"Settings", "games-0":"Game options", "defaults-0":"Game defaults",
    "mode-1":"Screen mode", "res-2":"Internal resolution", "filter-1":"Texture filtering",
    "fast-0":"Fast forward", "speed-2":"Speed", "hold-1":"Hold key",
    "states-0":"Save states", "autoSave-1":"Auto-save on quit", "library-0":"Saved games",
    "slots0-0":"State slots", "slots0-0-a":"Delete a state", "overlay-0":"Overlay",
    "hotkey-2":"Overlay hotkey", "rows-0":"Quick rows", "group0-0":"Play controls",
    "group1-1":"Display and audio", "group2-0":"System", "appearance-0":"Appearance",
    "appearance-1-light":"Light appearance", "screen-0":"Screen", "scrTop-1":"Upper screen",
    "home-2":"Screen tile", "home-2-light":"Screen tile in light mode",
    "updates-0":"Updates", "updates-0-a":"Check for updates", "channel-1":"Channel",
    "auto-0":"Automatic updates", "auto-0-light":"Automatic updates in light mode",
    "report-0":"Report a problem", "report-1-a":"Report location",
    "developer-0":"Developer", "developer-3-a":"SSH password", "developer-4-a":"New password", "sshwifi-1":"SSH over Wi-Fi", "home-5":"Developer tile",
    "about-0":"About", "about-2-a":"Licences"
  },
  overlay: {
    "0-0":"Resume and state controls", "0-1-a":"Save state", "0-2-a":"Load state", "0-3-a":"Fast forward on",
    "1-0":"Screenshot, brightness and volume", "1-0-a":"Screenshot saved", "2-0":"Display controls",
    "2-0-a":"Screen mode", "2-1-a":"Internal resolution", "2-2-a":"Swap screens",
    "3-0":"System controls", "3-1-a":"Sleep", "3-2-a":"Return to HOME",
    "0-1":"Save state row", "0-1-light":"Light theme", "closed":"Resumed"
  }
};
const b = await chromium.launch({ executablePath:findChrome() });
const p = await b.newPage({viewport:{width:900,height:1180}});
for (const [dir,states] of Object.entries(screens)) {
  const shots = new URL(dir+"/shots/",import.meta.url);
  const cards = [];
  for (const [id,label] of Object.entries(states)) {
    const go = id.replace("-light","&theme=light").replaceAll("-",",");
    await p.goto(new URL(dir+"/index.html?go="+go,import.meta.url).href);
    await p.waitForTimeout(id.endsWith("-a") ? 210 : 50);
    await p.locator("#bot").waitFor({state:"visible"});
    await p.screenshot({path:new URL(id+".png",shots).pathname});
    cards.push(`<figure><a href="${id}.png"><img loading="lazy" src="${id}.png" alt="${label}"></a><figcaption><a href="../?go=${go}">${label}</a></figcaption></figure>`);
  }
  const other=dir==="settings"?"overlay":"settings";
  writeFileSync(new URL("index.html",shots),`<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EternalOS · ${dir} previews</title>
<link rel="stylesheet" href="../../eternalos-shared/applet.css">
<style>body{max-width:1460px;margin:auto}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,320px),1fr));gap:20px;width:100%}
h1{font:600 28px Outfit}figure{margin:0;padding:10px;background:var(--surface);border-radius:14px}
img{width:100%;aspect-ratio:900/1180;border-radius:9px}a{color:var(--lilac);text-decoration:none}figcaption{padding:8px}a:hover{text-decoration:underline}</style>
<h1>EternalOS · ${dir} previews</h1>
<nav><a href="../">Open interactive preview</a> · <a id="other" href="../../${other}/shots/">See ${other} previews</a></nav>
<main>${cards.join("\n")}</main>
<script>if(location.pathname.includes("/eternalos-"))document.getElementById("other").href="../../eternalos-${other}/shots/"</script>
</html>\n`);
}
await b.close();
