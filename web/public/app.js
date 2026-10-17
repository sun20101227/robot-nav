import { restoreLatch, persistLatch, clearStoredLatch } from './latch.js';

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const clone = value => JSON.parse(JSON.stringify(value));
const number = (value, digits = 2) => Number.isFinite(value) ? value.toFixed(digits) : '—';
const stateNames = { IDLE: '待命', READY: '路径就绪', RUNNING: '正在仿真', PAUSED: '已暂停', LOCKED: '已锁停', ARRIVED: '已到达' };
const faultNames = { obstacle: '未知障碍', localization: '定位失效', sensor: '测距失效', communication: '通信中断', estop: '模拟急停' };
const pageNames = { overview: '导航仿真', map: '场地地图', settings: '车辆与安全', power: '电源与预算', chat: '语音与对话', help: '操作帮助与日志' };
const svgNS = 'http://www.w3.org/2000/svg';
let api, core, planner, sim, draft, persisted, snapshot;
let dirty = false, editSerial = 0, saving = false, loading = false, connected = false;
let currentPage = 'overview', editorTool = 'select', selectedObstacle = -1, drag = null;
let keyboardTarget = null, lastFrame = null, lastPaint = 0, previousState = '';
let chatBusy = false;
let latchStorageFailed = false;
const chatHistory = [], logs = [];

function restoreSimulationLatch() {
  try {
    snapshot = restoreLatch(localStorage, sim);
    const probe = 'robot-nav-storage-check';
    localStorage.setItem(probe, '1');
    localStorage.removeItem(probe);
    latchStorageFailed = false;
  } catch {
    latchStorageFailed = true;
    snapshot = sim.stop('无法读取或写入故障锁存；请恢复本地存储后重新载入。');
  }
}
function persistSimulationLatch() {
  try { persistLatch(localStorage, snapshot); }
  catch {
    latchStorageFailed = true;
    snapshot = sim.stop('故障锁存写入失败，禁止启动；请恢复本地存储后重新载入。');
  }
}
function clearSimulationLatch() {
  if (latchStorageFailed) { notify('故障锁存存储不可用，不能清锁。请恢复浏览器本地存储后重新载入。', 'error'); return; }
  perform('clearFaults', [], '人工申请清锁，不自动起步');
  if (snapshot?.state !== 'LOCKED') {
    try { clearStoredLatch(localStorage); }
    catch { latchStorageFailed = true; perform('stop', ['故障锁存清除失败']); }
  }
}


const groups = [
  { id: 'vehicle', mount: '#settings-forms', title: '车体外廓与运动上限', note: '半径应包含显示器、支架与突出部件。所有值仅用于仿真。', fields: [
    ['map.vehicle.radiusM', '外接圆半径（m）', 'number', .05, 2, .01, '仿真示例 0.35 m，不是实测外廓。'],
    ['map.vehicle.safetyMarginM', '安全余量（m）', 'number', .01, 1, .01],
    ['map.vehicle.maxSpeedMps', '最高线速度（m/s）', 'number', .001, .1, .001, '验证基线上限 0.10 m/s。'],
    ['map.vehicle.maxYawRateRadps', '最高角速度（rad/s）', 'number', .001, .3, .001, '外廓速度仍受核心约束。'],
    ['map.vehicle.maxAccelMps2', '最大加速度（m/s²）', 'number', .001, .1, .001]
  ] },
  { id: 'safety', mount: '#settings-forms', title: '安全距离与时间预算', note: '这些阈值不是实车标定结果。无效、过期或失联必须拒绝继续运行。', fields: [
    ['safety.stopDistanceM', '停车净距（m）', 'number', .5, 2, .01],
    ['safety.slowDistanceM', '减速净距（m）', 'number', .51, 3, .01],
    ['safety.criticalDistanceM', '紧急净距（m）', 'number', .05, .5, .01],
    ['safety.slowSpeedMps', '减速速度（m/s）', 'number', .001, .1, .001],
    ['safety.commandTimeoutMs', '指令过期（ms）', 'number', 50, 250, 1],
    ['safety.sensorFreshnessMs', '测距过期（ms）', 'number', 100, 400, 1, '须覆盖扫描周期，不可独立放宽。'],
    ['safety.sensorSlotMs', '单路采样时隙（ms）', 'number', 20, 100, 1],
    ['safety.localizationFreshnessMs', '定位过期（ms）', 'number', 50, 150, 1]
  ] },
  { id: 'camera', mount: '#settings-forms', title: '相机与固定标记', note: '仅保存规划参数，不申请相机权限，不采集图像，不实现真实 AprilTag 定位。', fields: [
    ['camera.source', '相机来源', 'select', null, null, null, '仅保存来源记录，不接入设备。'],
    ['camera.width', '图像宽度（px）', 'number', 160, 3840, 1],
    ['camera.height', '图像高度（px）', 'number', 120, 2160, 1],
    ['camera.tagFamily', 'AprilTag 标签族', 'select'],
    ['map.calibrationId', '标定版本标识', 'text', null, null, null, '地图与标定需成对管理。'],
    ['camera.calibrated', '记录已完成标定', 'checkbox', null, null, null, '勾选仅是配置记录，不构成设备验收。']
  ] },
  { id: 'power', mount: '#power-form', title: '功耗与电池参数', note: '默认额定/估算功耗，采购前请用代表工况的实测均值替换。', fields: [
    ['power.displayW', '显示器（W）', 'number', 0, 10000, .1],
    ['power.computerW', '主控与计算（W）', 'number', 0, 10000, .1],
    ['power.motorW', '电机平均负载（W）', 'number', 0, 10000, .1],
    ['power.otherW', '其他设备（W）', 'number', 0, 10000, .1],
    ['power.efficiency', '供电转换效率', 'number', .01, 1, .01, '0.90 表示 90%。'],
    ['power.usableFraction', '可用容量比例', 'number', .01, 1, .01, '包含放电限制、老化与停车预留。'],
    ['power.targetHours', '目标续航（h）', 'number', 2, 168, .1, '项目目标不可低于 2 小时。'],
    ['power.batteryWh', '电池标称能量（Wh）', 'number', 0, 100000, 1, '0 表示尚未确定；比较 Wh 而不是 mAh。']
  ] },
  { id: 'voice', mount: '#voice-forms', title: '本地语音设置', note: '朗读不控制车辆；不启用后台监听。', fields: [
    ['voice.enabled', '启用语音朗读', 'checkbox'],
    ['voice.language', '语言', 'text'],
    ['voice.rate', '朗读语速', 'number', .5, 2, .1],
    ['voice.localOnly', '仅使用本地语音', 'checkbox']
  ] },
  { id: 'chat', mount: '#voice-forms', title: '对话服务设置', note: '默认关闭远程对话。凭据只由服务端管理，网页不保存密钥。', fields: [
    ['chat.enabled', '启用服务端对话', 'checkbox'],
    ['chat.provider', '提供方标识', 'select'],
    ['chat.model', '模型名称（可留空）', 'text', null, null, null, '须与服务端支持的模型对应。'],
    ['chat.systemPrompt', '教学助手提示词', 'textarea']
  ] }
];

