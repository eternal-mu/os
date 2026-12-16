// Walks every page of the settings mockup by tap and by keys, changes each value and checks what is shown.
// Run: cd mockups && npm i && node settings/test.mjs   (CHROME=/path/to/chromium to pick a binary)
import { chromium } from "playwright-core";
import { fileURLToPath } from "node:url";
import { existsSync, readdirSync } from "node:fs";
import { homedir } from "node:os";

export function findChrome() {
  if (process.env.CHROME) return process.env.CHROME;
  const base = homedir() + "/.cache/ms-playwright";
  const dirs = existsSync(base) ? readdirSync(base).filter(d => d.startsWith("chromium")).sort().reverse() : [];
  for (const d of dirs) for (const p of ["chrome-headless-shell-linux64/chrome-headless-shell", "chrome-linux64/chrome", "chrome-linux/chrome"])
    if (existsSync(`${base}/${d}/${p}`)) return `${base}/${d}/${p}`;
  return undefined; // let playwright find its own
}

// Tiny harness shared with the overlay walk.
export function harness(page) {
  let pass = 0, fail = 0;
  const settle = () => page.waitForTimeout(140);
  const h = {
    async check(name, fn) {
      try { const r = await fn(); if (r === false) throw new Error("returned false"); pass++; console.log("  ok   " + name); }
      catch (e) { fail++; console.log("  FAIL " + name + ": " + e.message); }
    },
    eq(a, b) { if (a !== b) throw new Error(`expected ${JSON.stringify(b)}, got ${JSON.stringify(a)}`); },
    has(s, sub) { if (!String(s).includes(sub)) throw new Error(`expected ${JSON.stringify(sub)} in ${JSON.stringify(s)}`); },
    async tap(text) { await page.locator("#bot .btn, #bot [data-i]").filter({ hasText: text }).first().click(); await settle(); },
    async tab(text) { await page.locator("#bot .tab").filter({ hasText: text }).click(); await settle(); },
    async key(k, n = 1) { for (let i = 0; i < n; i++) { await page.keyboard.press(k); await settle(); } },
    top: () => page.locator("#top").innerText(),
    bot: () => page.locator("#bot").innerText(),
    title: () => page.locator("#top .title").innerText().catch(() => ""),
    S: () => page.evaluate(() => window.__eternalos.S),
    stack: () => page.evaluate(() => window.__eternalos.stack()),
    pill: (label) => page.locator("#bot .btn").filter({ hasText: label }).first().locator(".v").innerText(),
    tabs: async () => (await page.locator("#bot .tab").allInnerTexts()).map(s => s.split("\n").pop()),
    get counts() { return { pass, fail }; },
  };
  return h;
}

// Every text run must sit inside its box (button, tab, panel, label, message) on both screens.
export async function overflowAt(page) {
  return page.evaluate(() => {
    const bad = [];
    const boxes = document.querySelectorAll("#top .title, #top .panel, #top .hero, #top .ver, #top .status, #bot .btn, #bot .tab, #bot .label, #bot .msg, #bot .pagedots i, .fps, .hint span");
    for (const box of boxes) {
      const r = box.getBoundingClientRect(), scr = box.closest(".scr").getBoundingClientRect();
      const w = document.createTreeWalker(box, NodeFilter.SHOW_TEXT);
      for (let n; (n = w.nextNode());) {
        if (!n.textContent.trim()) continue;
        const rg = document.createRange(); rg.selectNodeContents(n);
        for (const q of rg.getClientRects()) {
          const tol = 0.75;
          if (q.left < r.left - tol || q.right > r.right + tol || q.top < r.top - tol || q.bottom > r.bottom + tol ||
              q.right > scr.right + tol || q.bottom > scr.bottom + tol)
            bad.push(`${box.className}: "${n.textContent.trim().slice(0, 30)}"`);
        }
      }
      if (box.scrollWidth > box.clientWidth + 1 && getComputedStyle(box).overflow !== "visible") bad.push(`${box.className}: scrolls`);
    }
    return [...new Set(bad)];
  });
}
export const SETTINGS_STATES = ["home,0", "home,1", "home,2", "home,4", "home,5", "updates,0", "updates,0,a", "updates,3,a", "updates,4,a", "channel,1", "auto,0",
  "overlay,0", "overlay,1", "ovl,0", "hotkey,2", "screen,0", "screen,2", "appearance,0", "appearance,1", "scrTop,1", "scrBot,2", "res,0", "res,4",
  "report,0", "report,0,a", "report,1", "report,1,a", "developer,0", "developer,2", "developer,2,a", "developer,3,a", "developer,4,a", "developer,5,a", "sshusb,0", "sshwifi,1", "adb,0", "adb,1", "about,0", "about,1", "about,2", "about,2,a"];
