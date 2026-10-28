import { randomUUID } from 'node:crypto';
import { performance } from 'node:perf_hooks';
import { createSimulation } from './public/core/simulation.js';
import { validateConfig } from './public/core/config.js';
import { isPoint, geometry } from './public/core/geometry.js';

export class ServiceError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}
export const NODE_ROLES = ['status', 'mission', 'localization', 'proximity', 'power', 'diagnostics', 'education', 'logs'];
export function defaultNodes() {
  const labels = ['整车状态', '任务进度', '定位质量', '近距状态', '电源观察', '数据质量', '教学展示', '日志维护'];
  return NODE_ROLES.map((role, i) => ({ id: `M10-${String(i + 1).padStart(2, '0')}`, role, label: labels[i], enabled: true }));
}
function fail(message, status = 422) { throw new ServiceError(status, message); }
export function exact(value, keys, required = keys) {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).some(k => !keys.includes(k)) || required.some(k => !Object.hasOwn(value, k))) fail('请求字段缺失或包含未知字段');
}

export class NavigationService {
  constructor(config, { now = () => performance.now(), uuid = () => randomUUID(), nodes = defaultNodes() } = {}) {
    if (!validateConfig(config).valid) fail('配置无效');
    this.now = now; this.uuid = uuid; this.bootId = uuid(); this.configRevision = config.revision;
    this.sim = createSimulation(config); this.sim.stop('服务启动未授权；请申请控制并人工清锁');
    this.goalGeometry = geometry(config.map); this.pendingGoal = null;
    this.lease = null; this.lastTick = now(); this.lastObserved = this.lastTick;
    this.nodes = new Map(nodes.map(n => [n.id, { ...n, received: null, report: null, retired: new Set() }]));
    this.events = []; this.configBusy = false; this.configurationWarning = null; this.storageError = false;
    this.persist = () => {};
  }
  checkpoint() {
    try { this.persist(this.sim.snapshot()); }
    catch { this.storageError = true; this.sim.stop('故障记录持久化失败，拒绝继续运动'); this.lease = null; throw new ServiceError(503,'故障记录保存失败，请维护存储'); }
  }
  log(type, message) {
    this.events.push({ at: new Date().toISOString(), type, message });
    if (this.events.length > 200) this.events.shift();
  }
  check() {
    const now = this.now();
    if (!Number.isFinite(now) || now < this.lastObserved) {
      this.sim.stop('服务时钟异常'); this.lease = null; this.pendingGoal = null;
      throw new ServiceError(503, '服务时钟异常，保持锁停');
    }
    this.lastObserved = now;
    if (this.sim.snapshot().state === 'RUNNING' && now - this.lastTick > 200) {
      this.sim.stop('导航任务卡顿，撤销控制租约'); this.lease = null; this.pendingGoal = null;
      this.log('stall', '导航循环超时锁停');
    }
    if (this.lease && now >= this.lease.expires) {
      this.sim.stop('控制租约已过期，重新连接不自动恢复'); this.lease = null; this.pendingGoal = null;
      this.log('lease-expired', '控制端失联或停止续期，服务锁停');
    }
    if (this.pendingGoal && now >= this.pendingGoal.expires) this.pendingGoal = null;
    return now;
  }
  goalView(now) {
    if (!this.pendingGoal) return null;
    const { id, bootId, configRevision, target, expires } = this.pendingGoal;
    return { id, bootId, configRevision, target: target.slice(), remainingMs: Math.max(0, expires - now) };
  }
  assistantState() {
    const now = this.check(), s = this.sim.snapshot();
    return { bootId: this.bootId, configRevision: this.configRevision, simulationOnly: true,
      hardwareEnabled: false, state: s.state, reason: s.reason, pose: s.pose, target: s.target,
      pendingGoal: this.goalView(now) };
  }
  proposeGoal(value) {
    exact(value, ['bootId', 'configRevision', 'target']);
    const now = this.check();
    if (this.configBusy || this.configurationWarning || this.storageError) fail('配置或存储未就绪', 409);
    if (value.bootId !== this.bootId || value.configRevision !== this.configRevision) fail('目标提案版本已失效', 409);
    if (!isPoint(value.target) || !this.goalGeometry.pointFree(value.target)) fail('目标须为地图内满足外廓净空的有限坐标');
    this.pendingGoal = { id: this.uuid(), bootId: this.bootId, configRevision: this.configRevision,
      target: value.target.slice(), expires: now + 30000 };
    this.log('goal-proposed', '收到助手目标提案，等待人工采纳；未授权运动');
    return this.assistantState();
  }
  assistantStop(value) {
    exact(value, []);
    this.pendingGoal = null; this.lease = null;
    this.sim.stop('助手请求软件锁停；不是实体急停');
    this.checkpoint();
    this.log('assistant-stop', '助手软件锁停并撤销控制租约');
    return this.assistantState();
  }
  acceptGoal(args) {
    if (args.length !== 1 || typeof args[0] !== 'string') fail('需要目标提案ID');
    const goal = this.pendingGoal;
    if (!goal || goal.id !== args[0] || goal.bootId !== this.bootId || goal.configRevision !== this.configRevision) fail('目标提案已失效', 409);
    if (!['IDLE', 'READY', 'PAUSED', 'ARRIVED'].includes(this.sim.snapshot().state)) fail('须先人工清锁并停止当前导航', 409);
    if (this.configurationWarning || this.storageError) fail('配置或存储未就绪', 409);
    this.pendingGoal = null;
    this.sim.selectTarget(goal.target);
    this.sim.plan();
    if (this.sim.snapshot().state !== 'READY') {
      this.checkpoint();
      fail('提案未能生成可用路径；未启动', 409);
    }
  }
  snapshot() {
    const now = this.check();
    return { bootId: this.bootId, mode: 'network-simulation', hardwareEnabled: false, simulation: this.sim.snapshot(),
      configRevision: this.configRevision, pendingGoal: this.goalView(now), warning: this.configurationWarning,
      lease: this.lease ? { owner: this.lease.owner, remainingMs: Math.max(0, this.lease.expires - now) } : null,
      nodes: this.nodeStates(now) };
  }
  acquire(value) {
    exact(value, ['owner']);
    if (typeof value.owner !== 'string' || !value.owner.trim() || value.owner.length > 40) fail('控制端名称须为1至40字符');
    const now = this.check();
    if (this.configBusy) fail('配置保存中', 409);
    if (this.lease) fail('已有控制者，请等待释放或到期', 409);
    this.sim.stop('新控制租约已建立，仍需人工清锁和规划');
    const id = this.uuid();
    this.lease = { id, owner: value.owner.trim(), expires: now + 1500, sequence: 0 };
    this.log('lease', '已建立控制租约，未授权运动');
    return { bootId: this.bootId, leaseId: id, nextSequence: 1, ttlMs: 1500 };
  }
  authorize(value) {
    const now = this.check();
    if (this.configBusy) fail('配置保存中，运动许可已撤销', 409);
    if (value.bootId !== this.bootId || !this.lease || value.leaseId !== this.lease.id) fail('控制会话已失效，请重新申请', 409);
    if (!Number.isSafeInteger(value.sequence) || value.sequence <= this.lease.sequence || value.sequence <= 0) fail('命令序号重复或乱序', 409);
    this.lease.sequence = value.sequence;
    return now;
  }
  command(value) {
    exact(value, ['bootId', 'leaseId', 'sequence', 'action', 'args'], ['bootId', 'leaseId', 'sequence', 'action']);
    const now = this.authorize(value);
    const args = value.args ?? [];
    const noArgs = ['heartbeat', 'release', 'stop', 'clearFaults', 'plan', 'start', 'pause'];
    if (!Array.isArray(args)) fail('args必须为数组');
    if (noArgs.includes(value.action) && args.length !== 0) fail('该操作不接受参数');
    if (['clearFaults','start'].includes(value.action) && (this.configurationWarning || this.storageError)) fail(this.configurationWarning || '存储故障，保持锁停',409);
    if (value.action === 'acceptGoal') this.acceptGoal(args);
    else if (value.action === 'heartbeat') this.lease.expires = now + 1500;
    else if (value.action === 'release') { this.sim.stop('控制端主动释放'); this.lease = null; }
    else if (value.action === 'stop') this.sim.stop('操作者软件锁停，不是实体急停');
    else if (['clearFaults', 'plan', 'start', 'pause'].includes(value.action)) this.sim[value.action]();
    else if (value.action === 'selectTarget') {
      if (args.length !== 1 || !isPoint(args[0])) { this.sim.stop('无效目标命令'); fail('目标应为两个有限坐标'); }
      this.sim.selectTarget(args[0]);
    } else if (['injectFault', 'resolveFault'].includes(value.action)) {
      if (args.length !== 1 || !['obstacle', 'localization', 'sensor', 'communication', 'estop'].includes(args[0])) { if(value.action === 'injectFault') this.sim.stop('无效故障命令，保守锁停'); fail('未知故障类型'); }
      this.sim[value.action](args[0]);
    } else fail('不允许的控制操作');
    if (['release', 'stop', 'injectFault'].includes(value.action)) this.pendingGoal = null;
    this.checkpoint();
    if (value.action !== 'heartbeat') this.log('control', `${value.action}：${this.sim.snapshot().state}`);
    return this.snapshot();
  }
  tick() {
    const now = this.check(), dt = (now - this.lastTick) / 1000;
    this.lastTick = now;
    // check() has already locked any RUNNING mission whose tick gap exceeded 200 ms.
    if (dt > 0 && this.sim.snapshot().state === 'RUNNING') this.sim.tick(dt);
  }
  beginConfig(value) {
    exact(value, ['bootId', 'leaseId', 'sequence', 'config']);
    this.authorize(value);
    this.pendingGoal = null;
    this.sim.stop('正在更改配置，旧路径和控制许可已撤销'); this.lease = null; this.configBusy = true;
  }
  endConfig(config) {
    if (config) { this.pendingGoal = null; this.goalGeometry = geometry(config.map); this.sim.updateConfig(config); this.configRevision = config.revision; }
    this.configBusy = false;
  }
  nodeStates(now = this.check()) {
    return [...this.nodes.values()].map(n => ({ id: n.id, role: n.role, label: n.label, enabled: n.enabled,
      online: n.enabled && n.received !== null && now - n.received < 3000,
      ageMs: n.received === null ? null : Math.max(0, now - n.received), report: n.report ? structuredClone(n.report) : null }));
  }
  validateNodeUpdate(value) {
    exact(value, ['id', 'label', 'enabled']);
    this.check();
    if (!this.nodes.has(value.id) || typeof value.label !== 'string' || !value.label.trim() || value.label.length > 40 || /[\p{C}\p{Zl}\p{Zp}]/u.test(value.label) || typeof value.enabled !== 'boolean') fail('节点设置无效');
    if (this.sim.snapshot().state === 'RUNNING') fail('请先暂停导航再修改辅助节点', 409);
    return { id: value.id, label: value.label.trim(), enabled: value.enabled };
  }
  updateNode(value) {
    const clean = this.validateNodeUpdate(value), node = this.nodes.get(clean.id);
    Object.assign(node, clean);
    if (!node.enabled) node.received = null;
    return this.nodeStates();
  }
  report(nodeId, value) {
    exact(value, ['bootId', 'nodeId', 'session', 'sequence', 'uptimeS', 'status', 'summary', 'metrics'], ['bootId', 'nodeId', 'session', 'sequence', 'uptimeS', 'status', 'summary']);
    const node = this.nodes.get(nodeId), now = this.check();
    if (!node || value.nodeId !== nodeId) fail('节点身份不匹配', 403);
    if (!node.enabled) fail('节点已停用', 409);
    if (value.bootId !== this.bootId) fail('节点报告属于旧服务启动会话', 409);
    if (typeof value.session !== 'string' || !/^[a-zA-Z0-9-]{16,80}$/.test(value.session) || !Number.isSafeInteger(value.sequence) || value.sequence < 0 || !Number.isFinite(value.uptimeS) || value.uptimeS < 0 || value.uptimeS > 1e10 || !['ok', 'warning'].includes(value.status) || typeof value.summary !== 'string' || value.summary.length > 200) fail('节点报告格式错误');
    const metrics = value.metrics ?? {};
    exact(metrics, ['cpuTempC', 'freeMemoryMb'], []);
    for (const [key, val] of Object.entries(metrics)) if (val !== null && (!Number.isFinite(val) || val < (key === 'cpuTempC' ? -50 : 0) || val > (key === 'cpuTempC' ? 200 : 1e7))) fail('节点测量值无效');
    if (node.retired.has(value.session)) fail('旧节点进程会话不能重放', 409);
    if (node.report?.session === value.session && value.sequence <= node.report.sequence) fail('旧节点报告不能刷新在线状态', 409);
    if (node.report && node.report.session !== value.session) {
      if (node.received !== null && now - node.received < 3000) fail('节点已有在线进程，请停止原进程并等待到期', 409);
      if (node.retired.size >= 64) fail('节点会话更换次数已达限制，请维护服务', 409);
      node.retired.add(node.report.session);
    }
    node.report = structuredClone({ ...value, metrics }); node.received = now;
    return { accepted: true, nodeId, simulationOnly: true };
  }
  view(nodeId) {
    this.check(); const node = this.nodes.get(nodeId);
    if (!node || !node.enabled) fail('节点不可用', 403);
    const s = this.sim.snapshot();
    return { bootId: this.bootId, nodeId, role: node.role, label: node.label, enabled: node.enabled, simulationOnly: true,
      state: s.state, reason: s.reason, pose: s.pose, target: s.target, sensors: s.sensors, configRevision: this.configRevision };
  }
  shutdown() { this.pendingGoal = null; this.sim.stop('服务正在关闭'); this.lease = null; }
}