function el(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}
function svg(tag, attrs = {}, text) {
  const element = document.createElementNS(svgNS, tag);
  for (const [key, value] of Object.entries(attrs)) element.setAttribute(key, String(value));
  if (text !== undefined) element.textContent = text;
  return element;
}
function getPath(object, path) { return path.split('.').reduce((value, key) => value?.[key], object); }
function setPath(object, path, value) {
  const keys = path.split('.');
  const key = keys.pop();
  keys.reduce((current, part) => current[part], object)[key] = value;
}
function notify(message, type = 'info') {
  const box = $('#feedback');
  box.textContent = message;
  box.className = `notice ${type === 'info' ? '' : type}`;
  box.hidden = false;
  if (type === 'error') log('错误', message);
}
function clearNotice() { $('#feedback').hidden = true; }
function log(kind, message) {
  logs.unshift({ time: new Date().toISOString(), kind, message: String(message) });
  if (logs.length > 200) logs.pop();
  const body = $('#operation-log');
  body.replaceChildren(...logs.map(entry => {
    const tr = el('tr', entry.kind === '错误' ? 'log-error' : '');
    tr.append(el('td', '', new Date(entry.time).toLocaleTimeString('zh-CN', { hour12: false })), el('td', '', entry.kind), el('td', '', entry.message));
    return tr;
  }));
}
function markDirty() { dirty = true; editSerial += 1; updateSaveState(); }
function updateSaveState() {
  $('#save-state').textContent = saving ? '正在保存…' : dirty ? '有未保存修改' : connected ? '设置已保存' : '未连接 · 仅临时仿真';
  $('#save-state').classList.toggle('dirty', dirty || !connected);
  $('#save-config').disabled = !draft || saving || loading;
  $('#save-config').textContent = saving ? '正在保存…' : '保存全部设置';
  $('#export-config').disabled = !draft || Boolean(globalThis.RobotNative);
  $('#revision-info').textContent = draft ? `配置修订号：${draft.revision} · ${connected ? '已连接持久化服务' : '没有确认持久化，关闭页面会丢失草稿'}` : '尚未载入';
}
function buildForms() {
  for (const group of groups) {
    const section = el('article', 'panel settings-panel settings-section');
    const heading = el('div', 'settings-group-header');
    const title = el('div');
    title.append(el('h3', '', group.title), el('p', '', group.note));
    heading.append(title, el('span', 'badge', '仿真参数'));
    const grid = el('div', 'form-grid');
    for (const [path, labelText, type, min, max, step, hint] of group.fields) {
      const label = el('label', type === 'textarea' ? 'field-full' : type === 'checkbox' ? 'checkbox-field' : '');
      const input = el(type === 'textarea' ? 'textarea' : type === 'select' ? 'select' : 'input');
      input.id = `setting-${path.replaceAll('.', '-')}`;
      input.dataset.setting = path;
      if (type === 'select') {
        const choices = { 'camera.source': ['unconfigured', 'simulation', 'device'], 'camera.tagFamily': ['tag36h11', 'tag25h9', 'tag16h5'], 'chat.provider': ['openai'] }[path] || [];
        for (const value of choices) { const option = el('option', '', value); option.value = value; input.append(option); }
      } else if (type !== 'textarea') input.type = type;
      else input.rows = 3;
      if (type === 'text' || type === 'textarea') input.maxLength = type === 'textarea' ? 4000 : 200;
      if (min !== null && min !== undefined) input.min = min;
      if (max !== null && max !== undefined) input.max = max;
      if (step !== null && step !== undefined) input.step = step;
      if (type === 'number') { input.required = true; input.inputMode = 'decimal'; }
      if (type === 'checkbox') label.append(input, document.createTextNode(labelText));
      else label.append(document.createTextNode(labelText), input);
      if (hint) {
        const help = el('span', 'field-help', hint);
        help.id = `${input.id}-help`;
        input.setAttribute('aria-describedby', help.id);
        if (type === 'checkbox') {
          const wrapper = el('div'); wrapper.append(label, help); grid.append(wrapper); continue;
        }
        label.append(help);
      }
      grid.append(label);
    }
    section.append(heading, grid);
    $(group.mount).append(section);
  }
  $$('[data-setting]').forEach(input => input.addEventListener('input', () => {
    if (snapshot?.state === 'RUNNING') perform('stop', ['编辑设置时停止，旧路径失效']);
    input.removeAttribute('aria-invalid'); markDirty();
    if (input.dataset.setting.startsWith('power.')) renderPower();
  }));
}
function populateForms() {
  $$('[data-setting]').forEach(input => {
    const value = getPath(draft, input.dataset.setting);
    if (input.type === 'checkbox') input.checked = Boolean(value);
    else input.value = value ?? '';
    input.removeAttribute('aria-invalid');
  });
  $('#budget-limit').value = draft.budget.limitCny;
  renderBudget(); renderTags(); populateMapFields(); renderPower(); updateSaveState();
}
function readNumber(input, label, errors) {
  const value = Number(input.value);
  const invalid = input.value.trim() === '' || !Number.isFinite(value) || !input.validity.valid;
  input.setAttribute('aria-invalid', String(invalid));
  if (invalid) {
    const range = input.min !== '' && input.max !== '' ? `（${input.min} 至 ${input.max}）` : input.min !== '' ? `（至少 ${input.min}）` : '';
    errors.push(`${label}：请填写有效数字${range}，并符合输入步长。`);
  }
  return value;
}
function collectConfig() {
  const config = clone(draft), errors = [];
  for (const group of groups) for (const [path, labelText, type] of group.fields) {
    const input = $(`[data-setting="${path}"]`);
    const value = type === 'checkbox' ? input.checked : type === 'number' ? readNumber(input, labelText, errors) : input.value.trim();
    setPath(config, path, value);
  }
  config.budget.limitCny = readNumber($('#budget-limit'), '预算上限', errors);
  config.budget.items = $$('#budget-items tr[data-id]').map(row => ({
    id: row.dataset.id,
    name: $('[data-item="name"]', row).value.trim(),
    quantity: readNumber($('[data-item="quantity"]', row), '物料数量', errors),
    unitPriceCny: readNumber($('[data-item="unitPriceCny"]', row), '物料单价', errors),
    owned: $('[data-item="owned"]', row).checked,
    verified: $('[data-item="verified"]', row).checked,
    url: $('[data-item="url"]', row).value.trim()
  }));
  config.map.tags = $$('#tag-items tr').map((row, index) => Object.fromEntries(
    [...row.querySelectorAll('[data-tag]')].map(input => [input.dataset.tag, readNumber(input, `标记${index + 1} ${input.dataset.tag}`, errors)])
  ));
  if (errors.length) throw new Error(errors.join('\n'));
  return config;
}
function tagRow(tag) {
  const row = el('tr');
  for (const key of ['id', 'sizeM', 'x', 'y', 'z', 'roll', 'pitch', 'yaw']) {
    const cell = el('td'), input = el('input');
    input.type = 'number'; input.dataset.tag = key; input.value = tag[key]; input.required = true;
    input.step = key === 'id' ? '1' : 'any';
    input.min = key === 'id' ? '0' : key === 'sizeM' ? '0.001' : ['roll','pitch','yaw'].includes(key) ? String(-Math.PI) : '-1000';
    input.max = key === 'id' ? '2147483647' : key === 'sizeM' ? '2' : ['roll','pitch','yaw'].includes(key) ? String(Math.PI) : '1000';
    input.setAttribute('aria-label', `标记 ${key}`);
    input.addEventListener('input', () => { pauseForEdit('修改标记前暂停'); markDirty(); });
    cell.append(input); row.append(cell);
  }
  const action = el('td'), remove = el('button', 'button', '删除');
  remove.type = 'button'; remove.addEventListener('click', () => { pauseForEdit('删除标记前暂停'); row.remove(); markDirty(); });
  action.append(remove); row.append(action); return row;
}
function renderTags() { $('#tag-items').replaceChildren(...draft.map.tags.map(tagRow)); }
function validate(config) {
  const result = core.validateConfig(config);
  if (!result.valid) throw new Error(`配置尚未应用，请修正以下内容：\n${result.errors.join('\n')}`);
}
function pauseForEdit(reason = '修改设置，仿真已暂停') {
  if (snapshot?.state === 'RUNNING') perform('pause', [], reason);
}
function applyConfig(config, reason) {
  validate(config);
  pauseForEdit();
  snapshot = sim.updateConfig(clone(config));
  draft = clone(config);
  markDirty(); renderSnapshot(true); renderObstacles(); populateMapFields();
  log('配置', reason);
}
async function saveAll() {
  if (!draft || saving) return;
  pauseForEdit('保存设置前暂停仿真');
  let candidate;
  try { candidate = collectConfig(); validate(candidate); }
  catch (error) { notify(error.message, 'error'); return; }
  saving = true; updateSaveState();
  const serial = editSerial;
  try {
    snapshot = sim.updateConfig(clone(candidate));
    draft = clone(candidate);
    renderSnapshot(true);
    const saved = await api.saveConfig(candidate);
    validate(saved);
    persisted = clone(saved); connected = true;
    if (editSerial === serial) { draft = clone(saved); dirty = false; populateForms(); }
    else { draft.revision = saved.revision; dirty = true; }
    setConnection(true);
    log('保存', `配置保存成功，修订号 ${saved.revision}；旧路径已清除。`);
    notify(dirty ? '提交时的设置已保存。保存期间的新输入仍保留为未保存草稿。' : '全部设置已保存。仿真保持停止，请重新选择目标并规划。');
  } catch (error) {
    dirty = true;
    notify(`保存失败，草稿仍保留。${error.message}\n若为版本冲突，请先导出草稿，再点击连接处“重试”重新载入。`, 'error');
    $('#retry-load').hidden = false;
  } finally { saving = false; updateSaveState(); renderSnapshot(); }
}
function setConnection(ok, message) {
  const container = $('.connection');
  container.classList.toggle('connected', ok); container.classList.toggle('failed', !ok);
  $('#connection-label').textContent = message || (ok ? '本地配置服务已连接' : '服务不可用，未持久化');
  $('#retry-load').hidden = ok;
}
async function loadInitial(retry = false) {
  if (loading || saving) return;
  if (retry && dirty && !await confirmAction('重新载入配置？', '这会放弃当前未保存的输入和地图。建议先导出草稿；取消可继续编辑。')) return;
  loading = true; updateSaveState();
  const loadSerial = editSerial;
  if (sim) perform('stop', ['重新载入配置'], '重新载入配置前锁停');
  try {
    const loaded = await api.loadConfig(); validate(loaded);
    if (draft && editSerial !== loadSerial) {
      persisted = clone(loaded); draft.revision = loaded.revision; connected = true; dirty = true;
      setConnection(true); notify('载入期间有新编辑，已保留草稿；未覆盖输入，请检查后保存。', 'warning');
      return;
    }
    draft = clone(loaded); persisted = clone(loaded); connected = true; dirty = false;
    sim = core.createSimulation(clone(draft)); snapshot = sim.snapshot(); restoreSimulationLatch();
    setConnection(true); $('#load-error').hidden = true;
    populateForms(); renderObstacles(); renderSnapshot(true);
    log('载入', `配置修订号 ${draft.revision} 已载入，保持仿真停止。`);
  } catch (error) {
    connected = false; setConnection(false);
    $('#load-error').textContent = `无法载入持久化配置：${error.message}\n${draft ? '保留当前输入，不替换为默认值。' : '当前仅使用默认参数进行临时仿真，不代表已保存。请启动项目服务后重试；也可导出备份。'}`;
    $('#load-error').hidden = false;
    if (!draft) {
      draft = core.defaultConfig(); validate(draft);
      sim = core.createSimulation(clone(draft)); snapshot = sim.snapshot(); restoreSimulationLatch();
      populateForms(); renderObstacles(); renderSnapshot(true);
    }
    log('错误', `载入失败：${error.message}`);
  } finally { loading = false; updateSaveState(); renderSnapshot(); }
}
function perform(method, args = [], message) {
  if (!sim) return;
  try {
    snapshot = sim[method](...args);
    if (message) log('操作', message);
    renderSnapshot(true);
    return snapshot;
  } catch (error) {
    snapshot = sim.stop('界面调用异常，保持锁停'); renderSnapshot(true); notify(error.message, 'error');
  }
}
function setTarget(point) {
  if (!sim || saving) return;
  try {
    pauseForEdit('更改目标前暂停');
    if (!point.every(Number.isFinite) || !planner.isPointFree(draft.map, point)) {
      perform('selectTarget', [point]);
      throw new Error('此目标位于场地外、障碍内或净空不足区域。旧路径已清除，请重新选择。');
    }
    perform('selectTarget', [point], `选择目标 (${number(point[0])}, ${number(point[1])}) m`);
    $('#target-x').value = number(point[0]); $('#target-y').value = number(point[1]);
    keyboardTarget = point; clearNotice();
  } catch (error) { notify(error.message, 'error'); }
}
function renderSnapshot(force = false) {
  if (!snapshot || !draft) return;
  persistSimulationLatch();
  const state = snapshot.state, pose = snapshot.pose;
  $('#state-badge').textContent = stateNames[state] || state;
  $('#state-badge').className = `state-badge ${state === 'RUNNING' ? 'running' : state === 'LOCKED' ? 'locked' : ''}`;
  $('#state-reason').textContent = snapshot.reason || '选择目标后规划，检查路径再启动。';
  $('#pose-value').textContent = `(${number(pose.x)}, ${number(pose.y)}) m`;
  $('#yaw-value').textContent = `${number(pose.yaw * 180 / Math.PI, 1)}°`;
  $('#speed-value').textContent = `${number(snapshot.linearMps, 3)} m/s`;
  $('#angular-value').textContent = `${number(snapshot.angularRadps, 3)} rad/s`;
  let length = 0;
  for (let i = 1; i < snapshot.path.length; i++) length += Math.hypot(snapshot.path[i][0] - snapshot.path[i - 1][0], snapshot.path[i][1] - snapshot.path[i - 1][1]);
  $('#path-value').textContent = snapshot.path.length ? `${number(length)} m · ${snapshot.path.length} 点` : '尚未规划';
  $('#elapsed-value').textContent = `${number(snapshot.elapsedS, 1)} s`;
  $('#target-summary').textContent = snapshot.target ? `当前目标 (${number(snapshot.target[0])}, ${number(snapshot.target[1])}) m` : '尚未选择目标';
  $('#localization-state').textContent = snapshot.localizationValid ? '模拟定位有效' : '模拟定位失效';
  $('#global-stop').disabled = false;
  $('#target-fieldset').disabled = saving || loading;
  $('#plan-route').disabled = !snapshot.target || state === 'RUNNING' || state === 'LOCKED' || saving || loading;
  $('#start-run').disabled = latchStorageFailed || !['READY', 'PAUSED'].includes(state) || !snapshot.path.length || saving || loading;
  $('#pause-run').disabled = state !== 'RUNNING';
  $('#clear-lock').disabled = state !== 'LOCKED' || saving || loading;
  const faults = snapshot.faults || [];
  $$('.fault-row').forEach(row => {
    const active = faults.includes(row.dataset.fault);
    row.classList.toggle('active', active);
    $('span', row).textContent = `${faultNames[row.dataset.fault]}${active ? ' · 未解除' : ''}`;
    $('[data-inject]', row).disabled = active || saving || loading;
    $('[data-resolve]', row).disabled = !active || saving || loading;
  });
  $('#fault-status').textContent = faults.length ? `未解除原因：${faults.map(f => faultNames[f] || f).join('、')}。解除原因不会自动清锁。` : state === 'LOCKED' ? '当前无活动故障输入；仍需人工清锁、重新规划并启动。' : '没有活动故障。可注入一项，检查是否锁停。';
  $('#fault-status').classList.toggle('danger', state === 'LOCKED');
  renderSensors();
  renderMap($('#navigation-map'), false);
  if (currentPage === 'map' || force) renderMap($('#editor-map'), true);
  if (force) renderMapText();
  if (state !== previousState) {
    log(state === 'LOCKED' ? '锁停' : '状态', `${stateNames[state] || state}：${snapshot.reason || ''}`);
    previousState = state;
  }
}
function renderSensors() {
  $('#sensor-list').replaceChildren(...(snapshot.sensors || []).map(sensor => {
    const row = el('div', `sensor-row ${sensor.valid ? '' : 'invalid'}`);
    row.append(el('span', '', String(sensor.id)), el('strong', '', sensor.valid ? `${number(sensor.distanceM)} m` : '无效'), el('span', 'sensor-meta', `${number(sensor.ageMs, 0)} ms`));
    return row;
  }));
}
function buildFaults() {
  for (const [type, label] of Object.entries(faultNames)) {
    const row = el('div', 'fault-row'); row.dataset.fault = type;
    const inject = el('button', 'button', '注入故障'); inject.dataset.inject = type;
    inject.setAttribute('aria-label', `注入${label}`);
    const resolve = el('button', 'button', '解除原因'); resolve.dataset.resolve = type;
    resolve.setAttribute('aria-label', `解除${label}原因`); resolve.disabled = true;
    inject.addEventListener('click', () => perform('injectFault', [type], `注入${label}`));
    resolve.addEventListener('click', () => perform('resolveFault', [type], `解除${label}原因；未自动清锁`));
    row.append(el('span', '', label), inject, resolve); $('#fault-controls').append(row);
  }
}
function bounds(map = draft.map) {
  const xs = map.boundary.map(point => point[0]), ys = map.boundary.map(point => point[1]);
  return { minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys) };
}
function transform() {
  const b = bounds(), scale = Math.min(650 / (b.maxX - b.minX), 490 / (b.maxY - b.minY));
  const left = (760 - (b.maxX - b.minX) * scale) / 2;
  const bottom = 550 - (490 - (b.maxY - b.minY) * scale) / 2;
  return { ...b, scale, left, bottom, x: x => left + (x - b.minX) * scale, y: y => bottom - (y - b.minY) * scale };
}
function renderMap(root, editing) {
  if (!draft || !snapshot) return;
  const t = transform(), map = draft.map, content = [];
  const defs = svg('defs');
  const pattern = svg('pattern', { id: editing ? 'hatch-editor' : 'hatch-nav', width: 8, height: 8, patternUnits: 'userSpaceOnUse', patternTransform: 'rotate(45)' });
  pattern.append(svg('rect', { width: 8, height: 8, fill: '#b8c8d7' }), svg('line', { x1: 0, y1: 0, x2: 0, y2: 8, stroke: '#637e98', 'stroke-width': 2 }));
  defs.append(pattern); content.push(defs);
  const points = polygon => polygon.map(([x, y]) => `${t.x(x)},${t.y(y)}`).join(' ');
  content.push(svg('polygon', { points: points(map.boundary), class: 'map-boundary' }));
  const step = Math.max(.5, 10 ** Math.floor(Math.log10(Math.max(t.maxX - t.minX, t.maxY - t.minY) / 8)));
  for (let x = Math.ceil(t.minX / step) * step; x <= t.maxX + 1e-8; x += step) {
    content.push(svg('line', { x1: t.x(x), y1: t.y(t.minY), x2: t.x(x), y2: t.y(t.maxY), class: 'gridline' }));
    content.push(svg('text', { x: t.x(x), y: t.y(t.minY) + 21, 'text-anchor': 'middle', class: 'axis-label' }, number(x, x % 1 ? 1 : 0)));
  }
  for (let y = Math.ceil(t.minY / step) * step; y <= t.maxY + 1e-8; y += step) {
    content.push(svg('line', { x1: t.x(t.minX), y1: t.y(y), x2: t.x(t.maxX), y2: t.y(y), class: 'gridline' }));
    content.push(svg('text', { x: t.x(t.minX) - 13, y: t.y(y) + 4, 'text-anchor': 'end', class: 'axis-label' }, number(y, y % 1 ? 1 : 0)));
  }
  content.push(svg('text', { x: t.x(t.maxX), y: t.y(t.minY) + 42, 'text-anchor': 'end', class: 'axis-label' }, 'X / m'));
  content.push(svg('text', { x: t.x(t.minX) - 12, y: t.y(t.maxY) - 17, class: 'axis-label' }, 'Y / m'));
  const clearance = map.vehicle.radiusM + map.vehicle.safetyMarginM;
  map.obstacles.forEach((obstacle, index) => {
    if ($('#show-clearance').checked) content.push(svg('polygon', { points: points(obstacle), fill: '#e4edf5', stroke: '#e4edf5', 'stroke-width': 2 * clearance * t.scale, 'stroke-linejoin': 'round' }));
    const shape = svg('polygon', { points: points(obstacle), class: `obstacle ${editing && selectedObstacle === index ? 'selected' : ''}`, 'data-obstacle': index });
    if ($('#map-texture').checked) shape.classList.add(editing ? 'texture-editor' : 'texture-nav');
    shape.append(svg('title', {}, `障碍 ${index + 1}：${obstacle.map(point => point.map(v => number(v)).join(', ')).join(' / ')}`));
    content.push(shape);
    const center = obstacle.reduce((acc, point) => [acc[0] + point[0] / obstacle.length, acc[1] + point[1] / obstacle.length], [0, 0]);
    content.push(svg('text', { x: t.x(center[0]), y: t.y(center[1]) + 4, 'text-anchor': 'middle', class: 'map-label', 'pointer-events': 'none' }, `${index + 1}`));
  });
  if (snapshot.path.length > 1) content.push(svg('polyline', { points: points(snapshot.path), class: 'route' }));
  if (snapshot.target) {
    const [x, y] = snapshot.target;
    content.push(svg('circle', { cx: t.x(x), cy: t.y(y), r: 8, class: 'target-mark' }));
    content.push(svg('circle', { cx: t.x(x), cy: t.y(y), r: 2.5, fill: '#203449' }));
    content.push(svg('text', { x: t.x(x) + 14, y: t.y(y) - 11, class: 'map-label' }, '目标'));
  }
  const { x, y, yaw } = snapshot.pose;
  if ($('#show-clearance').checked) content.push(svg('circle', { cx: t.x(x), cy: t.y(y), r: clearance * t.scale, class: 'clearance' }));
  const radius = Math.max(10, map.vehicle.radiusM * t.scale);
  const vehicle = svg('g', { transform: `translate(${t.x(x)} ${t.y(y)}) rotate(${-yaw * 180 / Math.PI})` });
  vehicle.append(svg('circle', { r: radius, class: 'vehicle' }), svg('path', { d: `M ${-radius * .28} ${-radius * .35} L ${radius * .4} 0 L ${-radius * .28} ${radius * .35}`, class: 'vehicle-direction' }));
  content.push(vehicle);
  content.push(svg('text', { x: t.x(x), y: t.y(y) + radius + 19, 'text-anchor': 'middle', class: 'map-label' }, '模拟车辆'));
  if (!editing && keyboardTarget && document.activeElement === root) {
    const [kx, ky] = keyboardTarget;
    content.push(svg('path', { d: `M ${t.x(kx) - 12} ${t.y(ky)} h24 M ${t.x(kx)} ${t.y(ky) - 12} v24`, class: 'cursor-mark' }));
  }
  if (editing && drag) {
    const [a, b] = [drag.start, drag.end];
    content.push(svg('rect', { x: t.x(Math.min(a[0], b[0])), y: t.y(Math.max(a[1], b[1])), width: Math.abs(a[0] - b[0]) * t.scale, height: Math.abs(a[1] - b[1]) * t.scale, class: 'draw-preview' }));
  }
  root.replaceChildren(...content);
  if (!editing) {
    $('#map-name').textContent = map.mapId;
    $('#map-scale').textContent = `${number(t.maxX - t.minX, 1)} × ${number(t.maxY - t.minY, 1)} m 场地 · ${number(map.resolutionM)} m 栅格`;
  }
}
function eventPoint(event, root) {
  const matrix = root.getScreenCTM();
  if (!matrix) return null;
  const point = root.createSVGPoint(); point.x = event.clientX; point.y = event.clientY;
  const local = point.matrixTransform(matrix.inverse()), t = transform();
  return [Math.round(((local.x - t.left) / t.scale + t.minX) * 100) / 100, Math.round(((t.bottom - local.y) / t.scale + t.minY) * 100) / 100];
}
function setupMaps() {
  const nav = $('#navigation-map'), editor = $('#editor-map');
  nav.addEventListener('click', event => { if (draft) setTarget(eventPoint(event, nav)); });
  nav.addEventListener('pointermove', event => {
    if (!draft) return;
    const point = eventPoint(event, nav);
    if (point) $('#map-cursor').textContent = `X ${number(point[0])} / Y ${number(point[1])} m`;
  });
  nav.addEventListener('pointerleave', () => { $('#map-cursor').textContent = '鼠标点选或输入坐标'; });
  nav.addEventListener('keydown', event => {
    if (!draft || !['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Enter'].includes(event.key)) return;
    event.preventDefault(); keyboardTarget ||= snapshot.target ? [...snapshot.target] : [snapshot.pose.x, snapshot.pose.y];
    if (event.key === 'Enter') { setTarget(keyboardTarget); return; }
    const step = event.shiftKey ? .5 : draft.map.resolutionM;
    if (event.key === 'ArrowUp') keyboardTarget[1] += step;
    if (event.key === 'ArrowDown') keyboardTarget[1] -= step;
    if (event.key === 'ArrowRight') keyboardTarget[0] += step;
    if (event.key === 'ArrowLeft') keyboardTarget[0] -= step;
    const b = bounds(); keyboardTarget = [Math.min(b.maxX, Math.max(b.minX, keyboardTarget[0])), Math.min(b.maxY, Math.max(b.minY, keyboardTarget[1]))];
    $('#map-cursor').textContent = `键盘光标 (${number(keyboardTarget[0])}, ${number(keyboardTarget[1])}) m · 回车确认`;
    renderMap(nav, false);
  });
  editor.addEventListener('pointerdown', event => {
    if (!draft || saving || event.button !== 0) return;
    if (editorTool === 'select') {
      const obstacle = event.target.closest('[data-obstacle]');
      if (obstacle) selectObstacle(Number(obstacle.dataset.obstacle));
      return;
    }
    pauseForEdit('编辑地图前暂停仿真');
    drag = { start: eventPoint(event, editor), end: eventPoint(event, editor), pointerId: event.pointerId };
    editor.setPointerCapture(event.pointerId); renderMap(editor, true);
  });
  editor.addEventListener('pointermove', event => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    drag.end = eventPoint(event, editor); renderMap(editor, true);
  });
  editor.addEventListener('pointerup', event => {
    if (!drag || event.pointerId !== drag.pointerId) return;
    drag.end = eventPoint(event, editor);
    const [a, b] = [drag.start, drag.end]; drag = null;
    selectedObstacle = -1;
    $('#obstacle-x').value = number(Math.min(a[0], b[0])); $('#obstacle-y').value = number(Math.min(a[1], b[1]));
    $('#obstacle-width').value = number(Math.abs(a[0] - b[0])); $('#obstacle-height').value = number(Math.abs(a[1] - b[1]));
    $('#obstacle-heading').textContent = '添加矩形障碍'; $('#obstacle-apply').textContent = '添加障碍'; $('#obstacle-cancel').hidden = true;
    renderMap(editor, true); notify('矩形已填入右侧草稿。检查坐标与尺寸后点击“添加障碍”，尚未改动地图。');
  });
  editor.addEventListener('pointercancel', () => { drag = null; renderMap(editor, true); });
  $('#show-clearance').addEventListener('change', () => renderSnapshot(true));
  $('#map-texture').addEventListener('change', () => { document.body.classList.toggle('texture', $('#map-texture').checked); renderSnapshot(true); });
  for (const tool of ['select', 'draw']) $(`#tool-${tool}`).addEventListener('click', () => {
    editorTool = tool; drag = null;
    for (const name of ['select', 'draw']) { $(`#tool-${name}`).classList.toggle('selected', tool === name); $(`#tool-${name}`).setAttribute('aria-pressed', String(tool === name)); }
    $('#editor-hint').textContent = tool === 'draw' ? '在地图上拖拽矩形，然后检查右侧坐标并点击“添加障碍”。支持鼠标或触屏，键盘用户可使用坐标输入。' : '点击障碍查看坐标；矩形可修改，任意多边形可删除或通过 JSON 导入。';
  });
}
function populateMapFields() {
  const b = bounds();
  $('#map-width').value = number(b.maxX - b.minX); $('#map-height').value = number(b.maxY - b.minY);
  $('#map-resolution').value = draft.map.resolutionM; $('#map-id').value = draft.map.mapId;
}
function rectangle(polygon) {
  const xs = [...new Set(polygon.map(p => p[0]))], ys = [...new Set(polygon.map(p => p[1]))];
  return polygon.length === 4 && xs.length === 2 && ys.length === 2;
}
function selectObstacle(index) {
  const obstacle = draft.map.obstacles[index];
  if (!rectangle(obstacle)) { notify('此障碍是非矩形多边形，不能用矩形表单替换。可以删除它，或通过 JSON 修改后导入。', 'warning'); return; }
  selectedObstacle = index;
  const xs = obstacle.map(p => p[0]), ys = obstacle.map(p => p[1]);
  $('#obstacle-x').value = number(Math.min(...xs)); $('#obstacle-y').value = number(Math.min(...ys));
  $('#obstacle-width').value = number(Math.max(...xs) - Math.min(...xs)); $('#obstacle-height').value = number(Math.max(...ys) - Math.min(...ys));
  $('#obstacle-heading').textContent = `编辑障碍 ${index + 1}`; $('#obstacle-apply').textContent = '应用障碍修改'; $('#obstacle-cancel').hidden = false;
  renderMap($('#editor-map'), true);
}
function cancelObstacle() {
  selectedObstacle = -1; $('#obstacle-heading').textContent = '添加矩形障碍'; $('#obstacle-apply').textContent = '添加障碍'; $('#obstacle-cancel').hidden = true;
  renderMap($('#editor-map'), true);
}
function renderObstacles() {
  if (!draft) return;
  $('#obstacle-count').textContent = String(draft.map.obstacles.length);
  const list = $('#obstacle-list'); list.replaceChildren();
  draft.map.obstacles.forEach((polygon, index) => {
    const li = el('li'), row = el('div', 'obstacle-row'), label = el('div');
    label.append(el('span', '', `${rectangle(polygon) ? '矩形' : '多边形'}障碍`), el('small', '', `${polygon.length} 个顶点`));
    const actions = el('div');
    const edit = el('button', 'text-button', '编辑'); edit.disabled = !rectangle(polygon);
    edit.addEventListener('click', () => selectObstacle(index));
    const remove = el('button', 'text-button delete-obstacle', '删除'); remove.setAttribute('aria-label', `删除障碍 ${index + 1}`);
    remove.addEventListener('click', async () => {
      if (saving || !await confirmAction('删除地图障碍？', `将移除障碍 ${index + 1}。仅当场地确认不存在此障碍时才应删除；操作会停止仿真并清除路径。`)) return;
      try { const candidate = collectConfig(); candidate.map.obstacles.splice(index, 1); applyConfig(candidate, `删除障碍 ${index + 1}`); cancelObstacle(); notify('障碍已删除，尚未保存。'); }
      catch (error) { notify(error.message, 'error'); }
    });
    actions.append(edit, remove); row.append(label, actions); li.append(row); list.append(li);
  });
  if (!draft.map.obstacles.length) list.append(el('li', 'muted', '暂无固定障碍。场地仍需要人工核实。'));
}
function renderMapText() {
  if (!draft) return;
  $('#map-data-text').textContent = JSON.stringify({ boundary: draft.map.boundary, obstacles: draft.map.obstacles, vehicle: snapshot.pose, target: snapshot.target, path: snapshot.path }, null, 2);
}
function setupMapForms() {
  $('#obstacle-cancel').addEventListener('click', cancelObstacle);
  $('#obstacle-form').addEventListener('submit', event => {
    event.preventDefault(); if (!draft || saving) return;
    try {
      const errors = [], x = readNumber($('#obstacle-x'), '障碍 X', errors), y = readNumber($('#obstacle-y'), '障碍 Y', errors), w = readNumber($('#obstacle-width'), '宽度', errors), h = readNumber($('#obstacle-height'), '高度', errors);
      if (errors.length) throw new Error(errors.join('\n'));
      const candidate = collectConfig(), polygon = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]].map(p => p.map(v => Math.round(v * 1000000) / 1000000));
      if (selectedObstacle < 0) candidate.map.obstacles.push(polygon); else candidate.map.obstacles[selectedObstacle] = polygon;
      validate(candidate);
      if (!planner.isPointFree(candidate.map, [snapshot.pose.x, snapshot.pose.y])) throw new Error('此障碍覆盖当前车辆或其安全净空。请修改矩形范围，当前输入已保留。');
      applyConfig(candidate, selectedObstacle < 0 ? '添加矩形障碍' : `修改障碍 ${selectedObstacle + 1}`);
      cancelObstacle(); notify('地图障碍已应用，尚未保存；旧路径已清除。');
    } catch (error) { notify(error.message, 'error'); }
  });
  $('#map-size-form').addEventListener('input', () => { pauseForEdit('编辑地图参数前暂停'); markDirty(); });
  $('#map-size-form').addEventListener('submit', event => {
    event.preventDefault(); if (!draft || saving) return;
    try {
      const errors = [], width = readNumber($('#map-width'), '场地宽度', errors), height = readNumber($('#map-height'), '场地高度', errors), resolution = readNumber($('#map-resolution'), '栅格分辨率', errors);
      if (errors.length) throw new Error(errors.join('\n'));
      const candidate = collectConfig();
      if (!rectangle(candidate.map.boundary) || bounds().minX !== 0 || bounds().minY !== 0) throw new Error('现有地图不是原点为 (0, 0) 的矩形，不能用尺寸表单覆盖。请使用 JSON 导入以保留边界形状。');
      candidate.map.boundary = [[0, 0], [width, 0], [width, height], [0, height]];
      candidate.map.resolutionM = resolution; candidate.map.mapId = $('#map-id').value.trim();
      validate(candidate);
      if (!planner.isPointFree(candidate.map, [snapshot.pose.x, snapshot.pose.y])) throw new Error('新边界会使当前车辆净空不足，请扩大场地尺寸。');
      applyConfig(candidate, '修改场地边界与栅格参数'); notify('地图参数已应用，尚未保存。');
    } catch (error) { notify(error.message, 'error'); }
  });
}
function renderPower() {
  if (!draft) return;
  const values = {};
  let valid = true;
  for (const [path] of groups.find(group => group.id === 'power').fields) {
    const input = $(`[data-setting="${path}"]`);
    values[path.split('.')[1]] = Number(input.value);
    if (input.value.trim() === '' || !input.validity.valid || !Number.isFinite(Number(input.value))) valid = false;
  }
  const p = values, total = p.displayW + p.computerW + p.motorW + p.otherW;
  if (!valid || total <= 0) {
    $('#required-wh').textContent = '—'; $('#total-watts').textContent = '—'; $('#estimated-hours').textContent = '参数待修正';
    $('#power-verdict').textContent = '请填写合法参数，总负载必须大于 0；当前输入仍保留。'; $('#power-verdict').className = 'inline-note warning'; $('#power-bars').replaceChildren(); return;
  }
  const required = total * p.targetHours / p.efficiency / p.usableFraction;
  const hours = p.batteryWh * p.efficiency * p.usableFraction / total;
  $('#required-wh').textContent = number(required, 1); $('#total-watts').textContent = `${number(total, 1)} W`;
  $('#estimated-hours').textContent = p.batteryWh > 0 ? `${number(hours)} h` : '尚未填写电池';
  $('#power-verdict').textContent = p.batteryWh <= 0 ? '尚未选择电池，不能确认续航达标。' : hours < p.targetHours ? `估算不足 ${number(p.targetHours, 1)} 小时，还需约 ${number(required - p.batteryWh, 1)} Wh 标称电量。` : '算例能量达到目标，仍需满载、屏幕常亮的连续实测验收。';
  $('#power-verdict').className = `inline-note ${p.batteryWh > 0 && hours < p.targetHours ? 'danger' : 'warning'}`;
  const entries = [['显示器', p.displayW], ['主控', p.computerW], ['电机', p.motorW], ['其他', p.otherW]], max = Math.max(...entries.map(entry => entry[1]), 1);
  $('#power-bars').replaceChildren(...entries.map(([label, value]) => {
    const row = el('div', 'power-bar-row'); row.tabIndex = 0; row.setAttribute('aria-label', `${label}，${number(value, 1)} 瓦，占总负载 ${number(value / total * 100, 1)}%`);
    const track = el('div', 'power-bar-track'), fill = el('div', 'power-bar-fill'); fill.style.width = `${value / max * 100}%`; track.append(fill);
    row.append(el('span', '', label), track, el('span', 'power-bar-value', `${number(value, 1)} W`), el('span', 'bar-tooltip', `${label} ${number(value, 1)} W · 占比 ${number(value / total * 100, 1)}%`));
    return row;
  }));
}
function budgetRow(item) {
  const tr = el('tr'); tr.dataset.id = String(item.id);
  for (const key of ['name', 'quantity', 'unitPriceCny', 'owned', 'verified', 'url']) {
    const td = el('td'), input = el('input'); input.dataset.item = key;
    input.type = ['owned', 'verified'].includes(key) ? 'checkbox' : ['quantity', 'unitPriceCny'].includes(key) ? 'number' : 'text';
    input.setAttribute('aria-label', { name: '物料名称', quantity: '物料数量', unitPriceCny: '单价（元）', owned: '已有物料', verified: '已核实价格', url: '报价链接' }[key]);
    if (input.type === 'checkbox') input.checked = Boolean(item[key]);
    else input.value = item[key] ?? '';
    if (input.type === 'number') { input.min = key === 'quantity' ? '1' : '0'; input.max = key === 'quantity' ? '10000' : '1000000'; input.step = key === 'quantity' ? '1' : '.01'; input.required = true; }
    if (input.type === 'text') input.maxLength = key === 'url' ? 2000 : 200;
    input.addEventListener('input', () => { markDirty(); updateBudgetSummary(); }); td.append(input); tr.append(td);
  }
  tr.append(el('td', 'item-subtotal'));
  const td = el('td'), remove = el('button', 'button', '移除');
  remove.addEventListener('click', async () => {
    if (saving || !await confirmAction('移除物料？', `将从清单移除“${$('[data-item="name"]', tr).value || '未命名物料'}”，预算估算会随之改变。`)) return;
    tr.remove(); markDirty(); updateBudgetSummary();
  });
  td.append(remove); tr.append(td); return tr;
}
function renderBudget() { $('#budget-items').replaceChildren(...draft.budget.items.map(budgetRow)); updateBudgetSummary(); }
function updateBudgetSummary() {
  let total = 0, unverified = 0, invalid = false;
  const rows = $$('#budget-items tr[data-id]');
  for (const row of rows) {
    const quantity = $('[data-item="quantity"]', row), price = $('[data-item="unitPriceCny"]', row);
    const valid = quantity.value !== '' && price.value !== '' && quantity.validity.valid && price.validity.valid;
    const cost = Number(quantity.value) * Number(price.value);
    $('.item-subtotal', row).textContent = valid ? `¥${number(cost)}` : '待修正';
    if (!valid) invalid = true;
    if (!$('[data-item="owned"]', row).checked) { if (valid) total += cost; if (!$('[data-item="verified"]', row).checked) unverified += 1; }
  }
  const limit = Number($('#budget-limit').value);
  invalid ||= $('#budget-limit').value === '' || !$('#budget-limit').validity.valid;
  $('#budget-total').textContent = invalid ? '待修正' : `¥${number(total)}`;
  $('#budget-remaining').textContent = invalid ? '待修正' : `¥${number(limit - total)}`;
  $('#budget-verdict').textContent = invalid ? '数量、价格或预算上限无效，请修正后核算；不会忽略错误行。' : !rows.length ? '尚无物料，不能据此确认预算达标。' : total > limit ? `预算超出 ¥${number(total - limit)}。停止采购评估，不删减急停或电池安全要求。` : `当前估算未超限；${unverified} 项新增物料未核价。仍需核实清单完整性、运费和安全物料后才能决定采购。`;
  $('#budget-verdict').className = `inline-note ${!invalid && total > limit ? 'danger' : 'warning'}`;
}
async function confirmAction(title, message) {
  const dialog = $('#confirm-dialog');
  if (dialog.open) return false;
  $('#confirm-title').textContent = title; $('#confirm-message').textContent = message;
  dialog.returnValue = 'cancel'; dialog.showModal();
  return new Promise(resolve => dialog.addEventListener('close', () => resolve(dialog.returnValue === 'confirm'), { once: true }));
}
function download(filename, content, type = 'application/json') {
  const url = URL.createObjectURL(new Blob([content], { type }));
  const a = el('a'); a.href = url; a.download = filename; document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function exportDraft(mapOnly = false) {
  if (!draft) return;
  try {
    const config = collectConfig();
    const content = mapOnly ? JSON.stringify(config.map, null, 2) : api.exportConfig(config);
    download(mapOnly ? 'robot-map.json' : 'robot-config.json', content);
    log('导出', mapOnly ? '导出当前地图' : '导出当前配置草稿（不含密钥）');
    notify('已请求下载 JSON 备份；导出不等于持久化保存。');
  } catch (error) { notify(`暂不能导出有效配置，请先修正数字输入。${error.message}`, 'error'); }
}
async function importFile(file) {
  if (!file || saving) return;
  pauseForEdit('导入前暂停仿真');
  try {
    if (file.size > 256 * 1024) throw new Error('文件超过 256 KiB，请缩小地图或配置文件。');
    let value;
    try { value = JSON.parse(await file.text()); } catch { throw new Error('无法解析 JSON。请检查文件格式，当前草稿没有改变。'); }
    if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('文件应为配置对象或地图对象。');
    let candidate;
    if (Object.hasOwn(value, 'schemaVersion')) { candidate = value; candidate.revision = draft.revision; }
    else { candidate = collectConfig(); candidate.map = value; }
    validate(candidate);
    if (!await confirmAction('应用导入内容？', `将应用“${file.name}”并替换对应草稿，停止仿真并清除旧路径。不会自动保存，取消则保持原有编辑。`)) return;
    applyConfig(candidate, `导入文件 ${file.name}`); populateForms(); cancelObstacle(); notify('导入成功，尚未保存。请检查地图、车体外廓与安全参数。');
  } catch (error) { notify(`导入未应用：${error.message}`, 'error'); }
}
function appendMessage(role, text) {
  const message = el('div', `chat-message ${role}`);
  message.append(el('strong', '', role === 'user' ? '你' : '导航教学助手'), el('p', '', text));
  if (role === 'assistant') {
    const button = el('button', 'text-button', '朗读这条回复');
    button.addEventListener('click', () => speakText(text)); message.append(button);
  }
  $('#chat-messages').append(message); $('#chat-messages').scrollTop = $('#chat-messages').scrollHeight;
}
async function sendQuestion(event) {
  event.preventDefault();
  const input = $('#chat-input'), message = input.value.trim();
  if (!message || chatBusy || !api) return;
  chatBusy = true; $('#chat-send').disabled = true; $('#chat-send').textContent = '正在回答…';
  try {
    const response = await api.sendChat(message, chatHistory.slice(-12));
    if (typeof response?.reply !== 'string') throw new Error('对话服务返回了无法识别的内容。');
    appendMessage('user', message); appendMessage('assistant', response.reply);
    chatHistory.push({ role: 'user', content: message }, { role: 'assistant', content: response.reply });
    if (chatHistory.length > 40) chatHistory.splice(0, chatHistory.length - 40);
    if (input.value.trim() === message) input.value = '';
    $('#chat-mode').textContent = response.mode === 'local' ? '本地教学回复' : `服务模式：${response.mode || '未说明'}`;
    log('对话', '教学问题已得到回复；未调用车辆控制。');
  } catch (error) { notify(`对话发送失败，问题仍保留：${error.message}`, 'error'); }
  finally { chatBusy = false; $('#chat-send').disabled = false; $('#chat-send').textContent = '发送问题'; }
}
async function speakText(text) {
  try {
    const voice = clone(draft.voice);
    voice.enabled = $('[data-setting="voice.enabled"]').checked;
    voice.language = $('[data-setting="voice.language"]').value.trim();
    voice.rate = Number($('[data-setting="voice.rate"]').value);
    voice.localOnly = $('[data-setting="voice.localOnly"]').checked;
    if (!voice.enabled) throw new Error('请先在语音设置中勾选“启用语音朗读”。');
    if (!text.trim()) throw new Error('请先填写要朗读的文字。');
    if (!Number.isFinite(voice.rate) || voice.rate < .5 || voice.rate > 2) throw new Error('朗读语速应在 0.5 至 2 之间。');
    await api.speak(text, voice); log('语音', '已请求本地语音朗读。');
  } catch (error) { notify(`无法朗读：${error.message}`, 'error'); }
}
function goPage(page) {
  if (!(page in pageNames)) page = 'overview';
  if (page !== currentPage && snapshot?.state === 'RUNNING') perform('pause', [], '切换功能页，仿真已暂停；返回不会自动继续。');
  currentPage = page;
  $$('.page').forEach(section => { const active = section.id === `page-${page}`; section.hidden = !active; section.classList.toggle('active', active); });
  $$('.nav-item').forEach(button => { const active = button.dataset.page === page; button.classList.toggle('active', active); if (active) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current'); });
  $('#page-title').textContent = pageNames[page]; $('#breadcrumb-page').textContent = pageNames[page];
  history.replaceState(null, '', `#${page}`);
  if (draft) { renderSnapshot(true); if (page === 'power') { renderPower(); updateBudgetSummary(); } }
}
function stopForBackground() {
  if (!sim) return;
  perform('stop', ['页面离开前台，需人工清锁和重新规划'], '离开前台，仿真已锁停');
  lastFrame = null;
  try { api.stopSpeech(); } catch { /* 运动停止不依赖语音服务。 */ }
}
function animationFrame(now) {
  if (sim && snapshot?.state === 'RUNNING' && lastFrame !== null && !document.hidden) {
    try { snapshot = sim.tick((now - lastFrame) / 1000); }
    catch (error) { snapshot = sim.stop('仿真更新异常'); notify(error.message, 'error'); }
  }
  lastFrame = now;
  if (snapshot && now - lastPaint >= 100) { renderSnapshot(); lastPaint = now; }
  requestAnimationFrame(animationFrame);
}
function bindEvents() {
  $$('.nav-item').forEach(button => button.addEventListener('click', () => goPage(button.dataset.page)));
  $('.brand').addEventListener('click', event => { event.preventDefault(); goPage('overview'); });
  window.addEventListener('hashchange', () => goPage(location.hash.slice(1)));
  $('#save-config').addEventListener('click', saveAll);
  $('#retry-load').addEventListener('click', () => loadInitial(true));
  $('#global-stop').addEventListener('click', () => { perform('stop', ['操作者软件锁停'], '操作者点击软件锁停；不是实体急停'); notify('仿真已软件锁停。真实设备必须使用独立硬件急停。'); });
  $('#target-form').addEventListener('submit', event => {
    event.preventDefault(); const errors = [], x = readNumber($('#target-x'), '目标 X', errors), y = readNumber($('#target-y'), '目标 Y', errors);
    if (errors.length) { perform('stop', ['目标坐标无效，旧路径已撤销']); notify(errors.join('\n'), 'error'); } else setTarget([x, y]);
  });
  $('#plan-route').addEventListener('click', () => { clearNotice(); perform('plan', [], '请求 A* 规划'); });
  $('#start-run').addEventListener('click', () => { lastFrame = performance.now(); perform('start', [], '人工启动仿真'); });
  $('#pause-run').addEventListener('click', () => perform('pause', [], '人工暂停仿真'));
  $('#clear-lock').addEventListener('click', clearSimulationLatch);
  $('#export-config').addEventListener('click', () => exportDraft());
  $('#export-map').addEventListener('click', () => exportDraft(true));
  ['#import-open', '#settings-import'].forEach(selector => $(selector).addEventListener('click', () => { if (draft && !saving) $('#import-file').click(); }));
  $('#import-file').addEventListener('change', event => { importFile(event.target.files[0]); event.target.value = ''; });
  $('#discard-changes').addEventListener('click', async () => {
    if (!draft || saving || !await confirmAction('放弃全部未保存修改？', '包括表单输入、预算清单和地图草稿。仿真会停止，旧路径会清除。')) return;
    const restore = persisted ? clone(persisted) : core.defaultConfig();
    applyConfig(restore, '放弃未保存修改'); dirty = false; populateForms(); cancelObstacle(); notify(persisted ? '已恢复最后确认保存的配置，仿真保持停止。' : '已恢复默认临时配置，仍未持久化。');
  });
  $('#add-budget-item').addEventListener('click', () => {
    if (!draft || saving) return;
    const id = `item-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    $('#budget-items').append(budgetRow({ id, name: '', quantity: 1, unitPriceCny: 0, owned: false, verified: false, url: '' }));
    markDirty(); updateBudgetSummary(); $('#budget-items tr:last-child input').focus();
  });
  $('#add-tag').addEventListener('click', () => {
    if (!draft || saving) return;
    if ($('#tag-items').children.length >= 128) { notify('标记最多128个。', 'error'); return; }
    pauseForEdit('添加标记前暂停');
    const ids = new Set($$('#tag-items [data-tag=id]').map(input => Number(input.value)));
    let id = 0; while (ids.has(id)) id++;
    $('#tag-items').append(tagRow({ id, sizeM: 0.16, x: 0, y: 0, z: 1, roll: 0, pitch: 0, yaw: 0 }));
    markDirty();
  });
  $('#budget-limit').addEventListener('input', () => { markDirty(); updateBudgetSummary(); });
  $('#chat-form').addEventListener('submit', sendQuestion);
  for (const [id, clear] of [['set-credential', false], ['clear-credential', true]]) {
    document.getElementById(id).addEventListener('click', async () => {
      const input = $('#chat-credential');
      const value = clear ? '' : input.value;
      if (!clear && !value.trim()) { notify('请输入本次服务使用的密钥。', 'error'); return; }
      try {
        const result = await api.setChatCredential(value);
        input.value = '';
        $('#credential-status').textContent = result.configured ? '凭据已设置，仅本次进程有效；尚未验证联网。' : '凭据已清除。';
        notify(result.configured ? '已设置凭据，未调用云端。启用对话并保存设置后，发送问题才会产生请求。' : '已清除凭据。');
      } catch (error) { input.value = ''; notify(error.message, 'error'); }
    });
  }
  $$('[data-question]').forEach(button => button.addEventListener('click', () => { $('#chat-input').value = button.dataset.question; $('#chat-input').focus(); }));
  $('#speak-test').addEventListener('click', () => speakText($('#speech-text').value));
  $('#speech-stop').addEventListener('click', async () => { try { await api.stopSpeech(); notify('已请求停止朗读。'); } catch (error) { notify(error.message, 'error'); } });
  $('#export-log').addEventListener('click', () => download('robot-session-log.json', JSON.stringify(logs, null, 2)));
  document.addEventListener('visibilitychange', () => { if (document.hidden) stopForBackground(); else lastFrame = null; });
  window.addEventListener('robot-background', stopForBackground);
  window.addEventListener('pagehide', stopForBackground);
  window.addEventListener('beforeunload', event => { if (dirty) { event.preventDefault(); event.returnValue = ''; } });
  setupMaps(); setupMapForms();
}
async function boot() {
  buildForms(); buildFaults();
  try {
    const [configModule, simulationModule, plannerModule, apiModule] = await Promise.all([import('./core/config.js'), import('./core/simulation.js'), import('./core/planner.js'), import('./api-client.js')]);
    core = { ...configModule, ...simulationModule }; planner = plannerModule; api = apiModule;
    bindEvents(); await loadInitial(); goPage(location.hash.slice(1));
    requestAnimationFrame(animationFrame);
    try {
      const status = await api.getSystemStatus();
      $('#credential-status').textContent = status.chat?.configured ? '服务端已有凭据；未验证联网。' : '未设置云端凭据，不会发送云端请求。';
      $('#chat-mode').textContent = status.chat?.enabled ? '云端文字接口（未验证联网）' : '云端对话未启用';
      if (status.warning) notify(status.warning, 'warning');
      if (globalThis.RobotNative) {
        $('#set-credential').disabled = true; $('#clear-credential').disabled = true; $('#chat-credential').disabled = true;
        $('#credential-status').textContent = 'Android 离线原型不保存云端凭据，云端对话不可用。';
        for (const id of ['import-open', 'settings-import', 'export-config', 'export-map', 'export-log']) document.getElementById(id).disabled = true;
        notify('Android 离线模式：配置可在表单保存，当前尚不支持文件选择和下载；无真实驱动连接。');
      }
      if (status?.simulationOnly === false) { perform('stop', ['服务状态与仿真边界不一致']); notify('服务报告非仿真状态，界面保持锁停。此工作台不支持真实电机。', 'error'); }
    } catch (error) { log('服务', `状态查询不可用：${error.message}`); }
  } catch (error) {
    $('#load-error').hidden = false;
    $('#load-error').textContent = `工作台未能启动：${error.message}\n请确认通过项目本地服务或可信 Android 入口打开，并检查核心与 API 模块是否完整。没有任何硬件被启动。`;
    setConnection(false, '界面依赖未就绪'); $('#retry-load').hidden = true;
    $('#state-reason').textContent = '模块未就绪，所有运动操作禁用。';
    log('错误', `界面启动失败：${error.message}`);
  }
}
boot();
