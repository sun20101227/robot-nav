import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm, readFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { createDualServer, loadAssistantToken, handleCliSignals, capabilities } from '../dual-server.mjs';

const contract = JSON.parse(await readFile(new URL('../../config/navigation-api.json', import.meta.url), 'utf8'));

test('capability contract matches implemented roles and never grants movement', () => {
  for (const role of ['assistant', 'controller', 'node']) {
    const value = capabilities(role);
    assert.equal(value.apiVersion, contract.apiVersion);
    assert.equal(value.hardwareEnabled, false);
    assert.equal(value.requiresHumanApproval, true);
    assert.deepEqual(value.operations, contract.capabilityOperations[role]);
    assert.deepEqual(value.units, contract.units);
    assert.deepEqual(value.limits, contract.limits);
    assert.deepEqual(Object.keys(value).sort(), contract.schemas.capabilities.required.slice().sort());
  }
});

test('two embedded instances isolate credentials and allow read-only role capability discovery', async t => {
  const root = await mkdtemp(path.join(os.tmpdir(), '接口 isolation '));
  t.after(() => rm(root, { recursive: true, force: true }));
  const before = ['SIGINT', 'SIGTERM'].map(name => process.listenerCount(name));
  const apps = [];
  for (const sub of ['first', 'second']) {
    const dir = path.join(root, sub);
    const app = await createDualServer({ dataDir: dir, autoTick: false, now: () => 0 });
    app.server.listen(0, '127.0.0.1'); await once(app.server, 'listening');
    apps.push(app);
    t.after(async () => { app.server.closeAllConnections(); await new Promise(resolve => app.server.close(resolve)); });
    app.testDir = dir;
  }
  assert.deepEqual(['SIGINT', 'SIGTERM'].map(name => process.listenerCount(name)), before);
  const firstAccess = JSON.parse(await readFile(path.join(apps[0].testDir, 'access.json'), 'utf8'));
  const secondAccess = JSON.parse(await readFile(path.join(apps[1].testDir, 'access.json'), 'utf8'));
  assert.notEqual(firstAccess.controller, secondAccess.controller);
  const assistant = await loadAssistantToken(apps[0].testDir);
  const lease = apps[0].nav.acquire({ owner: 'human' });
  const expires = apps[0].nav.lease.expires;
  for (const [role, token] of [['controller', firstAccess.controller], ['node', firstAccess['M10-01']], ['assistant', assistant]]) {
    const response = await fetch(`http://127.0.0.1:${apps[0].server.address().port}/api/capabilities`, { headers: { Authorization: `Bearer ${token}` } });
    assert.equal(response.status, 200);
    const body = await response.json();
    assert.deepEqual(body, capabilities(role));
    assert.ok(!JSON.stringify(body).includes(lease.leaseId));
    assert.ok(!JSON.stringify(body).includes(token));
  }
  assert.equal(apps[0].nav.lease.expires, expires);
  const denied = await fetch(`http://127.0.0.1:${apps[1].server.address().port}/api/capabilities`, { headers: { Authorization: `Bearer ${assistant}` } });
  assert.equal(denied.status, 401); await denied.arrayBuffer();
  assert.equal(apps[1].nav.lease, null);
});

test('CLI shutdown hooks are explicit and removed on server close', async t => {
  const directory = await mkdtemp(path.join(os.tmpdir(), 'nav-hooks-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const before = ['SIGINT', 'SIGTERM'].map(name => process.listenerCount(name));
  const app = await createDualServer({ dataDir: directory });
  app.server.listen(0, '127.0.0.1'); await once(app.server, 'listening');
  handleCliSignals(app);
  assert.deepEqual(['SIGINT', 'SIGTERM'].map(name => process.listenerCount(name)), before.map(n => n + 1));
  await new Promise(resolve => app.server.close(resolve));
  assert.deepEqual(['SIGINT', 'SIGTERM'].map(name => process.listenerCount(name)), before);
});
