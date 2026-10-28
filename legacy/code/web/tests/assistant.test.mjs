import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm, readFile, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';
import { NavigationService, defaultNodes } from '../navigation-service.mjs';
import { defaultConfig } from '../public/core/config.js';
import { createDualServer, loadAssistantToken } from '../dual-server.mjs';

function fixture() {
  let clock = 0;
  const nav = new NavigationService(defaultConfig(), { now: () => clock });
  return { nav, set: value => { clock = value; } };
}
function controls(nav) {
  const { bootId, leaseId } = nav.acquire({ owner: 'human' });
  let sequence = 0;
  return (action, args = []) => nav.command({ bootId, leaseId, sequence: ++sequence, action, args });
}
function propose(nav, target = [2, 1]) {
  return nav.proposeGoal({ bootId: nav.bootId, configRevision: nav.configRevision, target });
}

test('assistant proposal is inert and human acceptance plans without starting', () => {
  const { nav } = fixture();
  const before = nav.snapshot().simulation;
  const goal = propose(nav).pendingGoal;
  assert.deepEqual(nav.snapshot().simulation, before);
  assert.equal(nav.lease, null);
  const send = controls(nav);
  assert.throws(() => send('acceptGoal', [goal.id]), /清锁/);
  send('clearFaults');
  const ready = send('acceptGoal', [goal.id]);
  assert.equal(ready.simulation.state, 'READY');
  assert.equal(ready.simulation.linearMps, 0);
  assert.equal(ready.pendingGoal, null);
  assert.throws(() => send('acceptGoal', [goal.id]), /失效/);
  send('start');
  assert.equal(nav.snapshot().simulation.state, 'RUNNING');
  const moving = nav.snapshot().simulation;
  const second = propose(nav, [3, 1]).pendingGoal;
  assert.deepEqual(nav.snapshot().simulation, moving);
  assert.throws(() => send('acceptGoal', [second.id]), /停止/);
});

test('proposal expires exactly at deadline and cannot cross boot or config', () => {
  const { nav, set } = fixture();
  const old = propose(nav).pendingGoal;
  const next = propose(nav, [3, 1]).pendingGoal;
  const send = controls(nav); send('clearFaults');
  assert.throws(() => send('acceptGoal', [old.id]), /失效/);
  assert.equal(nav.snapshot().pendingGoal.id, next.id);
  nav.lease = null;
  set(29999); assert.equal(nav.assistantState().pendingGoal.remainingMs, 1);
  set(30000); assert.equal(nav.assistantState().pendingGoal, null);
  const fresh = controls(nav); fresh('clearFaults');
  assert.throws(() => fresh('acceptGoal', [next.id]), /失效/);
  assert.throws(() => nav.proposeGoal({ bootId: 'old', configRevision: nav.configRevision, target: [2, 1] }), /版本/);
  assert.throws(() => nav.proposeGoal({ bootId: nav.bootId, configRevision: -1, target: [2, 1] }), /版本/);
  propose(nav); nav.endConfig(defaultConfig());
  assert.equal(nav.assistantState().pendingGoal, null);
  assert.equal(fixture().nav.assistantState().pendingGoal, null);
});

test('invalid targets and fields cannot mutate proposals or motion', () => {
  const { nav } = fixture();
  const initial = nav.assistantState();
  for (const target of [[NaN, 1], [Infinity, 1], [999, 999], [0, 0], [1], ['2', 1]]) {
    assert.throws(() => propose(nav, target));
    assert.deepEqual(nav.assistantState(), initial);
  }
  assert.throws(() => nav.proposeGoal({ bootId: nav.bootId, configRevision: nav.configRevision, target: [2, 1], action: 'start' }));
  assert.throws(() => nav.assistantStop({ action: 'start' }));
});

test('assistant reads/proposals do not renew lease and stop revokes it', () => {
  const { nav, set } = fixture(); const send = controls(nav);
  send('clearFaults'); send('selectTarget', [[2, 1]]); send('plan'); send('start');
  set(100); nav.tick(); propose(nav);
  const stopped = nav.assistantStop({});
  assert.equal(stopped.state, 'LOCKED'); assert.equal(stopped.pendingGoal, null);
  assert.equal(nav.lease, null); assert.equal(nav.snapshot().simulation.linearMps, 0);
  assert.throws(() => send('start'), /失效/);
  assert.equal(nav.assistantStop({}).state, 'LOCKED');
  const next = controls(nav); next('clearFaults');
  set(1599); propose(nav); assert.ok(nav.lease);
  set(1600); assert.equal(nav.assistantState().state, 'LOCKED');
  assert.equal(nav.lease, null); assert.equal(nav.pendingGoal, null);
});

test('unplannable proposals never report accepted READY or automatically start', () => {
  const { nav } = fixture(); const send = controls(nav); send('clearFaults');
  const goal = propose(nav, [0.6, 1]).pendingGoal;
  assert.throws(() => send('acceptGoal', [goal.id]), /可用路径/);
  assert.equal(nav.pendingGoal, null); assert.notEqual(nav.sim.snapshot().state, 'RUNNING');
});

