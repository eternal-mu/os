// node --test tests/e2e/vh/browser/picker-standin.test.mjs   (run by tests/unit/test_vh_picker.py)
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { installStandin, makeHostFs } from "./picker-standin.mjs";

const tmp = () => fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), "vh-picker-")));

test("host side writes inside the drive and reads sizes back", async () => {
  const d = tmp();
  const h = makeHostFs(d);
  await h.call("dir", "system/ds", true);
  await h.call("file", "system/ds/a.bin", true);
  await h.call("open", "system/ds/a.bin");
  await h.call("write", "system/ds/a.bin", 0, Buffer.from("hello").toString("base64"));
  await h.call("close", "system/ds/a.bin");
  assert.equal(await h.call("size", "system/ds/a.bin"), 5);
  assert.equal(fs.readFileSync(path.join(d, "system/ds/a.bin"), "utf8"), "hello");
});

test("host side refuses to leave the drive, absolute paths, NUL and symlinks", async () => {
  const d = tmp();
  const outside = tmp();
  fs.symlinkSync(outside, path.join(d, "link"));
  const h = makeHostFs(d);
  for (const bad of ["../x", "a/../../x", "/etc/passwd", "a\0b", "link/x", "link"]) await assert.rejects(() => h.call("dir", bad, true), undefined, bad);
  assert.deepEqual(fs.readdirSync(outside), []);
});

test("the drive must be inside the folder the run mounts under", () => {
  assert.throws(() => makeHostFs(tmp(), { mustBeUnder: tmp() }), /not inside/);
  const d = tmp();
  fs.mkdirSync(path.join(d, "mnt"));
  assert.doesNotThrow(() => makeHostFs(path.join(d, "mnt"), { mustBeUnder: d }));
});

test("page side: the picker hands out a drive named like the card, files round-trip, and a declined picker throws AbortError", async () => {
  const d = tmp();
  const h = makeHostFs(d);
  const win = { btoa: (s) => Buffer.from(s, "latin1").toString("base64"), atob: (s) => Buffer.from(s, "base64").toString("latin1") };
  installStandin(win, (...a) => h.call(...a), "ETERNALOS");
  const root = await win.showDirectoryPicker({ mode: "readwrite" });
  assert.equal(root.name, "ETERNALOS");
  const f = await (await root.getDirectoryHandle("games", { create: true })).getFileHandle("g.nds", { create: true });
  const w = await f.createWritable();
  await w.write(new Uint8Array([1, 2, 3]));
  await w.close();
  assert.deepEqual([...fs.readFileSync(path.join(d, "games/g.nds"))], [1, 2, 3]);
  assert.equal((await f.getFile()).size, 3);
  win.__vhDecline = true;
  await assert.rejects(() => win.showDirectoryPicker(), { name: "AbortError" });
});
