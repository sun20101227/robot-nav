import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { assessRuntime, inspectHost } from '../../tools/preflight.mjs';

test('preflight rejects old Node without treating RAM as hardware acceptance', () => {
  const bad = assessRuntime({ nodeVersion: '12.22.0', platform: 'linux', arch: 'arm64', memoryBytes: 8 * 1024 ** 3 });
  assert.equal(bad.find(c => c.name === 'Node.js').level, 'error');
  const good = assessRuntime({ nodeVersion: '22.1.0', platform: 'linux', arch: 'arm64', memoryBytes: 8 * 1024 ** 3 });
  assert.ok(good.every(c => c.level === 'pass'));
  assert.match(good.find(c => c.name === '内存').detail, /不是/);
});

test('missing deployment sources fail preflight and do not create runtime state', async t => {
  const root = await mkdtemp(path.join(os.tmpdir(), 'robot-preflight-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const result = await inspectHost(root);
  assert.equal(result.ok, false);
  assert.equal(result.hardwareEnabled, false);
  assert.ok(result.checks.some(c => c.detail.includes('dual-server.mjs')));
});