test('assistant HTTP role cannot escalate or expose lease/config, and tokens persist separately', async t => {
  const directory = await mkdtemp(path.join(os.tmpdir(), 'nav-assistant-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const access = { controller: 'a'.repeat(64), ...Object.fromEntries(defaultNodes().map((n,i) => [n.id, String(i+1).repeat(64)])) };
  const app = await createDualServer({ dataDir: directory, access, autoTick: false });
  app.server.listen(0, '127.0.0.1'); await once(app.server, 'listening');
  t.after(async () => { app.server.closeAllConnections(); await new Promise(resolve => app.server.close(resolve)); });
  const assistant = (await readFile(path.join(directory, 'assistant.token'), 'utf8')).trim();
  assert.equal(await loadAssistantToken(directory), assistant);
  const base = `http://127.0.0.1:${app.server.address().port}`;
  async function request(route, token, body) {
    const response = await fetch(base + route, { method: body === undefined ? 'GET' : 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Robot-Request': '1' },
      ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
    return { status: response.status, body: await response.json() };
  }
  for (const route of ['/api/state', '/api/config', '/api/lease', '/api/control', '/api/node/view']) {
    assert.equal((await request(route, assistant, route.includes('lease') || route.includes('control') ? {} : undefined)).status, 403);
  }
  for (const token of [access.controller, access['M10-01']]) {
    assert.equal((await request('/api/assistant/state', token)).status, 403);
    assert.equal((await request('/api/assistant/stop', token, {})).status, 403);
  }
  assert.equal((await request('/api/assistant/state', 'bad')).status, 401);
  const state = await request('/api/assistant/state', assistant);
  assert.equal(state.status, 200); assert.equal(state.body.hardwareEnabled, false);
  assert.ok(!JSON.stringify(state.body).includes('leaseId'));
  assert.ok(!JSON.stringify(state.body).includes(assistant));
  assert.equal((await request('/api/assistant/goal', assistant, { bootId: state.body.bootId, configRevision: state.body.configRevision, target: [2,1] })).status, 200);
  const stopped = await request('/api/assistant/stop', assistant, {});
  assert.equal(stopped.status, 200); assert.equal(stopped.body.state, 'LOCKED');
  assert.equal(stopped.body.pendingGoal, null);
});

test('assistant stop survives exhausted read quota without bypassing authentication', async t => {
  const directory = await mkdtemp(path.join(os.tmpdir(), 'nav-stop-quota-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const access = { controller: 'a'.repeat(64), 'M10-01': 'b'.repeat(64) };
  const app = await createDualServer({ dataDir: directory, access, autoTick: false, now: () => 0 });
  app.server.listen(0, '127.0.0.1'); await once(app.server, 'listening');
  t.after(async () => { app.server.closeAllConnections(); await new Promise(resolve => app.server.close(resolve)); });
  const assistant = (await readFile(path.join(directory, 'assistant.token'), 'utf8')).trim();
  const base = `http://127.0.0.1:${app.server.address().port}`;
  const send = controls(app.nav);
  send('clearFaults'); send('selectTarget', [[2, 1]]); send('plan'); send('start');
  assert.equal(app.nav.sim.snapshot().state, 'RUNNING');
  const reads = await Promise.all(Array.from({ length: 8 }, () => fetch(base + '/api/assistant/state', {
    headers: { Authorization: `Bearer ${assistant}` }
  })));
  assert.ok(reads.some(response => response.status === 429));
  for (const response of reads) await response.arrayBuffer();
  async function stop(token, body = {}, marker = '1') {
    const response = await fetch(base + '/api/assistant/stop', { method: 'POST',
      headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json', 'X-Robot-Request': marker },
      body: JSON.stringify(body) });
    return { status: response.status, body: await response.json() };
  }
  assert.equal((await stop('bad')).status, 401);
  assert.equal((await stop(access['M10-01'])).status, 403);
  assert.equal((await stop(assistant, {}, '')).status, 403);
  assert.equal((await stop(assistant, { action: 'start' })).status, 422);
  assert.equal(app.nav.sim.snapshot().state, 'RUNNING');
  for (let i = 0; i < 8; i++) {
    const response = await stop(assistant);
    assert.equal(response.status, 200);
    assert.equal(response.body.state, 'LOCKED');
    assert.equal(app.nav.lease, null);
  }
  assert.equal(app.nav.sim.snapshot().linearMps, 0);
  assert.throws(() => send('start'), /失效/);
});

test('corrupt assistant token is not silently replaced', async t => {
  const directory = await mkdtemp(path.join(os.tmpdir(), 'nav-assistant-bad-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  await writeFile(path.join(directory, 'assistant.token'), 'bad');
  await assert.rejects(loadAssistantToken(directory), /损坏/);
  assert.equal(await readFile(path.join(directory, 'assistant.token'), 'utf8'), 'bad');
});