SETTINGS_STATES.push("home,6","games,0","defaults,1","mode,2","filter,1","fast,0","speed,2","hold,1",
  "states,1","autoSave,1","library,0","slots0,0","slots0,0,a","slots1,2","slots2,1","overlay,2","overlay,3","rows,0",
  ...[0,1,2].flatMap(g=>[0,1,2,3].map(i=>`group${g},${i}`)));
export const OVERLAY_STATES = [ ...[4,4,3,3].flatMap((n,g)=>Array.from({length:n},(_,i)=>`${g},${i}`)),
  "0,1,a","0,2,a","0,3,a","1,0,a","2,0,a","2,1,a","2,2,a","3,1,a","3,2,a","closed"];
export async function sweepOverflow(page, url, states, h, label) {
  for (const theme of ["dark", "light"]) for (const s of [1, 2]) {
    const bad = [];
    for (const st of states) {
      await page.goto(`${url}?go=${st}&theme=${theme}`);
      await page.evaluate(z => document.documentElement.style.setProperty("--s", z), s);
      await page.waitForTimeout(st.endsWith(",a") ? 165 : 15);
      for (const b of await overflowAt(page)) bad.push(`${st}: ${b}`);
    }
    await h.check(`${label}: no text overflows its box (${theme}, ${s}x, ${states.length} states)`, async () => { if (bad.length) throw new Error(bad.slice(0, 6).join(" | ")); });
  }
}

