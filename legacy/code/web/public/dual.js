import { validateConfig } from './core/config.js';

// This page renders server snapshots only. No simulation, planner, or local tick.
const $ = id => document.getElementById(id);
const clone = value => JSON.parse(JSON.stringify(value));
const POLL_MS = 400, HEARTBEAT_MS = 400, STALE_MS = 1200;
const roles = ['状态总览', '任务展示', '定位展示', '接近告警展示', '电源信息', '诊断信息', '教学展示', '日志展示'];
const roleCodes = ['status', 'mission', 'localization', 'proximity', 'power', 'diagnostics', 'education', 'logs'];
const faultNames = { obstacle: '未知障碍', localization: '定位失效', sensor: '测距失效', communication: '控制通信超时', estop: '模拟急停' };
const stateNames = { IDLE: '待命', LOCKED: '锁停', READY: '路径就绪', RUNNING: '仿真运行', PAUSED: '已暂停', ARRIVED: '已到达' };
const sensorNames = { front: '正前', 'front-left': '左前', 'front-right': '右前', left: '左侧', right: '右侧' };
const vehicleFields = [
  ['radiusM', '车辆半径', '米', .05, 2, .01], ['safetyMarginM', '安全余量', '米', .01, 1, .01],
  ['maxSpeedMps', '最大线速度', '米/秒', .001, .1, .001], ['maxYawRateRadps', '最大角速度', '弧度/秒', .001, .3, .001],
  ['maxAccelMps2', '最大加速度', '米/秒²', .001, .1, .001],
];
const safetyFields = [
  ['criticalDistanceM', '危险距离', '米', .05, .5, .01], ['stopDistanceM', '停止距离', '米', .5, 2, .01],
  ['slowDistanceM', '减速距离', '米', .3, 3, .01], ['slowSpeedMps', '减速速度', '米/秒', .001, .1, .001],
  ['commandTimeoutMs', '控制新鲜度', '毫秒', 50, 250, 1], ['sensorFreshnessMs', '测距有效期', '毫秒', 100, 400, 1],
  ['sensorSlotMs', '测距时隙', '毫秒', 20, 100, 1], ['localizationFreshnessMs', '定位有效期', '毫秒', 50, 150, 1],
];
let token = '', session = 0, snapshot = null, config = null, draft = null;
let lease = null, fresh = false, lastRead = 0, lastReadAt = null;
let pollBusy = false, pollTimer = null, heartbeatTimer = null, heartbeatQueued = false;
let writeTail = Promise.resolve(), writesInFlight = 0, writeVersion = 0;
let commandPending = false, configBusy = false, pairing = false, acquiring = false;
let draftDirty = false, selectedPoint = null, mapProjection = null, logsSignature = '';
let foregroundGeneration = 0, pendingGoalExpiresAt = 0;
const attemptedGoals = new Set();
const nodeForms = new Map();

