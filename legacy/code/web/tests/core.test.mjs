import test from 'node:test';
import assert from 'node:assert/strict';
import { defaultConfig, validateConfig, validateMap } from '../public/core/config.js';
import { isPointFree, isSegmentFree, planPath } from '../public/core/planner.js';
import { createSimulation } from '../public/core/simulation.js';

const square = (x1, y1, x2, y2) => [[x1, y1], [x2, y1], [x2, y2], [x1, y2]];
function configured(mutator) { const config = defaultConfig(); mutator(config); return config; }
function ready(goal = [2, 1], config = defaultConfig()) {
  const sim = createSimulation(config);
  sim.selectTarget(goal);
  assert.equal(sim.plan().state, 'READY');
  return sim;
}

test('defaults match demo map and are isolated deep copies', () => {
  const a = defaultConfig(), b = defaultConfig();
  assert.equal(validateConfig(a).valid, true);
  a.map.boundary[0][0] = 10; a.safety.stopDistanceM = 9;
  assert.equal(b.map.boundary[0][0], 0); assert.equal(b.safety.stopDistanceM, 0.5);
});

test('whole configuration rejects missing, unknown, malformed, dangerous fields', () => {
  const mutations = [
    c => { c.motorEnabled = true; }, c => { c.chat.apiKey = 'secret'; }, c => { c.map.simulationOnly = false; },
    c => { c.map.vehicle.maxSpeedMps = 0.11; }, c => { c.map.vehicle.maxYawRateRadps = 0.31; },
    c => { c.map.vehicle.maxAccelMps2 = 0.11; }, c => { c.map.vehicle.radiusM = '0.35'; },
    c => { c.map.vehicle.radiusM = NaN; }, c => { c.power.efficiency = Infinity; },
    c => { delete c.safety; }, c => { c.voice.localOnly = false; }, c => { c.camera.width = 640.5; },
    c => { c.safety.stopDistanceM = 0.8; }, c => { c.safety.sensorSlotMs = 100; c.safety.sensorFreshnessMs = 300; },
    c => { c.revision = -1; }, c => { c.budget.items = [{}]; }, c => { c.map.tags = [null]; },
    c => { c.map.boundary[0] = [NaN, 0]; }, c => { c.map.boundary[0] = ['0', 0]; },
  ];
  for (const mutation of mutations) {
    const result = validateConfig(configured(mutation));
    assert.equal(result.valid, false, mutation.toString()); assert.ok(result.errors.length > 0);
  }
  for (const value of [null, [], 3, 'test', undefined]) assert.equal(validateConfig(value).valid, false);
});

test('budget and tags validate every entry and disallow executable links', () => {
  const c = defaultConfig();
  c.budget.items = [{ id: 'battery', name: '电池', quantity: 1, unitPriceCny: 250, owned: false, verified: false, url: '' }];
  c.map.tags = [{ id: 1, sizeM: 0.15, x: 1, y: 1, z: 1, roll: 0, pitch: 0, yaw: 0 }];
  assert.equal(validateConfig(c).valid, true);
  c.budget.items[0].url = 'javascript:alert(1)'; assert.equal(validateConfig(c).valid, false);
  c.budget.items[0].url = ''; c.map.tags.push({ ...c.map.tags[0] }); assert.equal(validateConfig(c).valid, false);
});

test('map rejects self intersections, adjacent reversal, concave boundary crossings, oversized grids', () => {
  const maps = [
    configured(c => { c.map.boundary = [[0, 0], [5, 5], [0, 5], [5, 0]]; }).map,
    configured(c => { c.map.boundary = [[0, 0], [5, 0], [3, 0], [5, 5], [0, 5]]; }).map,
    configured(c => { c.map.boundary = square(0, 0, 100, 100); }).map,
    configured(c => { c.map.obstacles = [square(-0.1, 1, 1, 2)]; }).map,
    configured(c => { c.map.obstacles = [square(0, 1, 1, 2)]; }).map,
    configured(c => {
      c.map.boundary = [[0, 0], [6, 0], [6, 6], [4, 6], [4, 2], [2, 2], [2, 6], [0, 6]];
      c.map.obstacles = [[[1, 4], [5, 4], [3, 1]]];
    }).map,
  ];
  for (const map of maps) assert.equal(validateMap(map).valid, false);
  const c = defaultConfig();
  c.map.obstacles = Array.from({ length: 65 }, () => square(1, 1, 1.1, 1.1));
  assert.equal(validateMap(c.map).valid, false);
});