export async function walkSettings(page, url) {
  const h = harness(page);
  await page.goto(url);
  console.log("settings: by tap");
  await h.check("home shows the hero and Close", async () => { h.has(await h.top(), "Settings"); h.has((await h.tabs()).join(), "Close"); });
  await h.tab("Close");
  await h.check("Close asks before leaving", async () => h.has(await h.bot(), "return\nto the HOME Menu"));
  await h.tab("Cancel");
  await h.check("Cancel stays on home", async () => h.eq((await h.stack()).join(), "home"));

  for (const [tile, title] of [["Updates", "Updates"], ["Overlay", "Overlay"], ["Screen", "Screen"],
    ["Internal", "Internal Resolution"], ["Report", "Report a Problem"], ["About", "About"]]) {
    await h.tap(tile);
    await h.check(`tile ${tile} opens ${title}`, async () => h.eq(await h.title(), title));
    await h.tab(title === "Internal Resolution" ? "Cancel" : "Back");
    await h.check(`back from ${title} to home`, async () => h.eq((await h.stack()).join(), "home"));
  }

  // Updates
  await h.tap("Updates");
  await h.tap("Update Channel"); await h.tap("Beta");
  await h.check("channel: tapped option is highlighted before OK", async () => h.eq(await page.locator("#bot .opt.chosen").innerText(), "Beta"));
  await h.check("channel: not saved before OK", async () => h.eq((await h.S()).channel, "Stable"));
  await h.tab("OK");
  await h.check("channel: Beta shown on the list", async () => h.eq(await h.pill("Update Channel"), "Beta"));
  await h.tap("Automatic Updates"); await h.tap("OFF"); await h.tab("OK");
  await h.check("auto updates: OFF shown", async () => h.eq(await h.pill("Automatic Updates"), "OFF"));
  await h.tap("Check for Updates");
  await h.check("check: confirm dialog with Cancel/OK", async () => { h.has(await h.bot(), "check for an update?"); h.eq((await h.tabs()).join(), "Cancel,OK"); });
  await h.tab("OK");
  await h.check("check: up to date on the Beta channel", async () => h.has(await h.bot(), "Beta channel"));
  await h.tab("OK");
  await h.tap("What's New");
  await h.check("what's new: changelog on the upper screen", async () => h.has(await h.top(), "What's new in"));
  await h.tab("OK");
  await h.tap("Roll Back");
  await h.check("roll back: asks first", async () => h.has(await h.bot(), "Roll back to version"));
  await h.tab("Cancel");
  await h.check("roll back: Cancel returns to Updates", async () => h.eq(await h.title(), "Updates"));
  await h.tab("Back");

  // Overlay
  await h.tap("Overlay"); await h.tap("Overlay");
  await h.tap("OFF"); await h.tab("OK");
  await h.check("overlay: OFF shown", async () => h.eq(await h.pill("Overlay"), "OFF"));
  await h.check("overlay: hotkey dimmed while off", async () => h.has(await page.locator("#bot .btn").filter({ hasText: "Hotkey" }).getAttribute("class"), "dim"));
  await h.tap("Hotkey");
  await h.check("overlay: dimmed hotkey does not open", async () => h.eq(await h.title(), "Overlay"));
  await h.tap("Overlay"); await h.tap("ON"); await h.tab("OK");
  await h.tap("Hotkey"); await h.tap("Start + Select"); await h.tab("OK");
  await h.check("overlay: hotkey Start + Select shown", async () => h.eq(await h.pill("Hotkey"), "Start + Select"));
  await h.tab("Back");

  // Screen
  await h.tap("Screen");
  await h.check("appearance defaults to Dark", async () => h.eq(await h.pill("Appearance"), "Dark"));
  await h.tap("Appearance"); await h.tap("Light"); await h.tab("Cancel");
  await h.check("cancel keeps Dark", async () => h.eq(await h.pill("Appearance"), "Dark"));
  const quick = await page.context().newPage();
  await quick.goto(new URL("../overlay/index.html",url).href);
  for (const theme of ["Light", "Dark"]) {
    await h.tap("Appearance"); await h.tap(theme); await h.tab("OK");
    await h.check("appearance applies " + theme, async () => {
      h.eq(await h.pill("Appearance"), theme);
      h.eq(await page.evaluate(() => document.documentElement.dataset.theme), theme.toLowerCase());
    });
    await h.check("overlay follows " + theme, async () => {
      await quick.waitForFunction(t => document.documentElement.dataset.theme === t, theme.toLowerCase(), {timeout: 2000});
    });
  }
  await quick.close();
  await h.tap("Upper Screen"); await h.tap("Fill"); await h.tab("OK");
  await h.tap("Lower Screen"); await h.tap("Integer"); await h.tab("OK");
  await h.check("screen: upper Fill, lower Integer", async () => { h.eq(await h.pill("Upper Screen"), "Fill"); h.eq(await h.pill("Lower Screen"), "Integer"); });
  await h.tab("Back");

  // Internal resolution
  await h.tap("Internal"); await h.tap("3x"); await h.tab("Cancel");
  await h.check("res: Cancel keeps Auto", async () => h.eq((await h.S()).res, "Auto"));
  await h.tap("Internal"); await h.tap("2x");
  await h.check("res: upper screen explains the focused option", async () => h.has(await h.top(), "800x480"));
  await h.tab("OK");
  await h.check("res: 2x saved", async () => h.eq((await h.S()).res, "2x"));

  // Report a problem
  await h.tap("Report");
  await h.check("report: category and screenshots default", async () => { h.eq(await h.pill("Category"), "Bug"); h.eq(await h.pill("Include Screenshots"), "ON"); h.eq(await h.pill("Waiting to Send"), "None"); });
  await h.tap("Category"); await h.tap("Crash"); await h.tab("OK");
  await h.check("report: category saved", async () => h.eq((await h.S()).repCat, "Crash"));
  await h.tap("Send Report"); await h.tab("OK");
  await h.check("report: sent shows the code", async () => h.has(await h.top(), "KR-7QMC-2XHD"));
  await h.tab("OK");
  await h.tab("Back");

  // About
  await h.tap("About");
  await h.check("about: version and device", async () => { h.eq(await h.pill("System Version"), "0.4.2"); h.eq(await h.pill("Device"), "RG DS"); });
  await h.tap("Software Licences");
  await h.check("about: licences", async () => h.has(await h.top(), "GPLv2"));
  await h.tab("OK"); await h.tab("Back");

  await h.tap("Overlay"); await h.tap("Game options"); await h.tap("Game defaults");
  for(const [row,v] of [["Screen mode","Integer"],["Internal resolution","3x"],["Texture filtering","Nearest"]]){
    await h.tap(row); await h.tap(v); await h.tab("OK");
    await h.check(row+" saved",async()=>h.eq(await h.pill(row),v));
  }
  await h.tab("Back"); await h.tap("Fast forward");
  await h.tap("Speed"); await h.tap("Unlimited"); await h.tab("OK");
  await h.check("unlimited speed",async()=>h.eq(await h.pill("Speed"),"Unlimited"));
  await h.tap("Hold key"); await h.tap("Start + Select"); await h.tab("OK");
  await h.check("reserved buttons cannot collide", async()=>h.has(await h.bot(),"already in use"));
  await h.tab("OK"); await h.tap("Select + R"); await h.tab("OK");
  await h.check("hold key saved",async()=>h.eq(await h.pill("Hold key"),"Select + R"));
  await h.tab("Back"); await h.tap("Save states");
  await h.check("auto-save defaults off",async()=>h.eq(await h.pill("Auto-save"),"OFF"));
  await h.tap("Auto-save"); await h.tap("ON"); await h.tab("OK");
  await h.check("auto-save enabled",async()=>h.eq(await h.pill("Auto-save"),"ON"));
  await h.tap("Saved games"); await h.tap("Game 2");
  await h.tap("Slot 1"); await h.tab("Cancel");
  await h.check("cancel preserves slot",async()=>h.has(await h.bot(),"Dec 12"));
  await h.tap("Slot 1"); await h.tab("OK"); await h.tab("Back");
  await h.check("deletes only the selected slot",async()=>{
    h.eq(await h.pill("Game 2"),"1 / 3"); h.eq(await h.pill("Current game"),"2 / 3");
  });
  await h.tab("Back"); await h.tab("Back"); await h.tab("Back");
  await h.tap("Quick rows"); await h.tap("Play controls"); await h.tap("Fast forward");
  await h.check("quick row hidden",async()=>h.eq(await h.pill("Fast forward"),"Hidden"));
  const preview=await page.context().newPage();
  await preview.goto(new URL("../overlay/index.html",url).href);
  await h.check("hidden row removed from overlay",async()=>h.eq(await preview.getByText("Fast forward",{exact:true}).count(),0));
  await h.tap("Fast forward");
  await h.check("quick row restored live",async()=>preview.getByText("Fast forward",{exact:false}).first().waitFor({timeout:2500}));
  await preview.close();
  await page.evaluate(()=>localStorage.clear());

  console.log("settings: by keys");
  await page.goto(url);
  await h.key("ArrowDown");
  await h.check("keys: focus moves to Overlay and the upper screen follows", async () => h.eq(await h.title(), "Overlay"));
  await h.key("Enter");
  await h.check("keys: A opens Overlay", async () => h.eq((await h.stack()).join(), "home,overlay"));
  await h.key("Enter"); await h.key("ArrowDown"); await h.key("Enter");
  await h.check("keys: overlay OFF via D-pad + A", async () => h.eq(await h.pill("Overlay"), "OFF"));
  await h.key("Backspace");
  await h.key("ArrowDown");
  await h.check("keys: D-pad reaches Internal Resolution", async () => h.eq(await h.title(), "Internal Resolution"));
  await h.key("Enter"); await h.key("ArrowDown", 4); await h.key("Enter");
  await h.check("keys: res 4x", async () => h.eq((await h.S()).res, "4x"));
  await h.key("ArrowUp", 2);
  await h.check("keys: D-pad up reaches Updates", async () => h.eq(await h.title(), "Updates"));
  await h.key("Enter"); await h.key("ArrowDown"); await h.key("Enter"); await h.key("ArrowDown");
  await h.check("keys: Beta focused", async () => h.eq(await page.locator("#bot .opt.chosen").innerText(), "Beta"));
  await h.key("Backspace");
  await h.check("keys: B cancels, channel stays Stable", async () => h.eq((await h.S()).channel, "Stable"));
  await h.key("Backspace"); await h.key("Backspace");
  await h.check("keys: B on home asks to close", async () => h.has(await h.bot(), "HOME Menu"));
  await h.key("Backspace");
  await h.check("keys: B cancels the close", async () => h.eq((await h.stack()).join(), "home"));
  await sweepOverflow(page, url, SETTINGS_STATES, h, "settings");
  return h.counts;
}

