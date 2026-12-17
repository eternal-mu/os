// The "Choose the ETERNALOS drive" stand-in (docs/testing-virtual-handheld.md). The real page asks `window.showDirectoryPicker()` for the card's drive and writes
// to it through the File System Access API (site/upstream/web src/lib/os/card.ts). Headless Chromium has no folder dialog, so the TEST injects this instead: a
// directory handle named like the drive whose files land in a folder on the host, the fake microSD's exFAT volume mounted by the harness.
//
// It is injected by Playwright (`page.addInitScript`) only. Nothing of it is in the site or in any image: tests/unit/test_vh_guard.py checks that the names below
// never appear in the site build, the image overlays or the OS code.
//   installStandin(win, call)  runs in the page; `call(op, ...args)` is the page-to-host bridge
//   makeHostFs(root, opts)     runs in Node: the host side of that bridge (one folder, nothing outside it)
import fs from "node:fs";
import path from "node:path";

export const GLOBAL_PICKER = "__vhShowDirectoryPicker";
export const GLOBAL_BRIDGE = "__vhFs";

/** Page side. `win.showDirectoryPicker` becomes a function that returns the drive's root handle (or throws like a dismissed picker when `win.__vhDecline` is set). */
export function installStandin(win, call, driveName) {
  const CHUNK = 4 * 1024 * 1024;
  const b64 = (u8) => {
    let s = "";
    for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
    return btoa(s);
  };
  const dir = (rel, name) => ({
    kind: "directory",
    name,
    async getDirectoryHandle(child, options = {}) {
      await call("dir", rel ? rel + "/" + child : child, !!options.create);
      return dir(rel ? rel + "/" + child : child, child);
    },
    async getFileHandle(child, options = {}) {
      const p = rel ? rel + "/" + child : child;
      await call("file", p, !!options.create);
      return {
        kind: "file",
        name: child,
        async createWritable() {
          await call("open", p);
          let at = 0;
          return {
            async write(data) {
              const blob = data instanceof Blob ? data : new Blob([data]);
              for (let off = 0; off < blob.size; off += CHUNK) {
                const part = new Uint8Array(await blob.slice(off, off + CHUNK).arrayBuffer());
                await call("write", p, at, b64(part));
                at += part.length;
              }
            },
            async close() {
              await call("close", p);
            },
          };
        },
        async getFile() {
          return { size: await call("size", p) };
        },
      };
    },
  });
  win.showDirectoryPicker = async (options = {}) => {
    win.__vhPickerCalls = (win.__vhPickerCalls || []).concat([{ mode: options.mode, id: options.id }]);
    if (win.__vhDecline) throw Object.assign(new Error("The user aborted a request."), { name: "AbortError" });
    return dir("", driveName);
  };
}

/** Node side: every path is relative to `root`, may not climb out of it, and symlinks are refused. */
export function makeHostFs(root, { mustBeUnder } = {}) {
  const top = fs.realpathSync(root);
  if (mustBeUnder && !(top + path.sep).startsWith(fs.realpathSync(mustBeUnder) + path.sep))
    throw new Error("stand-in drive " + top + " is not inside " + mustBeUnder);
  const open = new Map();
  const resolve = (rel) => {
    if (typeof rel !== "string" || rel.includes("\0") || path.isAbsolute(rel)) throw new Error("bad path");
    const parts = rel.split("/").filter((p) => p !== "");
    if (parts.some((p) => p === ".." || p === ".")) throw new Error("path leaves the drive: " + rel);
    let cur = top;
    for (const p of parts) {
      cur = path.join(cur, p);
      if (fs.existsSync(cur) && fs.lstatSync(cur).isSymbolicLink()) throw new Error("symlink refused: " + rel);
    }
    return cur;
  };
  return {
    top,
    async call(op, rel, a, b) {
      const p = resolve(rel);
      switch (op) {
        case "dir":
          if (a) fs.mkdirSync(p, { recursive: true });
          else if (!fs.statSync(p).isDirectory()) throw Object.assign(new Error("not a folder"), { name: "NotFoundError" });
          return true;
        case "file":
          if (a && !fs.existsSync(p)) fs.closeSync(fs.openSync(p, "w"));
          else if (!fs.statSync(p).isFile()) throw Object.assign(new Error("not a file"), { name: "NotFoundError" });
          return true;
        case "open":
          open.set(p, fs.openSync(p, "w")); // createWritable() starts from an empty file, like the real one
          return true;
        case "write":
          fs.writeSync(open.get(p) ?? (() => { throw new Error("not open: " + rel); })(), Buffer.from(b, "base64"), 0, undefined, a);
          return true;
        case "close":
          fs.fsyncSync(open.get(p));
          fs.closeSync(open.get(p));
          open.delete(p);
          return true;
        case "size":
          return fs.statSync(p).size;
        default:
          throw new Error("unknown op " + op);
      }
    },
  };
}

/** Wire the stand-in into a Playwright page (call before it loads). `drive.path` is read at the first write, so the card can be written and mounted after the page is open
 *  (the "Write" step happens between the download and the copy). Returns the state object: `drive.path`, `drive.writes` (count of host calls). */
export async function bindStandin(page, opts = {}) {
  const drive = { path: null, writes: 0, host: null };
  await page.exposeFunction(GLOBAL_BRIDGE, (op, rel, a, b) => {
    if (!drive.path) throw new Error("the stand-in drive is not mounted yet");
    if (!drive.host || drive.host.top !== fs.realpathSync(drive.path)) drive.host = makeHostFs(drive.path, opts);
    drive.writes++;
    return drive.host.call(op, rel, a, b);
  });
  await page.addInitScript(
    `(${installStandin.toString()})(window, (...a) => window.${GLOBAL_BRIDGE}(...a), ${JSON.stringify(opts.driveName || "ETERNALOS")})`,
  );
  return drive;
}
