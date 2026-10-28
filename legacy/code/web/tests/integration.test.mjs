import test from 'node:test';
import assert from 'node:assert/strict';
import { createSimulation } from '../public/core/simulation.js';
import { defaultConfig, validateConfig } from '../public/core/config.js';
import { boundedChatHistory } from '../public/api-client.js';
import { restoreLatch, persistLatch, clearStoredLatch, LATCH_KEY } from '../public/latch.js';

function storage() {
  const values = new Map();
  return { getItem: key => values.has(key) ? values.get(key) : null, setItem: (key, value) => values.set(key, value), removeItem: key => values.delete(key) };
}

test('long conversations retain bounded complete messages without truncating content', () => {
  const history = Array.from({ length: 20 }, (_, i) => ({ role: i % 2 ? 'assistant' : 'user', content: '中'.repeat(i % 2 ? 20000 : 4000) }));
  const selected = boundedChatHistory(history);
  assert.ok(selected.length <= 12);
  assert.ok(new TextEncoder().encode(JSON.stringify(selected)).length <= 160 * 1024);
  assert.equal(selected.at(-1).content.length, 20000);
  assert.equal(history.length, 20);
});

test('reload restores active faults and lock without automatic restart', () => {
  const disk = storage();
  const first = createSimulation();
  first.injectFault('localization'); first.injectFault('estop');
  persistLatch(disk, first.snapshot());
  const second = createSimulation();
  const state = restoreLatch(disk, second);
  assert.equal(state.state, 'LOCKED');
  assert.deepEqual(state.faults, ['localization', 'estop']);
  assert.equal(second.clearFaults().state, 'LOCKED');
  second.resolveFault('localization'); second.resolveFault('estop');
  assert.equal(second.snapshot().state, 'LOCKED');
  assert.equal(second.clearFaults().state, 'IDLE');
  clearStoredLatch(disk);
  assert.equal(disk.getItem(LATCH_KEY), null);
  assert.equal(restoreLatch(disk, createSimulation()).state, 'IDLE');
});

test('software lock without active faults persists and requires explicit clear', () => {
  const disk = storage(); const sim = createSimulation();
  persistLatch(disk, sim.stop('页面离开前台'));
  const reloaded = createSimulation();
  assert.equal(restoreLatch(disk, reloaded).state, 'LOCKED');
  assert.equal(reloaded.start().state, 'LOCKED');
});

test('corrupt or unavailable latch storage never looks like an empty healthy record', () => {
  const disk = storage(); disk.setItem(LATCH_KEY, '{bad');
  assert.throws(() => restoreLatch(disk, createSimulation()));
  disk.setItem(LATCH_KEY, JSON.stringify({ version: 1, reason: 'bad', faults: ['invented'] }));
  assert.throws(() => restoreLatch(disk, createSimulation()));
  assert.throws(() => persistLatch({ getItem() { throw new Error('denied'); } }, createSimulation().stop()));
});

test('imported configuration cannot weaken project safety, endurance or budget baseline', () => {
  for (const [group, key, value] of [['safety', 'stopDistanceM', 0.3], ['safety', 'sensorSlotMs', 90], ['power', 'targetHours', 1], ['budget', 'limitCny', 1001]]) {
    const config = defaultConfig(); config[group][key] = value;
    assert.equal(validateConfig(config).valid, false, `${group}.${key}`);
    assert.equal(createSimulation(config).snapshot().state, 'LOCKED');
  }
  assert.equal(createSimulation().snapshot().sensors.length, 5);
});
