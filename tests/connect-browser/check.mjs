// Loads the device-served Connect app in a real browser (SR-08): the CSP header is there, the app connects and logs in over the WebSocket, and the browser
// reports no CSP violation.   PORT=43811 PW_PACKAGE_JSON=<a package.json next to node_modules/playwright-core> node tests/connect-browser/check.mjs chromium|firefox|webkit
import { createRequire } from "module";
const require = createRequire(process.env.PW_PACKAGE_JSON || process.cwd() + "/package.json");
const { chromium, firefox, webkit } = require("playwright-core");
const which = process.argv[2] || "chromium";
const b = await { chromium, firefox, webkit }[which].launch();
const page = await b.newPage();
const logs = [];
page.on("console", (m) => logs.push(m.type() + ": " + m.text()));
page.on("pageerror", (e) => logs.push("pageerror: " + e.message));
await page.addInitScript(() => document.addEventListener("securitypolicyviolation", (e) =>
  console.log("VIOL " + e.violatedDirective + " " + e.blockedURI + " " + e.sourceFile + ":" + e.lineNumber)));
const resp = await page.goto(`http://127.0.0.1:${process.env.PORT || 43811}/`);
console.log("csp:", resp.headers()["content-security-policy"] ? "present" : "MISSING");
await page.waitForTimeout(3000);
const pw = page.locator("dialog[id$='-login'] input").first();
if (await pw.count()) { await pw.fill("abcd2345"); await pw.press("Enter"); await page.waitForTimeout(4000); }
const text = (await page.locator("body").innerText()).replace(/\s+/g, " ");
console.log("connected:", /Connected/.test(text), "| device home:", /Device home/.test(text));
await page.screenshot({ path: `${process.env.OUT || "/tmp"}/connect-${which}.png` });
const bad = logs.filter((l) => /content security policy|refused|violat|VIOL/i.test(l));
console.log("csp violations:", bad.length); bad.forEach((l) => console.log("  ", l.slice(0, 200)));
await b.close();
process.exit(bad.length || !/Connected/.test(text) ? 1 : 0);
