import { defaultConfig, validateConfig } from './config.js';
import { distance, geometry, isPoint } from './geometry.js';
import { planPath } from './planner.js';

const FAULTS = Object.freeze({ obstacle: '发现未知障碍', localization: '定位无效或过期', sensor: '测距无效或过期', communication: '控制通信超时', estop: '模拟急停触发' });
const MODEL = '仅仿真：允许原地转向，合成传感器；不用于实车，无真实驱动输出';
const clone = value => JSON.parse(JSON.stringify(value));
const wrap = angle => ((angle + Math.PI) % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI) - Math.PI;

export function createSimulation(initialConfig = defaultConfig()) {
  let config = defaultConfig(), geo = geometry(config.map);
  let state = 'IDLE', reason = MODEL, pose = { x: 0, y: 0, yaw: 0 }, target = null, path = [];
  let linearMps = 0, angularRadps = 0, elapsedS = 0, waypoint = 1, configValid = true;
  const faults = new Set();
  const point = () => [pose.x, pose.y];
  const zero = () => { linearMps = 0; angularRadps = 0; };
  function invalidate() { path = []; waypoint = 1; zero(); }
  function lock(message) { invalidate(); state = 'LOCKED'; reason = message; }
  function snapshot() {
    const clearance = configValid ? geo.bodyClearance(point()) : 0;
    return {
      state, reason, pose: { ...pose }, target: target?.slice() ?? null, path: path.map(p => p.slice()),
      linearMps, angularRadps, elapsedS, localizationValid: configValid && !faults.has('localization'),
      sensors: ['front', 'front-left', 'front-right', 'left', 'right'].map(id => ({ id, distanceM: faults.has('obstacle') ? 0.1 : clearance,
        valid: configValid && !faults.has('sensor'), ageMs: faults.has('sensor') ? config.safety.sensorFreshnessMs : 0 })),
      faults: [...faults], simulationOnly: true,
    };
  }
  function initialPose() {
    const boundary = config.map.boundary, xs = boundary.map(p => p[0]), ys = boundary.map(p => p[1]);
    const minX = Math.min(...xs), minY = Math.min(...ys), maxX = Math.max(...xs), maxY = Math.max(...ys);
    const resolution = config.map.resolutionM;
    let best = null, bestClearance = -Infinity;
    const preferred = [minX + (maxX - minX) / 6, minY + (maxY - minY) / 5];
    if (geo.pointFree(preferred) && geo.bodyClearance(preferred) > config.safety.stopDistanceM) best = preferred;
    if (!best) {
      for (let y = minY + resolution / 2; y < maxY; y += resolution) for (let x = minX + resolution / 2; x < maxX; x += resolution) {
        const p = [x, y];
        if (!geo.pointFree(p)) continue;
        const clearance = geo.bodyClearance(p);
        if (clearance > bestClearance) { bestClearance = clearance; best = p; }
      }
    }
    if (!best) return false;
    pose = { x: best[0], y: best[1], yaw: 0 };
    return true;
  }
  function usable() {
    if (!configValid) { lock('配置无效：必须更新有效配置后人工清锁'); return false; }
    if (faults.size) { lock([...faults].map(type => FAULTS[type]).join('；')); return false; }
    if (!geo.pointFree(point())) { lock('当前位置不满足整车外廓净空'); return false; }
    return true;
  }
  function updateConfig(next) {
    const wasLocked = state === 'LOCKED';
    invalidate(); target = null;
    const checked = validateConfig(next);
    if (!checked.valid) { configValid = false; lock(`配置无效：${checked.errors.join('；')}`); return snapshot(); }
    let copied;
    try { copied = structuredClone(next); }
    catch { configValid = false; lock('配置无法安全复制，请使用普通JSON数据'); return snapshot(); }
    const copiedCheck = validateConfig(copied);
    if (!copiedCheck.valid) { configValid = false; lock(`配置副本无效：${copiedCheck.errors.join('；')}`); return snapshot(); }
    config = copied; geo = geometry(config.map); configValid = true;
    if (!initialPose()) { lock('地图内没有满足整车外廓净空的初始位置'); return snapshot(); }
    state = wasLocked || faults.size ? 'LOCKED' : 'IDLE';
    reason = state === 'LOCKED' ? '配置已更新，保持锁停；解除原因后人工清锁' : `配置已更新，旧路径已清除。${MODEL}`;
    return snapshot();
  }
  function selectTarget(next) {
    invalidate(); target = null;
    if (state === 'LOCKED') { reason = '保持锁停，请先解除故障原因并人工清锁'; return snapshot(); }
    state = 'IDLE';
    if (!isPoint(next) || !geo.pointFree(next)) { reason = '目标无效：需要有限坐标且满足整车外廓净空，旧路径已清除'; return snapshot(); }
    target = next.slice(); reason = '目标已选择，请规划路径'; return snapshot();
  }
  function plan() {
    invalidate();
    if (state === 'LOCKED') { reason = '锁停状态禁止规划，请先解除原因并人工清锁'; return snapshot(); }
    state = 'IDLE';
    if (!usable()) return snapshot();
    if (!target) { reason = '请先选择有效目标'; return snapshot(); }
    // Known geometry needs the same stopping clearance as the synthetic range gate.
    const planningMap = clone(config.map);
    planningMap.vehicle.safetyMarginM = Math.max(planningMap.vehicle.safetyMarginM, config.safety.stopDistanceM + 0.001);
    if (planningMap.vehicle.safetyMarginM > 1) { reason = '停止距离过大，超出当前仿真规划安全余量上限1米'; return snapshot(); }
    const result = planPath(planningMap, point(), target);
    if (result.error) { reason = `${result.error}（仿真规划同时保留停止距离）`; return snapshot(); }
    path = result.path; waypoint = 1; state = 'READY'; reason = '路径已就绪，等待手动启动'; return snapshot();
  }
  function start() {
    if (state === 'LOCKED') { zero(); reason = '锁停状态禁止启动，请解除原因并人工清锁、重新规划'; return snapshot(); }
    if (!usable()) return snapshot();
    if (!['READY', 'PAUSED'].includes(state) || path.length < 2) { zero(); reason = '必须先规划有效路径，然后手动启动'; return snapshot(); }
    if (geo.bodyClearance(point()) <= config.safety.stopDistanceM) { lock('外廓距离低于停止阈值，禁止启动'); return snapshot(); }
    state = 'RUNNING'; reason = `仿真运行中。${MODEL}`; return snapshot();
  }
  function pause() {
    zero();
    if (state === 'RUNNING' || state === 'READY') { state = 'PAUSED'; reason = '已暂停，需手动继续'; }
    return snapshot();
  }
  function stop(message = '软件锁停；不是物理急停') {
    lock(typeof message === 'string' && message.trim() ? message.slice(0, 300) : '软件锁停'); return snapshot();
  }
  function injectFault(type) {
    if (typeof type !== 'string' || !Object.hasOwn(FAULTS, type)) { lock('未知故障类型，保守锁停'); return snapshot(); }
    faults.add(type); lock(FAULTS[type]); return snapshot();
  }
  function resolveFault(type) {
    if (typeof type !== 'string' || !Object.hasOwn(FAULTS, type)) { reason = '未知故障类型，未解除任何故障'; return snapshot(); }
    faults.delete(type);
    if (state === 'LOCKED') reason = faults.size ? '部分原因已解除，仍有故障；保持锁停' : '故障原因已解除；仍锁停，请人工清锁，再重新规划和启动';
    return snapshot();
  }
  function clearFaults() {
    if (state !== 'LOCKED') { reason = '当前没有锁停；清锁操作不会启动运动'; return snapshot(); }
    if (!usable()) return snapshot();
    if (geo.bodyClearance(point()) <= config.safety.stopDistanceM) { lock('停止距离条件仍不满足，不能清锁；请修改配置或地图'); return snapshot(); }
    invalidate(); target = null; state = 'IDLE'; reason = '已人工清锁，仍未启动；请重新选择目标并规划'; return snapshot();
  }
  function tick(dtSeconds) {
    if (typeof dtSeconds !== 'number' || !Number.isFinite(dtSeconds) || dtSeconds <= 0 || dtSeconds > 0.2) {
      lock('时间步长无效或超过0.2秒，可能发生卡顿；禁止静默截断dt'); return snapshot();
    }
    elapsedS += dtSeconds;
    if (state !== 'RUNNING') { zero(); return snapshot(); }
    if (dtSeconds * 1000 >= config.safety.commandTimeoutMs) { lock('控制更新间隔达到通信超时阈值'); return snapshot(); }
    if (!usable()) return snapshot();
    if (!target || path.length < 2 || waypoint >= path.length) { lock('路径失效，已清除路径'); return snapshot(); }
    const clearance = geo.bodyClearance(point());
    if (clearance <= config.safety.stopDistanceM) { lock(clearance <= config.safety.criticalDistanceM ? '外廓距离达到危险阈值' : '外廓距离达到停止阈值'); return snapshot(); }
    if (!geo.segmentFree(point(), path[waypoint])) { lock('运动段连续净空检查失败，路径已清除'); return snapshot(); }
    const next = path[waypoint], remaining = distance(point(), next);
    if (remaining <= 1e-9) {
      waypoint++;
      if (waypoint >= path.length) { zero(); state = 'ARRIVED'; reason = '已到达目标并停止'; return snapshot(); }
      zero(); return snapshot();
    }
    const desiredYaw = Math.atan2(next[1] - pose.y, next[0] - pose.x), angle = wrap(desiredYaw - pose.yaw);
    const v = config.map.vehicle, cap = Math.min(v.maxSpeedMps, clearance <= config.safety.slowDistanceM ? config.safety.slowSpeedMps : v.maxSpeedMps);
    const radius = v.radiusM + v.safetyMarginM;
    if (Math.abs(angle) > 1e-10) {
      linearMps = 0;
      angularRadps = Math.sign(angle) * Math.min(v.maxYawRateRadps, cap / radius, Math.abs(angle) / dtSeconds);
      pose.yaw = wrap(pose.yaw + angularRadps * dtSeconds);
      reason = `仿真原地转向；外廓速度受限。${MODEL}`;
      return snapshot();
    }
    angularRadps = 0;
    linearMps = Math.min(cap, linearMps + v.maxAccelMps2 * dtSeconds, remaining / dtSeconds);
    const move = linearMps * dtSeconds;
    const proposed = [pose.x + (next[0] - pose.x) * move / remaining, pose.y + (next[1] - pose.y) * move / remaining];
    if (!geo.segmentFree(point(), proposed) || geo.bodyClearance(proposed) <= config.safety.stopDistanceM) { lock('运动段触及外廓安全停止距离，路径已清除'); return snapshot(); }
    pose.x = proposed[0]; pose.y = proposed[1]; reason = `仿真前进中。${MODEL}`;
    if (remaining - move <= 1e-9) {
      waypoint++; zero();
      if (waypoint >= path.length) { state = 'ARRIVED'; reason = '已到达目标并停止'; }
    }
    return snapshot();
  }
  updateConfig(initialConfig);
  return { snapshot, selectTarget, plan, start, pause, stop, clearFaults, injectFault, resolveFault, updateConfig, tick };
}
