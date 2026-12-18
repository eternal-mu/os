// Shared bits of the browser drivers: Playwright from the site's own node_modules, the step recorder, screenshots.
import { createRequire } from "node:module";
import fs from "node:fs";
import path from "node:path";

export function playwright() {
  const pkg = process.env.PW_PACKAGE_JSON;
  if (!pkg) throw new Error("PW_PACKAGE_JSON=<path to the site web package.json> (the site's node_modules holds playwright)");
  return createRequire(pkg)("playwright");
}

/** Records steps as {id, ok, detail, shot?}. `fail` never throws: the run goes on so one red step does not hide the others. */
export function recorder(outDir, tag) {
  const steps = [];
  fs.mkdirSync(outDir, { recursive: true });
  let n = 0;
  return {
    steps,
    async shot(page, name, opts = {}) {
      const file = path.join(outDir, `${tag}-${String(++n).padStart(2, "0")}-${name}.png`);
      await page.screenshot({ path: file, fullPage: opts.full ?? false }).catch(() => {});
      return file;
    },
    /** `ok` may be "skip": a step the VM cannot exercise (not a failure of the thing under test). */
    step(id, ok, detail = "", shot) {
      steps.push({ id, ok: ok === "skip" ? true : !!ok, skip: ok === "skip" || undefined, detail: String(detail).slice(0, 400), shot: shot ? path.basename(shot) : undefined });
      console.log(`${ok === "skip" ? "SKIP" : ok ? "PASS" : "FAIL"}  ${id}${detail ? "  (" + String(detail).slice(0, 160) + ")" : ""}`);
      return !!ok;
    },
    save(file) {
      fs.writeFileSync(file, JSON.stringify({ steps }, null, 1));
    },
  };
}

export const text = async (page, sel) => ((await page.locator(sel).first().innerText().catch(() => "")) || "").replace(/\s+/g, " ").trim();
