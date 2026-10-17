import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { defaultConfig, validateConfig } from '../public/core/config.js';
import { createSimulation } from '../public/core/simulation.js';
import { isSegmentFree } from '../public/core/planner.js';

function random(seed) {
  return () => { seed = (1664525 * seed + 1013904223) >>> 0; return seed / 4294967296; };
}

test('exported Android/JVM fixture remains identical to shared defaults', async () => {
  const fixture = JSON.parse(await readFile(new URL('../../config/web-default.json', import.meta.url), 'utf8'));
  assert.deepEqual(fixture, defaultConfig());
});

test('deterministic configuration fuzz never accepts malformed top-level replacements or throws', () => {
  const values = [null, [], false, true, '', 0, -1, Number.NaN, Infinity, { constructor: 'poison' }];
  for (const key of Object.keys(defaultConfig())) for (const value of values) {
    if (key === 'revision' && value === 0) continue;
    const config = defaultConfig(); config[key] = value;
    const result = validateConfig(config);
    assert.equal(result.valid, false, key);
    assert.ok(result.errors.length > 0);
  }
});

test('random safe simulation runs preserve envelope and continuous clearance invariants', () => {
  const rand = random(20261013);
  let arrivals = 0, rejected = 0;
  for (let trial = 0; trial < 30; trial++) {
    const config = defaultConfig();
    config.map.vehicle.maxSpeedMps = 0.03 + rand() * 0.07;
    const sim = createSimulation(config);
    sim.selectTarget([1 + rand() * 4, 1 + rand() * 3]);
    const planned = sim.plan();
    if (planned.state !== 'READY') { rejected++; assert.notEqual(sim.start().state, 'RUNNING'); continue; }
    sim.start();
    let previous = sim.snapshot();
    for (let step = 0; step < 12000 && previous.state === 'RUNNING'; step++) {
      const current = sim.tick(0.05 + rand() * 0.05);
      assert.ok(current.linearMps >= 0);
      assert.ok(current.linearMps + Math.abs(current.angularRadps) * (config.map.vehicle.radiusM + config.map.vehicle.safetyMarginM) <= config.map.vehicle.maxSpeedMps + 1e-9);
      assert.ok(isSegmentFree(config.map, [previous.pose.x, previous.pose.y], [current.pose.x, current.pose.y]));
      previous = current;
    }
    assert.equal(previous.state, 'ARRIVED', `trial ${trial}: ${previous.reason}`);
    assert.equal(previous.linearMps, 0);
    arrivals++;
  }
  assert.ok(arrivals >= 8, `arrivals ${arrivals}, rejected ${rejected}`);
});