function text(value) {
  const result = String(value ?? '');
  return token ? result.split(token).join('[令牌已隐藏]') : result;
}
function el(tag, className, content) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (content !== undefined) node.textContent = text(content);
  return node;
}
function tell(message, error = false) {
  $('notice').textContent = text(message);
  $('notice').classList.toggle('error', error);
}
function number(value, digits = 2) { return Number.isFinite(value) ? value.toFixed(digits) : '—'; }
function chip(node, content, kind = '') { node.textContent = text(content); node.className = `chip ${kind}`.trim(); }
function live() { return Boolean(token && fresh && !document.hidden && performance.now() - lastRead < STALE_MS); }
function controlling() { return Boolean(live() && lease && lease.bootId === snapshot?.bootId); }
function goalKey(goal) { return JSON.stringify([goal.bootId, goal.id]); }
function currentPendingGoal() {
  const goal = snapshot?.pendingGoal;
  if (!live() || !goal || typeof goal.id !== 'string' || !goal.id ||
      goal.bootId !== snapshot.bootId || goal.configRevision !== snapshot.configRevision ||
      !Array.isArray(goal.target) || goal.target.length !== 2 || !goal.target.every(Number.isFinite) ||
      performance.now() >= pendingGoalExpiresAt || attemptedGoals.has(goalKey(goal))) return null;
  return goal;
}
function canAcceptGoal() {
  return Boolean(currentPendingGoal() && controlling() && !commandPending && !configBusy &&
    ['IDLE', 'READY', 'PAUSED', 'ARRIVED'].includes(snapshot.simulation.state));
}
function renderPendingGoal() {
  const goal = currentPendingGoal();
  $('pending-goal').hidden = !goal;
  $('pending-goal-details').textContent = goal ? `X ${number(goal.target[0])} / Y ${number(goal.target[1])} 米 · 剩余 ${Math.ceil((pendingGoalExpiresAt - performance.now()) / 1000)} 秒` : '';
  $('accept-goal').disabled = !canAcceptGoal();
}
function queueWrite(task) {
  const result = writeTail.then(task);
  writeTail = result.catch(() => {});
  return result;
}
class ApiError extends Error {
  constructor(status) { super(`HTTP ${status}`); this.status = status; }
}
async function api(path, { method = 'GET', body, auth = token, keepalive = false } = {}) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 1100);
  const headers = { Authorization: `Bearer ${auth}` };
  if (method !== 'GET') Object.assign(headers, { 'Content-Type': 'application/json', 'X-Robot-Request': '1' });
  try {
    const response = await fetch(path, {
      method, headers, body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store', credentials: 'omit', redirect: 'error', signal: controller.signal, keepalive,
    });
    if (!response.ok) throw new ApiError(response.status);
    return await response.json();
  } finally { clearTimeout(timer); }
}
function stopHeartbeat() {
  clearInterval(heartbeatTimer); heartbeatTimer = null;
}
function dropLease() {
  stopHeartbeat(); lease = null;
}
function unavailable(message) {
  fresh = false; dropLease();
  tell(message, true); renderAvailability();
}
function apiFailure(error, operation) {
  const labels = { 400: '请求被拒绝，请检查输入与状态', 401: '管理令牌无效，请重新配对', 403: '当前令牌或来源没有权限', 409: '租约、序号或配置版本冲突，请重新读取并人工申请控制' };
  const reason = labels[error.status] || (error.status ? `服务返回 HTTP ${error.status}` : '连接中断或请求超时，结果未确认');
  unavailable(`${operation}：${reason}。旧数据不可用，不会重试控制或自动启动。`);
  if (error.status === 401 || error.status === 403) {
    token = ''; session++; clearInterval(pollTimer); pollTimer = null;
  }
  renderAvailability();
}
function validateSnapshot(value) {
  if (!value || typeof value.bootId !== 'string' || value.mode !== 'network-simulation' || value.hardwareEnabled !== false ||
      value.simulation?.simulationOnly !== true || !Array.isArray(value.nodes) || !Number.isSafeInteger(value.configRevision)) {
    throw new Error('不支持的状态契约');
  }
}
function acceptSnapshot(value, requestedAt = performance.now()) {
  validateSnapshot(value);
  const goal = value.pendingGoal;
  const expiresAt = Number.isFinite(goal?.remainingMs) && goal.remainingMs > 0 ? requestedAt + goal.remainingMs : 0;
  pendingGoalExpiresAt = goal && snapshot?.pendingGoal && goalKey(goal) === goalKey(snapshot.pendingGoal)
    ? Math.min(pendingGoalExpiresAt, expiresAt) : expiresAt;
  const reboot = snapshot && value.bootId !== snapshot.bootId;
  if (reboot) {
    dropLease(); selectedPoint = null;
    tell('主控启动标识已变化，旧控制权已清除。请检查新状态后重新申请；不会自动清锁或启动。', true);
  }
  snapshot = value;
  if (value.warning) tell(`主控配置警告：${value.warning} 请显式保存有效配置后再申请运动。`, true);
  if (lease && (!value.lease || lease.bootId !== value.bootId)) {
    dropLease(); tell('控制租约已被主控撤销或过期。保持观察，请人工重新申请控制。', true);
  }
  fresh = true; lastRead = performance.now(); lastReadAt = new Date();
  renderSnapshot();
}
function acceptConfig(value, replaceDraft = false) {
  if (!validateConfig(value).valid) throw new Error('配置契约无效');
  config = clone(value);
  if (!draftDirty || replaceDraft || !draft) {
    draft = clone(value); draftDirty = false; fillConfigForm();
  }
  renderConfigStatus(); renderMap();
}
function renderConfigStatus() {
  const conflict = draft && snapshot && draft.revision !== snapshot.configRevision;
  chip($('config-status'), config ? `版本 ${config.revision}${conflict ? ' · 草稿版本过期' : ''}` : '尚未读取', conflict ? 'warning' : '');
  $('draft-status').textContent = conflict ? '配置已变化：旧草稿不可提交，请放弃草稿并重新读取。' : draftDirty ? '有未应用修改；地图与运行仍使用服务端配置。' : draft ? '草稿与已读取配置一致' : '等待读取配置';
}
function renderAvailability() {
  const available = live(), own = controlling(), stale = !available;
  document.body.classList.toggle('is-stale', stale);
  $('connection-state').textContent = pairing ? '正在配对' : !token ? '未配对' : document.hidden ? '后台 / 已停续租' : available ? '已连接' : '断线 / 数据不可用';
  $('last-read').textContent = lastReadAt ? lastReadAt.toLocaleTimeString('zh-CN', { hour12: false }) : '尚无数据';
  chip($('freshness'), available ? '权威数据可用' : snapshot ? '旧数据不可用' : '无可用数据', available ? 'good' : 'warning');
  $('map-unavailable').hidden = Boolean(available && config && config.revision === snapshot?.configRevision);
  $('map-unavailable').textContent = !snapshot ? '尚无权威地图数据' : !available ? '旧数据不可用 · 地图已冻结' : '配置版本同步中 · 地图不可用';
  $('pair-button').disabled = pairing;
  $('disconnect').disabled = !token && !pairing;
  $('acquire').disabled = !available || acquiring || Boolean(lease || snapshot?.lease) || configBusy;
  $('release').disabled = !lease;
  $('target-fields').disabled = !own || commandPending || configBusy;
  for (const button of document.querySelectorAll('[data-action]')) button.disabled = !own || commandPending || configBusy;
  const s = snapshot?.simulation?.state;
  $('start').disabled ||= !['READY', 'PAUSED'].includes(s);
  $('pause').disabled ||= s !== 'RUNNING';
  $('plan').disabled ||= !snapshot?.simulation?.target || s === 'LOCKED' || s === 'RUNNING';
  $('clear-faults').disabled ||= s !== 'LOCKED';
  for (const button of document.querySelectorAll('[data-fault]')) button.disabled = !own || commandPending || configBusy;
  $('config-fields').disabled = !available || !draft || configBusy;
  $('reload-config').disabled = !available || configBusy;
  $('save-config').disabled = !own || !draft || configBusy || commandPending || draft.revision !== snapshot?.configRevision;
  $('lease-description').textContent = own ? `本席位持控：${text(snapshot?.lease?.owner || $('owner').value)}。最近主控报告剩余 ${number(snapshot?.lease?.remainingMs, 0)} ms。` : !available ? '控制权不可用。恢复连接后仅观察，不自动续控。' : snapshot?.lease ? `其它席位持控：${text(snapshot.lease.owner)}，最近报告剩余 ${number(snapshot.lease.remainingMs, 0)} ms。不会抢占。` : '只读观察。申请控制不会解锁或启动。';
  for (const form of nodeForms.values()) {
    form.fieldset.disabled = !available || s === 'RUNNING' || form.pending;
    form.button.disabled = !available || s === 'RUNNING' || form.pending || !form.dirty;
  }
  renderConfigStatus(); renderPendingGoal();
}
async function poll() {
  if (!token || document.hidden || pollBusy) return;
  if (fresh && performance.now() - lastRead >= STALE_MS) unavailable('权威状态超时，旧数据不可用。控制权已在本页清除；恢复后需重新申请。');
  pollBusy = true;
  const epoch = session, version = writeVersion, requestedAt = performance.now();
  try {
    const state = await api('/api/state');
    if (epoch !== session || document.hidden) return;
    validateSnapshot(state);
    // A GET issued before a write must never overwrite that write's newer state.
    if (writesInFlight || version !== writeVersion) return;
    const restored = !fresh;
    if (!config || config.revision !== state.configRevision || snapshot?.bootId !== state.bootId) {
      const nextConfig = await api('/api/config');
      if (epoch !== session || document.hidden || writesInFlight || version !== writeVersion) return;
      if (nextConfig.revision !== state.configRevision) return;
      acceptConfig(nextConfig);
    }
    acceptSnapshot(state, requestedAt);
    if (restored) tell('已恢复权威数据。当前只读观察；请人工申请控制、清锁、规划与启动。');
    const result = await api('/api/logs');
    if (epoch !== session || document.hidden) return;
    renderLogs(result.logs);
  } catch (error) {
    if (epoch === session) apiFailure(error, '读取失败');
  } finally {
    pollBusy = false; renderAvailability();
  }
}
function beginPolling() {
  clearInterval(pollTimer); pollTimer = setInterval(poll, POLL_MS);
}
function beginHeartbeat() {
  stopHeartbeat();
  heartbeatTimer = setInterval(() => {
    if (!controlling()) {
      if (lease) unavailable('权威数据不新鲜，已停止续租。旧数据不可用，请检查连接。');
      else stopHeartbeat();
      return;
    }
    if (heartbeatQueued) return;
    heartbeatQueued = true;
    control('heartbeat', [], true).finally(() => { heartbeatQueued = false; });
  }, HEARTBEAT_MS);
}
async function control(action, args = [], silent = false) {
  const current = lease, epoch = session;
  if (!current || !controlling()) return;
  if (!silent) { commandPending = true; renderAvailability(); }
  try {
    await queueWrite(async () => {
      if (epoch !== session || current !== lease || !controlling()) return;
      if (action === 'acceptGoal') {
        const goal = currentPendingGoal();
        if (!goal || goal.id !== args[0] || configBusy || !['IDLE', 'READY', 'PAUSED', 'ARRIVED'].includes(snapshot.simulation.state)) return;
        attemptedGoals.add(goalKey(goal)); renderPendingGoal();
      }
      writesInFlight++; writeVersion++;
      const requestedAt = performance.now();
      try {
        const result = await api('/api/control', { method: 'POST', body: { bootId: current.bootId, leaseId: current.id, sequence: current.next++, action, args } });
        if (epoch !== session || current !== lease || document.hidden) return;
        acceptSnapshot(result, requestedAt);
        if (!silent) tell(result.simulation.reason, result.simulation.state === 'LOCKED');
      } catch (error) {
        if (epoch === session) apiFailure(error, silent ? '心跳失败' : '控制请求失败');
      } finally { writesInFlight--; writeVersion++; }
    });
  } finally {
    if (!silent) commandPending = false;
    renderAvailability();
  }
}
// Stop renewals synchronously; queued commands are invalidated before release waits
// for any in-flight write. The one best-effort release shares the same sequence.
function relinquish(message = '', { keepalive = true } = {}) {
  const current = lease, auth = token;
  dropLease(); renderAvailability();
  if (message) tell(message);
  if (!current || !auth) return Promise.resolve();
  return releaseCaptured(current, auth, keepalive);
}
function releaseCaptured(current, auth, keepalive = true) {
  return queueWrite(async () => {
    writesInFlight++; writeVersion++;
    try {
      await api('/api/control', { method: 'POST', auth, keepalive, body: { bootId: current.bootId, leaseId: current.id, sequence: current.next++, action: 'release', args: [] } });
    } catch { /* No retries: server TTL remains the fallback safety boundary. */ }
    finally { writesInFlight--; writeVersion++; }
  });
}

