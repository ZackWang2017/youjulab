import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { UpdateController } from '../update-controller.mjs';

const supported = ['darwin', 'win32'].includes(process.platform);
const base = 'https://updates.example.com';
function release(version) {
  return { version, platform: process.platform, arch: process.arch, mandatory: false, notes: '', size: 1,
    sha512: Buffer.alloc(64).toString('base64'), download_url: base + '/package', update_feed_url: base + '/feed' };
}

test('startup silently ignores installed or older releases without creating a window', { skip: !supported }, async t => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'youju-controller-'));
  t.after(() => fs.rm(directory, { recursive: true, force: true }));
  for (const version of ['0.1.4', '0.1.3']) {
    t.mock.method(globalThis, 'fetch', async () => ({ ok: true, text: async () => JSON.stringify({ release: release(version) }) }));
    const controller = new UpdateController({
      app: { isPackaged: true, getVersion: () => '0.1.4', getPath: () => directory },
      BrowserWindow: class { constructor() { assert.fail('must not flash an update window'); } },
      ipcMain: {}, base, directory,
    });
    await controller.run();
    assert.equal(controller.finished, true);
  }
});

test('a strictly newer release opens the gate and skip resumes startup', { skip: !supported }, async t => {
  const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'youju-controller-'));
  t.after(() => fs.rm(directory, { recursive: true, force: true }));
  t.mock.method(globalThis, 'fetch', async () => ({ ok: true, text: async () => JSON.stringify({ release: release('0.2.0') }) }));
  let opened;
  const created = new Promise(resolve => { opened = resolve; });
  const controller = new UpdateController({
    app: { isPackaged: true, getVersion: () => '0.1.4', getPath: () => directory },
    BrowserWindow: class {
      constructor() { this.webContents = { setWindowOpenHandler() {}, on() {}, send() {} }; opened(); }
      on() {} async loadFile() {} show() {} isDestroyed() { return false; }
    },
    ipcMain: { handle() {}, removeHandler() {} }, base, directory,
  });
  const running = controller.run();
  await created;
  assert.equal(controller.state.phase, 'available');
  assert.equal(controller.state.currentVersion, '0.1.4');
  await controller.action('skip');
  await running;
  assert.equal(controller.finished, true);
});