test('circle clearance includes entire body and margin, exact touching rejected', () => {
  const map = defaultConfig().map;
  assert.equal(isPointFree(map, [1, 1]), true);
  assert.equal(isPointFree(map, [0.45, 1]), false);
  assert.equal(isPointFree(map, [0.451, 1]), true);
  assert.equal(isPointFree(map, [2.25, 2]), false);
  assert.equal(isPointFree(map, [3, 2]), false);
  assert.equal(isPointFree(map, [Infinity, 1]), false);
  assert.equal(isSegmentFree(map, [1, 2], [5, 2]), false);
  assert.equal(isSegmentFree(map, [1, 1], [2, 1]), true);
});

test('continuous collision test rejects thin obstacle and concave boundary escape', () => {
  const c = defaultConfig();
  c.map.obstacles = [square(2.995, 1.5, 3.005, 3.5)];
  assert.equal(isSegmentFree(c.map, [1, 2.5], [5, 2.5]), false);
  c.map.obstacles = []; c.map.boundary = [[0, 0], [6, 0], [6, 6], [4, 6], [4, 2], [2, 2], [2, 6], [0, 6]];
  assert.equal(isPointFree(c.map, [1, 4]), true);
  assert.equal(isPointFree(c.map, [5, 4]), true);
  assert.equal(isSegmentFree(c.map, [1, 4], [5, 4]), false);
});

test('A* routes around obstacle with every returned segment continuously free', () => {
  const map = defaultConfig().map, start = [1, 2], goal = [5, 2];
  const result = planPath(map, start, goal);
  assert.equal(result.error, null); assert.ok(result.path.length > 2);
  assert.deepEqual(result.path[0], start); assert.deepEqual(result.path.at(-1), goal);
  for (let i = 1; i < result.path.length; i++) assert.equal(isSegmentFree(map, result.path[i - 1], result.path[i]), true);
  result.path[0][0] = 20; assert.equal(start[0], 1);
});

test('A* reports no path through body-width and diagonal pinch gaps', () => {
  const c = defaultConfig();
  c.map.obstacles = [square(2.8, 0.01, 3.2, 4.99)];
  assert.match(planPath(c.map, [1, 2], [5, 2]).error, /无可行路径/);
  c.map.obstacles = [square(0.01, 0.01, 2.9, 2.4), square(3.1, 2.6, 5.99, 4.99)];
  assert.equal(validateMap(c.map).valid, true);
  assert.notEqual(planPath(c.map, [1, 4], [5, 1]).error, null);
});

test('invalid target/map fail closed with no path and no thrown exception', () => {
  for (const map of [null, {}, { ...defaultConfig().map, simulationOnly: false }]) assert.deepEqual(planPath(map, [1, 1], [2, 1]).path, []);
  const map = defaultConfig().map;
  for (const goal of [[3, 2], [NaN, 1], ['2', 1], [2], null]) assert.notEqual(planPath(map, [1, 1], goal).error, null);
});

test('simulation moves only after plan/start, pauses, then arrives and stays stopped', () => {
  const sim = createSimulation(); const before = sim.snapshot();
  assert.equal(before.simulationOnly, true); assert.match(before.reason, /不用于实车/);
  assert.equal(sim.start().state, 'IDLE'); sim.tick(0.1); assert.deepEqual(sim.snapshot().pose, before.pose);
  sim.selectTarget([2, 1]); assert.equal(sim.plan().state, 'READY'); assert.equal(sim.start().state, 'RUNNING');
  for (let i = 0; i < 10; i++) sim.tick(0.1);
  assert.ok(sim.snapshot().pose.x > before.pose.x);
  const paused = sim.pause(); assert.equal(paused.state, 'PAUSED'); sim.tick(0.1); assert.deepEqual(sim.snapshot().pose, paused.pose);
  sim.start();
  for (let i = 0; i < 300 && sim.snapshot().state === 'RUNNING'; i++) sim.tick(0.1);
  assert.equal(sim.snapshot().state, 'ARRIVED'); assert.equal(sim.snapshot().linearMps, 0);
  assert.ok(Math.abs(sim.snapshot().pose.x - 2) < 1e-8);
  assert.equal(sim.start().state, 'ARRIVED');
});