$('pair-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (pairing) return;
  const entered = $('token').value.trim();
  $('token').value = '';
  if (!entered) return;
  pairing = true;
  session++; const epoch = session;
  renderAvailability();
  await relinquish();
  if (epoch !== session) { pairing = false; renderAvailability(); return; }
  clearInterval(pollTimer); token = entered; fresh = false; selectedPoint = null;
  snapshot = null; config = null; draft = null; draftDirty = false; lastReadAt = null; logsSignature = '';
  for (const form of nodeForms.values()) { form.dirty = false; form.pending = false; }
  renderAvailability(); tell('正在认证并读取主控状态与完整配置……');
  try {
    const requestedAt = performance.now();
    const [state, nextConfig] = await Promise.all([api('/api/state'), api('/api/config')]);
    if (epoch !== session) return;
    validateSnapshot(state);
    if (nextConfig.revision !== state.configRevision) throw new ApiError(409);
    acceptConfig(nextConfig, true); acceptSnapshot(state, requestedAt);
    tell('配对成功，当前只读观察。申请控制后仍需人工清锁、选点与规划。');
    beginPolling();
    if (document.hidden) { fresh = false; dropLease(); }
  } catch (error) {
    if (epoch === session) { apiFailure(error, '配对失败'); token = ''; }
  } finally { pairing = false; renderAvailability(); }
});
$('disconnect').addEventListener('click', () => {
  relinquish(); session++; token = ''; $('token').value = ''; fresh = false;
  clearInterval(pollTimer); pollTimer = null;
  tell('已忘记内存中的令牌，并尝试释放控制。留存快照仅供辨识，旧数据不可用。'); renderAvailability();
});
$('lease-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!live() || acquiring || lease || snapshot?.lease) return;
  const owner = $('owner').value.trim();
  if (!owner || owner.length > 40) return;
  const epoch = session, expectedBoot = snapshot.bootId, foreground = foregroundGeneration, auth = token;
  acquiring = true; renderAvailability();
  try {
    await queueWrite(async () => {
      if (epoch !== session || !live()) return;
      writesInFlight++; writeVersion++;
      try {
        const result = await api('/api/lease', { method: 'POST', body: { owner } });
        if (typeof result.bootId !== 'string' || typeof result.leaseId !== 'string' || result.nextSequence !== 1) throw new Error('租约契约无效');
        const granted = { bootId: result.bootId, id: result.leaseId, next: result.nextSequence };
        if (epoch !== session || foreground !== foregroundGeneration) {
          releaseCaptured(granted, auth);
          return;
        }
        lease = granted;
        if (document.hidden || result.bootId !== expectedBoot || !live()) {
          relinquish('页面已离开前台或主控已重启，新授租约不再使用。请重新读取后申请。');
          return;
        }
        beginHeartbeat();
        tell('已取得控制租约，仍保持锁停。请解除原因并人工清锁，然后重新选点、规划与手动启动。');
      } catch (error) { if (epoch === session) apiFailure(error, '申请控制失败'); }
      finally { writesInFlight--; writeVersion++; }
    });
  } finally { acquiring = false; renderAvailability(); }
});
$('release').addEventListener('click', () => relinquish('已立即停止心跳并尝试释放控制。不会自动再次申请。'));
$('accept-goal').addEventListener('click', () => {
  const pendingGoal = currentPendingGoal();
  if (!pendingGoal || !canAcceptGoal()) { renderPendingGoal(); return; }
  control('acceptGoal', [pendingGoal.id]);
});
for (const button of document.querySelectorAll('[data-action]')) button.addEventListener('click', () => control(button.dataset.action));
$('target-form').addEventListener('submit', event => {
  event.preventDefault();
  const point = [$('target-x').valueAsNumber, $('target-y').valueAsNumber];
  if (!point.every(Number.isFinite)) return;
  selectedPoint = point; renderMap(); control('selectTarget', [point]);
});
for (const id of ['target-x', 'target-y']) $(id).addEventListener('input', () => {
  const point = [$('target-x').valueAsNumber, $('target-y').valueAsNumber];
  selectedPoint = point.every(Number.isFinite) ? point : null; renderMap();
});
$('map').addEventListener('click', event => {
  if (!controlling() || !mapProjection || config?.revision !== snapshot?.configRevision) return;
  const svg = $('map'), ctm = svg.getScreenCTM();
  if (!ctm) return;
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(ctm.inverse());
  const world = mapProjection.inverse(point.x, point.y);
  if (!world.every(Number.isFinite)) return;
  selectedPoint = world.map(n => Math.round(n * 100) / 100);
  $('target-x').value = selectedPoint[0]; $('target-y').value = selectedPoint[1];
  renderMap(); tell('已填入待发送坐标。点击“发送选点”后由主控验证，地图点击本身不发运动命令。');
});
function background() {
  foregroundGeneration++;
  fresh = false;
  relinquish('页面进入后台，心跳已停止并尝试释放控制。返回后只读取，不自动续控。');
  renderAvailability();
}
document.addEventListener('visibilitychange', () => {
  if (document.hidden) background();
  else { fresh = false; renderAvailability(); poll(); }
});
window.addEventListener('pagehide', background);
window.addEventListener('pageshow', event => { if (event.persisted) { fresh = false; dropLease(); poll(); } });