export async function walkOverlay(page, url) {
  const h = harness(page);
  const O = () => page.evaluate(() => ({ ...window.__eternalos.S, page: window.__eternalos.page(), sub: window.__eternalos.sub() }));
  const bars = (label) => page.locator("#bot .btn").filter({ hasText: label }).locator(".bars i.on").count();
  await page.goto(url);
  console.log("overlay: by tap");
  await h.check("opens paused with the hotkey hint", async () => { h.has(await h.top(), "Paused"); h.has(await h.top(), "Select + R"); });
  await h.check("game is dimmed on both screens", async () => h.eq(await page.locator(".shade").count(), 2));
  await page.evaluate(()=>localStorage.clear());
  await page.reload();
  const dot=async i=>page.locator(`#bot [data-page="${i}"]`).click();
  const labels=[];
  for(let i=0;i<4;i++) {
    await dot(i);
    labels.push(...await page.locator("#bot .btn").evaluateAll(ns=>ns.map(n=>[...n.childNodes].find(c=>c.nodeType===3).textContent)));
  }
  await h.check("all fourteen actions in order",async()=>h.eq(labels.join("|"),
    "Resume|Save state|Load state|Fast forward|Screenshot|Upper brightness|Lower brightness|Volume|Screen mode|Internal resolution|Swap screens|Wi-Fi|Sleep|Return to HOME"));
  await dot(0);
  await h.tap("Fast forward");
  await h.check("fast forward on",async()=>h.eq((await O()).fast,"ON"));
  await h.tap("Save state");
  await h.check("three thumbnails and timestamps",async()=>{
    h.eq(await page.locator("#bot .photo").count(),3); h.has(await h.bot(),"10:42");
  });
  await h.tap("Slot 1"); await h.tab("OK");
  await h.check("overwrite asks first",async()=>h.has(await h.bot(),"Replace"));
  await h.tab("Cancel"); await h.tap("Slot 3"); await h.tab("OK"); await h.tab("OK");
  await h.tap("Load state");
  await h.check("new state is loadable",async()=>h.eq(await page.locator("#bot .empty").count(),0));
  await h.tap("Slot 3"); await h.tab("OK"); await h.tab("OK");
  await h.check("load resumes play",async()=>h.eq((await O()).open,false));
  await h.key("o"); await dot(1); await h.tap("Screenshot");
  await h.check("screenshot feedback",async()=>h.has(await h.bot(),"Screenshot saved"));
  await h.tab("OK");
  for (const [name,pm,expected] of [["Upper brightness","plus",5],["Lower brightness","minus",2],["Volume","minus",2]]) {
    await page.locator("#bot .btn").filter({hasText:name}).locator("."+pm).click();
    await h.check(name+" changes",async()=>h.eq(await bars(name),expected));
  }
  await dot(2);
  for (const [name,v] of [["Screen mode","Integer"],["Internal resolution","3x"]]) {
    await h.tap(name); await h.tap(v); await h.tab("OK");
    await h.check(name+" applies",async()=>h.eq(await h.pill(name),v));
  }
  await h.tap("Swap screens");
  await h.check("screen swap",async()=>h.eq(await page.locator("#top .game.bot").count(),1));
  await dot(3); await h.tap("Wi-Fi");
  await h.check("Wi-Fi toggles",async()=>h.eq((await O()).wifi,"OFF"));
  await h.tap("Sleep"); await h.tab("OK");
  await h.check("sleep and wake",async()=>h.has(await h.bot(),"Sleeping")); await h.tab("OK");
  await h.tap("Return to HOME"); await h.tab("Cancel");
  await h.check("cancel stays paused",async()=>h.eq((await O()).open,true));
  await h.tap("Return to HOME"); await h.tab("OK");
  await h.check("confirm returns to HOME",async()=>h.has(await h.top(),"Returning"));
  await page.goto(url);
  await h.key("ArrowDown",4);
  await h.check("D-pad moves to next page",async()=>h.eq((await O()).page,1));
  await h.key("ArrowDown"); await h.key("ArrowLeft");
  await h.check("D-pad adjusts slider",async()=>h.eq((await O()).upper,3));
  await h.key("ArrowDown",3); await h.key("Enter"); await h.key("ArrowDown"); await h.key("Backspace");
  await h.check("B cancels pending mode",async()=>h.eq((await O()).mode,"Original"));
  await h.key("Backspace"); await h.key("o"); await h.tap("Resume");
  await h.check("hotkey reopens and Resume closes",async()=>h.eq((await O()).open,false));
  await page.evaluate(()=>localStorage.clear());
  await sweepOverflow(page, url, OVERLAY_STATES, h, "overlay");
  return h.counts;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const browser = await chromium.launch({ executablePath: findChrome(), args: ["--allow-file-access-from-files"] });
  const context = await browser.newContext({ viewport: { width: 900, height: 1180 } });
  const page = await context.newPage();
  page.setDefaultTimeout(4000);
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  const c = await walkSettings(page, new URL("./index.html", import.meta.url).href);
  console.log(`settings: ${c.pass} passed, ${c.fail} failed`);
  const o = await walkOverlay(page, new URL("../overlay/index.html", import.meta.url).href);
  console.log(`overlay: ${o.pass} passed, ${o.fail} failed`);
  if (errors.length) { o.fail++; console.log("  FAIL page errors: " + errors.join("; ")); }
  await browser.close();
  const pass = c.pass + o.pass, fail = c.fail + o.fail;
  console.log(`total: ${pass} passed, ${fail} failed`);
  process.exit(fail ? 1 : 0);
}