test('route around obstacle reaches goal under exterior-speed bounds', () => {
  const sim = ready([5, 2]); sim.start();
  const config = defaultConfig(), r = config.map.vehicle.radiusM + config.map.vehicle.safetyMarginM;
  let rotations = 0;
  for (let i = 0; i < 4000 && sim.snapshot().state === 'RUNNING'; i++) {
    const before = sim.snapshot(), s = sim.tick(0.1);
    assert.ok(s.linearMps >= 0);
    assert.ok(s.linearMps + Math.abs(s.angularRadps) * r <= config.map.vehicle.maxSpeedMps + 1e-10);
    assert.ok(Math.abs(s.angularRadps) <= config.map.vehicle.maxYawRateRadps);
    if (s.angularRadps !== 0) { rotations++; assert.equal(s.linearMps, 0); assert.equal(s.pose.x, before.pose.x); assert.equal(s.pose.y, before.pose.y); }
    assert.equal(isSegmentFree(config.map, [before.pose.x, before.pose.y], [s.pose.x, s.pose.y]), true);
  }
  assert.ok(rotations > 0); assert.equal(sim.snapshot().state, 'ARRIVED');
});

test('all injected faults lock, resolution does not unlock, clear requires all resolved and replan', () => {
  for (const type of ['obstacle', 'localization', 'sensor', 'communication', 'estop']) {
    const sim = ready(); sim.start(); sim.tick(0.1);
    const locked = sim.injectFault(type);
    assert.equal(locked.state, 'LOCKED'); assert.deepEqual(locked.path, []); assert.equal(locked.linearMps, 0);
    assert.equal(sim.clearFaults().state, 'LOCKED'); assert.equal(sim.start().state, 'LOCKED');
    assert.equal(sim.resolveFault(type).state, 'LOCKED'); assert.equal(sim.plan().state, 'LOCKED');
    assert.equal(sim.clearFaults().state, 'IDLE'); assert.equal(sim.start().state, 'IDLE');
    assert.deepEqual(sim.snapshot().path, []);
  }
  const sim = ready(); sim.injectFault('sensor'); sim.injectFault('localization'); sim.resolveFault('sensor');
  assert.equal(sim.clearFaults().state, 'LOCKED'); assert.equal(sim.snapshot().localizationValid, false);
});

test('invalid dt and watchdog gap lock without moving or keeping a path', () => {
  for (const dt of [0, -0.1, 0.200001, 1, NaN, Infinity, '0.1', undefined]) {
    const sim = ready(); sim.start(); const pose = sim.snapshot().pose;
    const s = sim.tick(dt); assert.equal(s.state, 'LOCKED'); assert.equal(s.linearMps, 0); assert.deepEqual(s.path, []); assert.deepEqual(s.pose, pose);
  }
  const sim = ready([2, 1], configured(c => { c.safety.commandTimeoutMs = 100; })); sim.start(); assert.equal(sim.tick(0.1).state, 'LOCKED');
});

test('config change clears path and target, cannot bypass fault lock', () => {
  const sim = ready(); sim.start(); const s = sim.updateConfig(defaultConfig());
  assert.equal(s.state, 'IDLE'); assert.deepEqual(s.path, []); assert.equal(s.target, null); assert.equal(s.linearMps, 0);
  sim.injectFault('estop'); assert.equal(sim.updateConfig(defaultConfig()).state, 'LOCKED'); assert.equal(sim.clearFaults().state, 'LOCKED');
  sim.resolveFault('estop'); assert.equal(sim.clearFaults().state, 'IDLE');
  assert.equal(sim.updateConfig(configured(c => { c.map.vehicle.maxSpeedMps = 5; })).state, 'LOCKED');
  assert.equal(sim.clearFaults().state, 'LOCKED');
  assert.equal(sim.updateConfig(defaultConfig()).state, 'LOCKED'); assert.equal(sim.clearFaults().state, 'IDLE');
});