function renderSnapshot() {
  const s = snapshot.simulation;
  $('revision').textContent = String(snapshot.configRevision);
  $('boot-id').textContent = text(snapshot.bootId.slice(0, 12));
  $('boot-id').title = text(snapshot.bootId);
  chip($('motion-state'), stateNames[s.state] || s.state || '未知', s.state === 'LOCKED' ? 'bad' : s.state === 'RUNNING' ? 'good' : '');
  $('motion-reason').textContent = text(s.reason);
  const values = [
    ['位置 X / Y', `${number(s.pose?.x)} / ${number(s.pose?.y)} 米`], ['朝向', `${number(s.pose?.yaw)} 弧度`],
    ['线速度', `${number(s.linearMps, 3)} 米/秒`], ['角速度', `${number(s.angularRadps, 3)} 弧度/秒`],
    ['仿真累计', `${number(s.elapsedS, 1)} 秒`], ['定位', s.localizationValid ? '有效 · SIM' : '无效 · SIM'],
    ['权威目标', s.target ? `${number(s.target[0])}, ${number(s.target[1])}` : '未设置'],
  ];
  $('telemetry').replaceChildren(...values.map(([key, value]) => { const row = el('div'); row.append(el('dt', '', key), el('dd', '', value)); return row; }));
  $('sensors').replaceChildren(...(s.sensors || []).map(sensor => {
    const row = el('tr');
    [sensorNames[sensor.id] || sensor.id, number(sensor.distanceM, 3), `${number(sensor.ageMs, 0)} ms`, sensor.valid ? '有效 · 仿真' : '无效 · 仿真'].forEach(value => row.append(el('td', '', value)));
    return row;
  }));
  for (const [fault, name] of Object.entries(faultNames)) {
    const row = $(`fault-${fault}`), active = s.faults?.includes(fault);
    row.classList.toggle('active', Boolean(active));
    row.querySelector('.fault-label').textContent = `${name}${active ? ' · 已注入' : ' · 未注入'}`;
  }
  renderNodes(snapshot.nodes); renderMap(); renderAvailability();
}
for (const [fault, name] of Object.entries(faultNames)) {
  const row = el('div', 'fault-row'); row.id = `fault-${fault}`;
  row.append(el('span', 'fault-label', name));
  for (const [action, label] of [['injectFault', '注入'], ['resolveFault', '解除原因']]) {
    const button = el('button', action === 'injectFault' ? 'danger' : '', label);
    button.type = 'button'; button.disabled = true; button.dataset.fault = fault;
    button.setAttribute('aria-label', `${label}：${name}`);
    button.addEventListener('click', () => control(action, [fault])); row.append(button);
  }
  $('fault-list').append(row);
}

