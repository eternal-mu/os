import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import test from 'node:test';

test('loader publishes only complete, verified files', async (t) => {
  const scratch = fs.mkdtempSync(path.join(os.tmpdir(), 'eternalos-loader-'));
  t.after(() => fs.rmSync(scratch, { recursive: true, force: true }));
  const binary = path.join(scratch, 'loader-test');
  execFileSync('cc', ['-Wall', '-Wextra', '-pthread', '-o', binary, fileURLToPath(new URL('loader-atomic.c', import.meta.url))]);
  for (const scenario of ['partial', 'crc', 'size']) {
    await t.test(scenario, () => {
      const root = fs.mkdirSync(path.join(scratch, scenario), { recursive: true });
      const run = () => execFileSync(binary, [root, scenario], { cwd: scratch });
      assert.doesNotThrow(run);
      assert.deepEqual(fs.readdirSync(root).sort(), scenario === 'partial' ? ['keep.bin'] : ['keep.bin', 'new.bin']);
    });
  }
});