test('caller mutations of config, target, snapshot never alter live simulation', () => {
  const c = defaultConfig(), sim = createSimulation(c), goal = [2, 1]; sim.selectTarget(goal); sim.plan();
  c.map.vehicle.maxSpeedMps = 100; c.map.boundary[0][0] = 500; goal[0] = 100;
  const s = sim.snapshot(); s.pose.x = 100; s.path[0][0] = 100; s.target[0] = 100; s.faults.push('estop');
  assert.equal(sim.snapshot().pose.x, 1); assert.equal(sim.snapshot().target[0], 2); assert.deepEqual(sim.snapshot().faults, []);
  sim.start(); assert.ok(sim.tick(0.1).linearMps <= 0.1);
});

test('invalid construction and map with no free pose stay stopped', () => {
  for (const c of [null, configured(c => { c.map.vehicle.radiusM = 2; c.map.vehicle.safetyMarginM = 1; })]) {
    const sim = createSimulation(c); assert.equal(sim.snapshot().state, 'LOCKED'); assert.equal(sim.start().state, 'LOCKED'); assert.equal(sim.tick(0.1).linearMps, 0);
  }
});

test('non-JSON sparse arrays, accessors and hidden serialization hooks are rejected', () => {
  const mutations = [
    c => { c.map.tags = new Array(1); },
    c => { c.map.obstacles = new Array(1); },
    c => { c.budget.items = new Array(1); },
    c => { c.map.boundary[0] = new Array(2); },
    c => { Object.defineProperty(c, 'toJSON', { value: () => null }); },
    c => { Object.defineProperty(c.safety, 'toJSON', { value: () => ({ commandTimeoutMs: 100000 }) }); },
    c => { Object.defineProperty(c.safety, 'commandTimeoutMs', { enumerable: true, get() { throw new Error('must not execute'); } }); },
    c => { Object.defineProperty(c.map.boundary[0], '0', { enumerable: true, get() { throw new Error('must not execute'); } }); },
    c => { Object.defineProperty(c.map.tags, 'toJSON', { value: () => [] }); },
    c => { c[Symbol('hidden')] = true; },
  ];
  for (const mutation of mutations) {
    const config = configured(mutation);
    assert.equal(validateConfig(config).valid, false, mutation.toString());
    assert.equal(createSimulation(config).snapshot().state, 'LOCKED');
    const sim = ready(); sim.start();
    const s = sim.updateConfig(config);
    assert.equal(s.state, 'LOCKED'); assert.equal(s.linearMps, 0); assert.deepEqual(s.path, []);
  }
  assert.equal(isPointFree(defaultConfig().map, new Array(2)), false);
});

test('non-string faults never become unresolved coerced keys or execute coercion hooks', () => {
  for (const type of [null, [], ['estop'], { toString() { throw new Error('must not execute'); } }, Symbol('estop')]) {
    const sim = ready(); sim.start();
    assert.equal(sim.injectFault(type).state, 'LOCKED');
    assert.deepEqual(sim.snapshot().faults, []);
    assert.equal(sim.resolveFault(type).state, 'LOCKED');
    assert.equal(sim.clearFaults().state, 'IDLE');
  }
});

test('five sensor schedule must fit the configured freshness window', () => {
  const c = configured(c => { c.safety.sensorFreshnessMs = 300; });
  assert.equal(validateConfig(c).valid, false);
  assert.equal(createSimulation().snapshot().sensors.length, 5);
});

test('changing to invalid target discards old ready/running path', () => {
  const sim = ready(); sim.start(); const s = sim.selectTarget([3, 2]);
  assert.equal(s.state, 'IDLE'); assert.equal(s.target, null); assert.deepEqual(s.path, []); assert.equal(s.linearMps, 0);
});