function svgEl(tag, attributes = {}, content) {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, String(value));
  if (content !== undefined) node.textContent = text(content);
  return node;
}
function renderMap() {
  const map = config?.map, root = $('map-content');
  if (!map) { root.replaceChildren(); mapProjection = null; return; }
  const xs = map.boundary.map(p => p[0]), ys = map.boundary.map(p => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const scale = Math.min(650 / (maxX - minX), 460 / (maxY - minY));
  if (!Number.isFinite(scale) || scale <= 0) return;
  const left = (760 - (maxX - minX) * scale) / 2, bottom = 515;
  const project = p => [left + (p[0] - minX) * scale, bottom - (p[1] - minY) * scale];
  mapProjection = { inverse: (x, y) => [minX + (x - left) / scale, minY + (bottom - y) / scale] };
  const points = list => list.map(p => project(p).join(',')).join(' ');
  const group = svgEl('g');
  group.append(svgEl('polygon', { points: points(map.boundary), class: 'map-boundary' }));
  const step = Math.max(.5, 10 ** Math.floor(Math.log10(Math.max(maxX - minX, maxY - minY) / 5)));
  for (let x = Math.ceil(minX / step) * step, count = 0; x <= maxX && count < 40; x += step, count++) {
    const a = project([x, minY]), b = project([x, maxY]);
    group.append(svgEl('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: 'map-grid' }), svgEl('text', { x: a[0], y: bottom + 22, 'text-anchor': 'middle', class: 'axis-label' }, number(x, 1)));
  }
  for (let y = Math.ceil(minY / step) * step, count = 0; y <= maxY && count < 40; y += step, count++) {
    const a = project([minX, y]), b = project([maxX, y]);
    group.append(svgEl('line', { x1: a[0], y1: a[1], x2: b[0], y2: b[1], class: 'map-grid' }), svgEl('text', { x: left - 12, y: a[1] + 4, 'text-anchor': 'end', class: 'axis-label' }, number(y, 1)));
  }
  group.append(svgEl('text', { x: 720, y: 550, class: 'axis-label' }, 'X / 米'), svgEl('text', { x: 12, y: 25, class: 'axis-label' }, 'Y / 米'));
  map.obstacles.forEach((obstacle, i) => {
    const shape = svgEl('polygon', { points: points(obstacle), class: 'obstacle', tabindex: 0 });
    const label = `障碍 ${i + 1}：${obstacle.map(p => p.map(n => number(n)).join(', ')).join(' / ')} 米`;
    shape.append(svgEl('title', {}, label)); shape.setAttribute('aria-label', label); group.append(shape);
    const p = project(obstacle[0]); group.append(svgEl('text', { x: p[0] + 5, y: p[1] - 7, class: 'map-label' }, `障碍 ${i + 1}`));
  });
  const s = snapshot?.simulation;
  if (s && config.revision === snapshot.configRevision) {
    if (s.path?.length) {
      const route = svgEl('polyline', { points: points(s.path), class: 'route' });
      route.append(svgEl('title', {}, `主控规划路径，共 ${s.path.length} 个点；完整坐标见路径表`)); group.append(route);
    }
    if (s.target) {
      const p = project(s.target), target = svgEl('g');
      target.append(svgEl('circle', { cx: p[0], cy: p[1], r: 7, class: 'target' }), svgEl('path', { d: `M${p[0] - 11},${p[1]}h22 M${p[0]},${p[1] - 11}v22`, class: 'target' }), svgEl('text', { x: p[0] + 13, y: p[1] - 12, class: 'map-label' }, '目标'), svgEl('title', {}, `权威目标 ${s.target.map(n => number(n)).join(', ')} 米`)); group.append(target);
    }
    if (Number.isFinite(s.pose?.x) && Number.isFinite(s.pose?.y)) {
      const p = project([s.pose.x, s.pose.y]), radius = map.vehicle.radiusM * scale;
      const robot = svgEl('g', { transform: `translate(${p[0]} ${p[1]}) rotate(${-s.pose.yaw * 180 / Math.PI})` });
      robot.append(svgEl('circle', { r: (map.vehicle.radiusM + map.vehicle.safetyMarginM) * scale, class: 'robot-clearance' }), svgEl('circle', { r: radius, class: 'robot' }), svgEl('path', { d: `M${-radius * .25},${-radius * .45} L${radius * .55},0 L${-radius * .25},${radius * .45}`, class: 'robot-heading' }), svgEl('title', {}, `车辆 ${number(s.pose.x)}, ${number(s.pose.y)} 米；朝向 ${number(s.pose.yaw)} 弧度`)); group.append(robot);
      group.append(svgEl('text', { x: p[0], y: p[1] + radius + 19, 'text-anchor': 'middle', class: 'map-label' }, '车辆'));
    }
  }
  if (selectedPoint) {
    const p = project(selectedPoint);
    group.append(svgEl('rect', { x: p[0] - 8, y: p[1] - 8, width: 16, height: 16, class: 'draft-target' }), svgEl('text', { x: p[0] + 12, y: p[1] + 19, class: 'map-label' }, '待发送'));
  }
  root.replaceChildren(group);
  $('map-id').textContent = text(map.mapId);
  $('map-caption').textContent = `边界 ${number(minX)}～${number(maxX)} × ${number(minY)}～${number(maxY)} 米；网格配置 ${number(map.resolutionM)} 米。虚线车圈为半径＋安全余量。地图不显示未应用草稿。`;
  const rows = [];
  if (s?.pose) rows.push(['车辆', s.pose.x, s.pose.y]);
  if (s?.target) rows.push(['目标', ...s.target]);
  (s?.path || []).forEach((p, i) => rows.push([`路径 ${i + 1}`, ...p]));
  $('path-table').replaceChildren(...rows.map(([label, x, y]) => {
    const row = el('tr'); row.append(el('td', '', label), el('td', '', number(x, 3)), el('td', '', number(y, 3))); return row;
  }));
}

function makeFields(parent, prefix, specs) {
  for (const [key, label, unit, min, max, step] of specs) {
    const wrapper = el('label', '', `${label}（${unit}）`), input = el('input');
    input.id = `${prefix}-${key}`; input.type = 'number'; input.min = min; input.max = max; input.step = step; input.required = true;
    wrapper.append(input, el('span', 'hint', `${min}～${max} ${unit}`)); $(parent).append(wrapper);
  }
}
makeFields('vehicle-fields', 'vehicle', vehicleFields); makeFields('safety-fields', 'safety', safetyFields);
function fillConfigForm() {
  for (const [key] of vehicleFields) $(`vehicle-${key}`).value = draft.map.vehicle[key];
  for (const [key] of safetyFields) $(`safety-${key}`).value = draft.safety[key];
  renderObstacles(); renderConfigStatus();
}
function markDirty() { draftDirty = true; renderConfigStatus(); }
$('config-fields').addEventListener('input', markDirty);
function rectangle(polygon) {
  if (polygon.length !== 4) return null;
  const xs = [...new Set(polygon.map(p => p[0]))], ys = [...new Set(polygon.map(p => p[1]))];
  if (xs.length !== 2 || ys.length !== 2 || new Set(polygon.map(p => p.join(','))).size !== 4) return null;
  if (polygon.some((p, i) => p[0] !== polygon[(i + 1) % 4][0] && p[1] !== polygon[(i + 1) % 4][1])) return null;
  return [Math.min(...xs), Math.min(...ys), Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)];
}
function renderObstacles() {
  $('obstacle-rows').replaceChildren();
  draft.map.obstacles.forEach((polygon, index) => {
    const row = el('tr'); row.dataset.index = index; row.append(el('td', '', `障碍 ${index + 1}`));
    const rect = rectangle(polygon);
    if (rect) rect.forEach((value, position) => {
      const cell = el('td'), input = el('input');
      input.type = 'number'; input.required = true; input.step = 'any'; input.min = position < 2 ? '-1000' : '0.001'; input.max = '2000'; input.value = value;
      input.setAttribute('aria-label', `障碍 ${index + 1} ${['X 起点', 'Y 起点', '宽', '高'][position]}`);
      cell.append(input); row.append(cell);
    });
    else { const cell = el('td', 'hint', '非矩形，多边形顶点原样保留'); cell.colSpan = 4; row.append(cell); }
    const cell = el('td'), button = el('button', 'danger', '删除'); button.type = 'button';
    button.setAttribute('aria-label', `删除障碍 ${index + 1}`);
    button.addEventListener('click', () => {
      if (!captureObstacles()) return;
      draft.map.obstacles.splice(index, 1); markDirty(); renderObstacles();
    });
    cell.append(button); row.append(cell); $('obstacle-rows').append(row);
  });
  if (!draft.map.obstacles.length) { const row = el('tr'), cell = el('td', 'empty-cell', '暂无障碍，可添加矩形'); cell.colSpan = 6; row.append(cell); $('obstacle-rows').append(row); }
  $('add-obstacle').disabled = draft.map.obstacles.length >= 64;
}
function captureObstacles() {
  const next = clone(draft.map.obstacles);
  for (const row of $('obstacle-rows').querySelectorAll('tr[data-index]')) {
    const inputs = [...row.querySelectorAll('input')];
    if (!inputs.length) continue;
    if (inputs.some(input => !input.reportValidity())) return false;
    const [x, y, width, height] = inputs.map(input => input.valueAsNumber);
    next[Number(row.dataset.index)] = [[x, y], [x + width, y], [x + width, y + height], [x, y + height]];
  }
  draft.map.obstacles = next; return true;
}
$('add-obstacle').addEventListener('click', () => {
  if (!draft || draft.map.obstacles.length >= 64 || !captureObstacles()) return;
  const xs = draft.map.boundary.map(p => p[0]), ys = draft.map.boundary.map(p => p[1]);
  const x = Math.min(...xs) + (Math.max(...xs) - Math.min(...xs)) * .4, y = Math.min(...ys) + (Math.max(...ys) - Math.min(...ys)) * .4;
  const width = (Math.max(...xs) - Math.min(...xs)) * .1, height = (Math.max(...ys) - Math.min(...ys)) * .1;
  draft.map.obstacles.push([[x, y], [x + width, y], [x + width, y + height], [x, y + height]]);
  markDirty(); renderObstacles(); $('obstacle-rows').lastElementChild?.querySelector('input')?.focus();
});
$('reload-config').addEventListener('click', async () => {
  if (!live() || configBusy) return;
  if (draftDirty && !window.confirm('放弃未应用的车辆、安全与障碍修改，并重新读取主控配置？')) return;
  configBusy = true; renderAvailability(); const epoch = session;
  try {
    const result = await api('/api/config');
    if (epoch === session) { acceptConfig(result, true); tell('已重新读取配置，未应用草稿已放弃。'); }
  } catch (error) { if (epoch === session) apiFailure(error, '配置读取失败'); }
  finally { configBusy = false; renderAvailability(); }
});
$('config-form').addEventListener('submit', async event => {
  event.preventDefault();
  if (!controlling() || configBusy || !draft || draft.revision !== snapshot.configRevision || !captureObstacles()) return;
  const proposed = clone(draft);
  for (const [key] of vehicleFields) proposed.map.vehicle[key] = $(`vehicle-${key}`).valueAsNumber;
  for (const [key] of safetyFields) proposed.safety[key] = $(`safety-${key}`).valueAsNumber;
  const check = validateConfig(proposed);
  if (!check.valid) { tell(`配置未发送：${check.errors.join('；')}`, true); return; }
  if (!window.confirm('应用配置将立即停止仿真并撤销控制租约。确认保存？')) return;
  const current = lease, epoch = session;
  configBusy = true; renderAvailability();
  try {
    await queueWrite(async () => {
      if (epoch !== session || current !== lease || !controlling()) return;
      writesInFlight++; writeVersion++;
      try {
        const saved = await api('/api/config', { method: 'PUT', body: { bootId: current.bootId, leaseId: current.id, sequence: current.next++, config: proposed } });
        if (epoch !== session) return;
        dropLease(); acceptConfig(saved, true); fresh = false;
        tell('配置已保存，控制租约已撤销。正在重新读取；不会自动申请或启动。');
      } catch (error) { if (epoch === session) apiFailure(error, '应用配置失败'); }
      finally { writesInFlight--; writeVersion++; }
    });
  } finally { configBusy = false; renderAvailability(); poll(); }
});

for (let index = 0; index < 8; index++) {
  const id = `M10-${String(index + 1).padStart(2, '0')}`;
  const card = el('article', 'node-card'), heading = el('div', 'node-title'), badge = el('span', 'chip', '未连接');
  heading.append(el('h3', '', id), badge); card.append(heading, el('p', 'node-role', `${roles[index]} / ${roleCodes[index]} · SIM · 只读角色`));
  const summary = el('p', 'node-summary', '等待主控上报节点状态'), metrics = el('p', 'node-metrics', '温度与内存尚无上报');
  card.append(summary, metrics);
  const form = el('form'), fieldset = el('fieldset'); fieldset.disabled = true;
  const label = el('label', '', '节点名称'), input = el('input'); input.type = 'text'; input.maxLength = 40; input.autocomplete = 'off'; input.value = roles[index]; input.setAttribute('aria-label', `${id} 名称`); label.append(input);
  const toggleLabel = el('label', 'node-check'), enabled = el('input'); enabled.type = 'checkbox'; enabled.setAttribute('aria-label', `启用 ${id}`); toggleLabel.append(enabled, document.createTextNode('启用该辅助节点'));
  const button = el('button', 'wide', '保存节点设置'); button.type = 'submit'; button.disabled = true;
  fieldset.append(label, toggleLabel, button); form.append(fieldset); card.append(form);
  const note = el('p', 'node-draft-note'); card.append(note);
  const entry = { card, badge, summary, metrics, fieldset, input, enabled, button, note, dirty: false, pending: false };
  nodeForms.set(id, entry); $('node-grid').append(card);
  form.addEventListener('input', () => { entry.dirty = true; note.textContent = '名称 / 启用设置尚未保存'; renderAvailability(); });
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (!live() || snapshot.simulation.state === 'RUNNING' || entry.pending) return;
    const body = { id, label: input.value.trim(), enabled: enabled.checked }, epoch = session;
    if (body.label.length > 40) return;
    entry.pending = true; renderAvailability();
    try {
      await queueWrite(async () => {
        if (epoch !== session || !live() || snapshot.simulation.state === 'RUNNING') return;
        writesInFlight++; writeVersion++;
        try {
          await api('/api/nodes', { method: 'PUT', body });
          if (epoch === session) { entry.dirty = false; note.textContent = '已保存，等待读取确认'; tell(`${id} 设置已保存，固定角色未改变。`); }
        } catch (error) { if (epoch === session) apiFailure(error, `${id} 设置保存失败`); }
        finally { writesInFlight--; writeVersion++; }
      });
    } finally { entry.pending = false; renderAvailability(); }
  });
}
function renderNodes(nodes) {
  for (const [id, form] of nodeForms) {
    const node = nodes.find(item => item.id === id);
    if (!node) { chip(form.badge, '未注册', 'warning'); form.summary.textContent = '主控尚未返回该节点'; continue; }
    chip(form.badge, !node.enabled ? '已禁用' : node.online ? '在线' : '离线', !node.enabled ? '' : node.online ? 'good' : 'warning');
    const report = node.report;
    form.summary.textContent = text(report ? `${report.status === 'warning' ? '告警' : '正常'}：${report.summary || '未提供摘要'}` : '无节点上报；不影响主控导航');
    const metrics = report?.metrics;
    form.metrics.textContent = `接收数据龄 ${number(node.ageMs, 0)} ms / 温度 ${number(metrics?.cpuTempC, 1)} ℃ / 可用内存 ${number(metrics?.freeMemoryMb, 0)} MB`;
    if (!form.dirty && !form.pending) { form.input.value = text(node.label); form.enabled.checked = node.enabled; form.note.textContent = ''; }
  }
}
function renderLogs(logs) {
  if (!Array.isArray(logs)) throw new Error('日志契约无效');
  const signature = JSON.stringify(logs);
  $('logs-status').textContent = `已读取 ${logs.length} 条 · ${new Date().toLocaleTimeString('zh-CN', { hour12: false })}`;
  if (signature === logsSignature) return;
  logsSignature = signature;
  $('log-rows').replaceChildren(...logs.slice(-200).reverse().map(log => {
    const row = el('tr', /error|fault|lock/i.test(log.type) ? 'log-error' : '');
    const date = new Date(log.at);
    const at = Number.isNaN(date.getTime()) ? log.at : date.toLocaleString('zh-CN', { hour12: false });
    [at, log.type, log.message].forEach(value => row.append(el('td', '', value))); return row;
  }));
  if (!logs.length) { const row = el('tr'), cell = el('td', 'empty-cell', '主控暂无日志'); cell.colSpan = 3; row.append(cell); $('log-rows').append(row); }
}
setInterval(renderPendingGoal, 100);
renderAvailability();
