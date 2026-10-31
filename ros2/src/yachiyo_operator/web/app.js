import nipplejs from '/vendor/nipplejs.mjs';
import noUiSlider from '/vendor/nouislider.mjs';
import { createRobotMap } from '/map.js';
import {
  api, store, stateText, stateClass, flagsHtml, escapeHtml, initTheme, setText,
  cssColor, STALE_FLAGS, mapSourceInfo, distanceToTarget,
} from '/common.js';

const $ = id => document.getElementById(id);
initTheme();

let token = store.get('yachiyoToken');
let state = null, map = null, mapRevision = -1;
let lease = null, sequence = 0, queue = Promise.resolve(), heartbeat = null;
let manualTimer = null;
let pollFails = 0;
let offline = false;
let lastOk = 0;
let eventTimer = null;
let drive = { vx: 0, vy: 0, w: 0, active: false };
const speedScale = () => (Number($('speed')?.value) || 10) / 100;

// Manual speed cap: 0.05–0.10 m/s. The gateway clamps the same ceiling server-side.
const SPEED_KEY = 'yachiyoMaxSpeed';
if ($('speed')) {
  const saved = store.get(SPEED_KEY);
  if (saved && /^(?:[2-9]|10)$/.test(saved)) $('speed').value = saved;
  $('speed').addEventListener('input', () => {
    store.set(SPEED_KEY, $('speed').value);
    if ($('speed-val')) $('speed-val').textContent = `${speedScale().toFixed(2)} m/s`;
  });
}

// Third-party map adapter (Leaflet) and local input widgets.
let robotMap = null;
let joystick = null, joystickZoneSize = 0, slideReady = false, sliderOn = null;

function setHtml(el, html) { if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; } }
function show(view) {
  $('pair').classList.toggle('hidden', view !== 'pair');
  $('main').classList.toggle('hidden', view !== 'main');
  document.body.dataset.view = view;
  if (view === 'pair') {
    setConn('idle', '未登录');
    clearInterval(eventTimer); eventTimer = null;
  }
  window.scrollTo(0, 0);
  if (view === 'main') requestAnimationFrame(() => { ensureMap(); initSlider(); initJoystick(); robotMap?.invalidate(); });
}
function message(text) { setText($('reason'), text); }
let notice = '', noticeUntil = 0;
function flash(text) { notice = text; noticeUntil = Date.now() + 4000; message(text); }
function setConn(kind, text) {
  const el = $('conn');
  if (!el) return;
  const cls = kind === 'online' ? 'bg-success-subtle text-success-emphasis'
    : kind === 'offline' ? 'bg-danger-subtle text-danger-emphasis'
      : 'bg-secondary-subtle text-secondary-emphasis';
  el.className = `badge rounded-pill ${cls}`;
  const label = $('conn-text');
  if (label) setText(label, text);
}

// ---------- password login ----------
$('pwd-form').addEventListener('submit', async e => {
  e.preventDefault();
  const pwd = $('pwd').value;
  if (!pwd) { $('pwd-msg').textContent = '请输入密码'; return; }
  try {
    const r = await api('/api/login', { method: 'POST', body: { password: pwd } });
    token = r.token; store.set('yachiyoToken', token); $('pwd').value = ''; $('pwd-msg').textContent = '';
    start();
  } catch (err) {
    $('pwd-msg').textContent = err.status === 401 ? '密码错误' : err.message;
  }
});

// ---------- change password ----------
$('pwd-save').addEventListener('click', async () => {
  const a = $('new-pwd').value, b = $('new-pwd2').value;
  const msgEl = $('pwd-save-msg');
  if (a.length < 8) { msgEl.textContent = '新密码至少 8 位'; return; }
  if (a !== b) { msgEl.textContent = '两次输入不一致'; return; }
  try {
    await api('/api/login/set', { method: 'POST', token, body: { password: a } });
    clearInterval(pollTimer); pollTimer = null;
    $('new-pwd').value = ''; $('new-pwd2').value = '';
    msgEl.textContent = '已修改，正在退出，请用新密码重新登录';
    setTimeout(() => {
      token = null; store.set('yachiyoToken', null); dropLease(); show('pair');
      $('pwd-msg').textContent = '请用新密码登录';
    }, 1500);
  } catch (e) { msgEl.textContent = e.message; }
});

// ---------- pairing ----------
$('pair-submit').addEventListener('click', async () => {
  const code = $('pair-code').value.trim(), device = $('pair-device').value.trim() || '手机';
  if (!/^[0-9]{6}$/.test(code)) { $('pair-status').textContent = '请输入 6 位数字配对码'; return; }
  try {
    const { requestId } = await api('/api/pair', { method: 'POST', body: { code, device } });
    $('pair-status').textContent = '已提交，请在车上屏点“允许”…';
    for (let i = 0; i < 110; i++) {
      await new Promise(r => setTimeout(r, 1000));
      const reply = await api('/api/pair/status', { method: 'POST', body: { requestId } });
      if (reply.status === 'approved') { token = reply.token; store.set('yachiyoToken', token); start(); return; }
      if (reply.status === 'denied') { $('pair-status').textContent = '车上屏拒绝了配对'; return; }
    }
    $('pair-status').textContent = '等待超时，请重新配对';
  } catch (e) { $('pair-status').textContent = e.message; }
});
$('token-submit').addEventListener('click', () => {
  const value = $('token-input').value.trim(); $('token-input').value = '';
  if (!/^[a-f0-9]{64}$/.test(value)) { $('pair-status').textContent = '令牌格式不正确'; return; }
  token = value; store.set('yachiyoToken', token); start();
});
$('forget').addEventListener('click', async () => {
  const old = token;
  await release();
  token = null; store.set('yachiyoToken', null); show('pair');
  if (old) api('/api/logout', { method: 'POST', token: old, body: {} }).catch(() => {});
});

// ---------- control lease ----------
function send(action, args = []) {
  const run = async () => {
    if (!lease) throw new Error('请先申请控制');
    sequence += 1;
    const data = await api('/api/control', { method: 'POST', token, body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence, action, args } });
    state = data; markFresh(); render(); return data;
  };
  queue = queue.then(run, run);
  return queue.catch(e => { flash(e.message); if (e.status === 409 && /会话/.test(e.message)) dropLease(); throw e; });
}
function dropLease() { lease = null; clearInterval(heartbeat); heartbeat = null; stopManual(); render(); }
async function acquire() {
  try {
    const owner = state?.you?.role === 'remote' ? '手机' : '车上屏';
    const data = await api('/api/lease', { method: 'POST', token, body: { owner } });
    lease = data; sequence = 0;
    clearInterval(heartbeat);
    heartbeat = setInterval(() => { if (lease && !document.hidden && !manualTimer) send('heartbeat').catch(() => {}); }, Math.max(100, Math.floor(data.ttlMs / 3.3)));
    render();
  } catch (e) { flash(e.message); }
}
function release() {
  if (!lease) return Promise.resolve();
  sequence += 1;
  const sent = api('/api/control', { method: 'POST', token, keepalive: true, body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence, action: 'release', args: [] } }).catch(() => {});
  dropLease();
  return sent;
}
$('acquire').addEventListener('click', acquire);
$('release').addEventListener('click', release);
document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
window.addEventListener('pagehide', release);

$('stop').addEventListener('click', async () => {
  try { state = await api('/api/stop', { method: 'POST', token, body: {} }); markFresh(); dropLease(); render(); } catch (e) { flash(e.message); }
});
$('clear').addEventListener('click', () => send('clearFaults').catch(() => {}));
$('pause').addEventListener('click', () => send('pause').catch(() => {}));
$('goal-accept').addEventListener('click', () => state?.pendingGoal && send('acceptGoal', [state.pendingGoal.id]).catch(() => {}));
$('car-start').addEventListener('click', () => send('pressStart').catch(() => {}));
$('sim-press').addEventListener('click', () => api('/api/sim', { method: 'POST', token, body: { name: 'pressStart' } }).then(d => { state = d; render(); }, e => flash(e.message)));

// ---------- Leaflet map ----------
function ensureMap() {
  if (!robotMap) robotMap = createRobotMap('map', { onClick: handleMapClick });
}
function updateMap(nav, goal) {
  ensureMap();
  robotMap.update(map, nav, goal);
}

let relocMode = false;
function handleMapClick(e) {
  if (!lease || offline) return;
  const x = Math.round(e.latlng.lng * 100) / 100;
  const y = Math.round(e.latlng.lat * 100) / 100;
  if (relocMode) {
    const yaw = Math.round((state?.pose?.yaw ?? 0) * 1000) / 1000;
    send('setInitialPose', [x, y, yaw]).then(() => {
      relocMode = false; $('reloc').classList.remove('btn-primary'); $('reloc').classList.add('btn-outline-secondary');
      $('reloc').setAttribute('aria-pressed', 'false');
    }).catch(() => {});
    return;
  }
  send('selectTarget', [[x, y]]).catch(() => {});
}
$('reloc').addEventListener('click', () => {
  relocMode = !relocMode;
  $('reloc').classList.toggle('btn-primary', relocMode);
  $('reloc').classList.toggle('btn-outline-secondary', !relocMode);
  $('reloc').setAttribute('aria-pressed', String(relocMode));
  setText($('target-text'), relocMode ? '点地图设置初始位姿' : (state?.nav?.target ? `目标 (${state.nav.target[0].toFixed(2)}, ${state.nav.target[1].toFixed(2)})` : '点地图选目标'));
});

// ---------- manual drive ----------
let driveInFlight = false;
const canDrive = () => !offline && Boolean(lease && state?.nav?.manual);
const pushDrive = () => {
  if (!lease) return;
  const stopping = !drive.vx && !drive.vy && !drive.w;
  if (driveInFlight && !stopping) return;
  driveInFlight = true;
  send('manualDrive', [drive.vx, drive.w, drive.vy])
    .catch(() => stopManual())
    .finally(() => { driveInFlight = false; });
};
function syncDrive() {
  if (drive.active && !manualTimer) { pushDrive(); manualTimer = setInterval(pushDrive, 100); }
  if (!drive.active && manualTimer) { clearInterval(manualTimer); manualTimer = null; pushDrive(); }
}
function stopManual() {
  clearInterval(manualTimer); manualTimer = null;
  Object.assign(drive, { vx: 0, vy: 0, w: 0, active: false });
}
function initJoystick() {
  const zone = $('joy');
  if (!zone) return;
  const width = zone.clientWidth;
  if (!width) return;
  if (joystick) {
    if (joystickZoneSize === width) return;
    joystick.destroy();
    joystick = null;
  }
  joystickZoneSize = width;
  const rect = zone.getBoundingClientRect();
  joystick = nipplejs.create({
    zone,
    mode: 'static',
    // nipplejs treats numeric x/y as page coordinates of the stick centre; CSS centres the visual.
    position: {
      x: rect.left + window.scrollX + rect.width / 2,
      y: rect.top + window.scrollY + rect.height / 2,
    },
    color: cssColor('--brand', '#0b6e7f'),
    size: Math.min(150, Math.floor(zone.clientWidth * 0.8)),
    threshold: 0.08,
    fadeTime: 150,
    restOpacity: 0.55,
  });
  joystick.on('start', () => {
    if (!canDrive()) return;
    drive.active = true;
    syncDrive();
  });
  joystick.on('move', (evt, data) => {
    if (!drive.active || !canDrive()) return;
    const payload = data || evt?.data || evt;
    const v = payload?.vector || { x: 0, y: 0 };
    let nx = v.y, ny = v.x;               // nipplejs: y+ = up (forward); EP +y is left, and the stick's left reads x-
    if (Math.hypot(nx, ny) < 0.12) { nx = 0; ny = 0; }
    const vmax = speedScale();
    drive.vx = Math.round(nx * vmax * 1000) / 1000;
    drive.vy = Math.round(ny * vmax * 1000) / 1000;
    drive.w = 0;
  });
  joystick.on('end', () => {
    if (!drive.active) return;
    drive.active = false; drive.vx = 0; drive.vy = 0; drive.w = 0;
    syncDrive();
  });
}
$('manual-start').addEventListener('click', () => send('startManual').catch(() => {}));
$('jump-manual').addEventListener('click', () => $('manual').scrollIntoView({ behavior: 'smooth', block: 'start' }));
$('quick-start').addEventListener('click', async () => {
  try {
    await send('clearFaults');
    if (!(await waitMcu('IDLE', 2500))) {
      flash(`下位机未进入可布防状态：${state?.nav?.mcuText || '未知'}`);
      return;
    }
    await send('startManual');
    message('已清锁并布防；请在车上屏按启动');
  } catch (e) { /* send() shows the refusal */ }
});

// Direction buttons for mouse/trackpad: same stream as the stick, hold to move.
for (const [id, make] of [
  ['go-fwd', () => [speedScale(), 0]],
  ['go-back', () => [-speedScale(), 0]],
  ['go-left', () => [0, speedScale()]],
  ['go-right', () => [0, -speedScale()]],
]) {
  const el = $(id);
  if (!el) continue;
  const start = e => {
    e.preventDefault();
    if (!canDrive()) return;
    stopManual();
    const [vx, vy] = make();
    drive.vx = vx; drive.vy = vy; drive.w = 0; drive.active = true; syncDrive();
  };
  const end = () => { if (!drive.active) return; drive.w = 0; drive.vx = 0; drive.vy = 0; drive.active = false; syncDrive(); };
  el.addEventListener('pointerdown', start);
  el.addEventListener('pointerup', end);
  el.addEventListener('pointercancel', end);
  el.addEventListener('pointerleave', end);
}

// Hold-to-turn buttons still drive the same manualDrive stream.
for (const [id, w] of [['turn-left', 0.20], ['turn-right', -0.20]]) {
  const el = $(id);
  if (!el) continue;
  const start = e => {
    e.preventDefault();
    if (!canDrive()) return;
    drive.vx = 0; drive.vy = 0; drive.w = w; drive.active = true; syncDrive();
  };
  const end = () => { if (!drive.active) return; drive.w = 0; drive.active = false; syncDrive(); };
  el.addEventListener('pointerdown', start);
  el.addEventListener('pointerup', end);
  el.addEventListener('pointercancel', end);
  el.addEventListener('pointerleave', end);
}

// ---------- noUiSlider start gesture ----------
function initSlider() {
  const el = $('slide');
  if (!el || slideReady) return;
  noUiSlider.create(el, {
    start: 0,
    connect: [true, false],
    range: { min: 0, max: 100 },
    step: 1,
    behaviour: 'drag-tap',
    keyboardSupport: true,
  });
  slideReady = true;
  sliderOn = null;
  el.noUiSlider.on('end', values => {
    const value = Number(values[0]);
    const enabled = sliderOn === true;
    el.noUiSlider.set(0);
    if (enabled && value >= 96) {
      send('start', state?.you?.role === 'remote' ? ['slide-confirmed'] : []).catch(() => {});
    }
  });
  setSliderEnabled(false);
}
function setSliderEnabled(on) {
  const el = $('slide');
  if (!el) return;
  const wrap = el.closest('.slide-wrap');
  wrap?.classList.toggle('disabled', !on);
  if (on === sliderOn) return;
  sliderOn = on;
  if (el.noUiSlider) {
    if (on) el.noUiSlider.enable(); else el.noUiSlider.disable();
  }
}
function slideLabel(nav, holding) {
  if (offline) return '连接中断，正在重试…';
  if (!holding) return '请先申请控制';
  if (nav.state === 'NAVIGATING') return '导航中…';
  if (!nav.target) return '先在地图选择目标';
  if (nav.mcuState === 'LOCKED') return '先清锁并布防';
  if (nav.mcuState === 'ARMED') return '请在车上按启动';
  return '向右滑动：开始导航';
}

// ---------- on-board screen tools ----------
$('pair-open').addEventListener('click', () => send('openPairing').catch(() => {}));
$('pair-requests').addEventListener('click', e => {
  const b = e.target.closest('button[data-act]');
  if (b) send(b.dataset.act, [b.dataset.id]).catch(() => {});
});
$('devices').addEventListener('click', e => {
  const b = e.target.closest('button[data-dev]');
  if (b) send('revokeDevice', [b.dataset.dev]).catch(() => {});
});

// ---------- rendering ----------
function batteryLevel(mcu) {
  const pct = Number.parseInt(mcu.batteryPercent, 10);
  return Number.isFinite(pct) ? pct : null;
}
function renderSteps(mcuState) {
  const stage = { LOCKED: 0, IDLE: 1, ARMED: 2, RUNNING: 3 }[mcuState] ?? 0;
  document.querySelectorAll('#steps li').forEach((li, i) => {
    li.classList.toggle('done', i < stage);
    li.classList.toggle('current', i === stage && stage < 3);
  });
}
function markFresh() { lastOk = Date.now(); }
function routeRemaining(nav) {
  if (!nav?.pose || !Array.isArray(nav.path) || nav.path.length < 2) return null;
  let best = 0, bestDistance = Infinity;
  nav.path.forEach((p, i) => {
    const d = Math.hypot(p[0] - nav.pose.x, p[1] - nav.pose.y);
    if (d < bestDistance) { bestDistance = d; best = i; }
  });
  let remaining = 0;
  for (let i = best; i < nav.path.length - 1; i++) {
    remaining += Math.hypot(nav.path[i + 1][0] - nav.path[i][0], nav.path[i + 1][1] - nav.path[i][1]);
  }
  return remaining;
}
function setMapSource(source) {
  const info = mapSourceInfo(source);
  const el = $('map-source');
  if (el) el.className = `badge rounded-pill ${info.cls}`;
  setText(el, info.text);
  return info;
}
function targetText(nav) {
  if (relocMode) return '点地图设置初始位姿';
  if (!nav?.target) return '点地图选目标';
  let text = `目标 (${nav.target[0].toFixed(2)}, ${nav.target[1].toFixed(2)})`;
  const distance = distanceToTarget(nav);
  if (distance != null) text += ` · 距 ${distance.toFixed(2)} m`;
  if (nav.navState === 'NAVIGATING') {
    const remaining = routeRemaining(nav);
    if (remaining != null) text += ` · 余 ${remaining.toFixed(1)} m`;
  }
  return text;
}
const EVENT_TYPES = {
  lease: '租约', control: '操作', stop: '锁停', navigate: '导航', 'mcu-lock': '下位机',
  pairing: '配对', 'lease-expired': '租约', 'goal-proposed': '目标',
};
const EVENT_ACTIONS = {
  clearFaults: '清锁', startManual: '布防 / 手动', pressStart: '车上启动', selectTarget: '选择目标',
  setInitialPose: '设置初始位姿', pause: '暂停导航', acceptGoal: '采纳助手目标', release: '释放控制',
  stop: '锁停', start: '开始导航', plan: '规划', openPairing: '开放配对',
  approvePairing: '允许配对', denyPairing: '拒绝配对', revokeDevice: '撤销设备',
};
const EVENT_CLASS = {
  lease: 'bg-info-subtle text-info-emphasis', 'lease-expired': 'bg-danger-subtle text-danger-emphasis',
  control: 'bg-secondary-subtle text-secondary-emphasis', stop: 'bg-danger-subtle text-danger-emphasis',
  navigate: 'bg-success-subtle text-success-emphasis', 'mcu-lock': 'bg-warning-subtle text-warning-emphasis',
  pairing: 'bg-info-subtle text-info-emphasis', 'goal-proposed': 'bg-warning-subtle text-warning-emphasis',
};
function renderEvents(logs, nowMs) {
  const list = $('event-list');
  if (!list) return;
  const rows = (logs || []).slice(-10).reverse().map(e => {
    const label = EVENT_TYPES[e.type] || e.type;
    const text = e.type === 'control' ? (EVENT_ACTIONS[e.message] || e.message) : e.message;
    const cls = EVENT_CLASS[e.type] || 'bg-secondary-subtle text-secondary-emphasis';
    const when = agoText(e.atMs, nowMs);
    return `<div class="list-group-item d-flex align-items-start gap-2 px-0"><span class="badge rounded-pill ${cls}">${escapeHtml(label)}</span><span class="small flex-grow-1">${escapeHtml(text)}</span><span class="event-time small text-secondary">${escapeHtml(when)}</span></div>`;
  }).join('');
  setHtml(list, rows || '<div class="list-group-item px-0 small text-secondary">暂无事件</div>');
}
function agoText(atMs, nowMs) {
  if (!Number.isFinite(atMs) || !Number.isFinite(nowMs)) return '';
  const seconds = Math.max(0, Math.round((nowMs - atMs) / 1000));
  if (seconds < 5) return '刚刚';
  if (seconds < 60) return `${seconds} 秒前`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} 分钟前`;
  return `${Math.floor(minutes / 60)} 小时前`;
}
async function fetchLogs() {
  if (!token || offline || !state || state.you?.role !== 'controller') return;
  try {
    const data = await api('/api/logs', { token });
    renderEvents(data.logs, data.nowMs);
  } catch (e) { /* logs are a convenience; never break the console over them */ }
}
function startEvents() {
  if (eventTimer) return;
  eventTimer = setInterval(() => { if (!document.hidden) fetchLogs(); }, 5000);
  fetchLogs();
}
function render() {
  if (!state) return;
  const nav = state.nav;
  const holding = Boolean(lease && state.lease?.yours);
  const shown = offline ? 'OFFLINE' : nav.state;

  setText($('mode'), state.mode === 'network-simulation' ? '仿真' : '实车');
  setText($('state'), offline ? '离线' : stateText(nav.state));
  $('state').className = `badge rounded-pill fs-6 px-3 py-2 ${stateClass(shown)}`;
  const leaseSeconds = state.lease ? Math.max(0, Number(state.lease.remainingMs) || 0) / 1000 : 0;
  setText($('lease'), state.lease
    ? `控制者：${state.lease.owner}${holding ? '（本机）' : ''} · 租约 ${leaseSeconds.toFixed(1)} s`
    : '无人控制');
  message(offline ? '与小车失去连接，正在重试…' : (Date.now() < noticeUntil ? notice : nav.reason));
  setHtml($('flags'), offline ? STALE_FLAGS : flagsHtml(nav));
  $('stats')?.classList.toggle('stale', offline);
  $('map-stale')?.classList.toggle('hidden', !offline);
  const hasGrid = Boolean(map && map.cells && map.width && map.height);
  $('map-empty')?.classList.toggle('hidden', hasGrid);
  const sourceInfo = setMapSource(map?.source);
  setText($('updated'), offline ? '数据已过期'
    : (lastOk ? `数据更新：${new Date(lastOk).toLocaleTimeString('zh-CN', { hour12: false })}` : '数据更新：—'));

  renderSteps(nav.mcuState);
  $('press').classList.toggle('hidden', offline || !(nav.startPending && nav.mcuState === 'ARMED'));
  const mcuState = nav.mcuState;
  const canArm = mcuState === 'IDLE' || mcuState === 'RUNNING';
  $('acquire').disabled = offline || Boolean(state.lease);
  $('release').disabled = !holding || offline;
  $('clear').disabled = offline || !holding || mcuState !== 'LOCKED';
  $('pause').disabled = offline || !holding || nav.navState !== 'NAVIGATING';
  $('manual-start').disabled = offline || !holding || !canArm;
  $('quick-start').disabled = offline || !holding || mcuState !== 'LOCKED';
  const slideOn = !offline && holding && Boolean(nav.target) && nav.state !== 'NAVIGATING' && canArm;
  setSliderEnabled(slideOn);
  setText($('slide-label'), slideLabel(nav, holding));
  if ($('reloc')) $('reloc').disabled = offline || !holding;

  setText($('target-text'), targetText(nav));

  const mcu = nav.mcu || {};
  const pct = batteryLevel(mcu);
  if ($('bat')) {
    setText($('bat'), pct === null ? '—' : `${pct}%`);
    $('bat').classList.toggle('text-danger', pct !== null && pct <= 15);
    $('bat').classList.toggle('text-warning', pct !== null && pct > 15 && pct <= 30);
  }
  if ($('bat-fill')) {
    $('bat-fill').style.width = pct === null ? '0%' : `${Math.max(0, Math.min(100, pct))}%`;
    $('bat-fill').className = `progress-bar ${pct === null || pct <= 15 ? 'bg-danger' : pct <= 30 ? 'bg-warning' : 'bg-success'}`;
    $('bat-fill').parentElement?.setAttribute('aria-valuenow', pct === null ? '0' : String(pct));
  }
  if ($('pose')) setText($('pose'), nav.pose ? `${nav.pose.x.toFixed(2)}, ${nav.pose.y.toFixed(2)}` : '—');
  if ($('yaw')) setText($('yaw'), nav.pose ? `${(nav.pose.yaw * 180 / Math.PI).toFixed(0)}°` : '—');
  setText($('diag-ep'), mcu.epVersion || '—');
  setText($('diag-tilt'), (mcu.pitchDeg != null || mcu.rollDeg != null)
    ? `${mcu.pitchDeg ?? '—'}° / ${mcu.rollDeg ?? '—'}°` : '—');
  setText($('diag-faults'), mcu.faults || '—');
  setText($('diag-nav'), nav.navState || '—');
  setText($('diag-map'), `${nav.mapRevision ?? '—'} · ${sourceInfo.text}`);
  setText($('diag-clear'), nav.minClearanceM != null ? `${nav.minClearanceM.toFixed(2)} m` : '—');
  if ($('speed-val')) $('speed-val').textContent = `${speedScale().toFixed(2)} m/s`;
  if ($('manual-state')) {
    const num = v => (Math.abs(v) < 0.005 ? '0.00' : v.toFixed(2));
    const live = drive.active
      ? `前 ${num(drive.vx)} · 横 ${num(drive.vy)} · 转 ${num(drive.w)}`
      : (nav.mcuState === 'RUNNING' ? '底盘可动' : (nav.mcuText || '底盘未启动'));
    setText($('manual-state'), live);
  }
  const drivable = canDrive();
  $('joy').classList.toggle('disabled', !drivable);
  $('joy').setAttribute('aria-disabled', String(!drivable));
  for (const id of ['go-fwd', 'go-back', 'go-left', 'go-right', 'turn-left', 'turn-right']) {
    const el = $(id);
    if (el) el.disabled = !drivable;
  }
  // Keep the static joystick's event origin on its visual centre after layout changes.
  if (!drive.active && joystick?.reposition) requestAnimationFrame(() => joystick.reposition());

  const goal = offline ? null : state.pendingGoal;
  $('goal').classList.toggle('hidden', !goal);
  if (goal) {
    setText($('goal-text'), `(${goal.target[0].toFixed(2)}, ${goal.target[1].toFixed(2)}) · 剩余 ${Math.ceil(goal.remainingMs / 1000)} 秒`);
    $('goal-accept').disabled = !holding || offline;
  }

  const controller = state.you?.role === 'controller';
  $('account').classList.toggle('hidden', !controller);
  $('controller-tools').classList.toggle('hidden', !controller);
  $('events')?.classList.toggle('hidden', !controller);
  if (controller) startEvents();
  $('car-start').classList.toggle('hidden', !controller);
  $('car-start').disabled = offline || !(holding && nav.mcuState === 'ARMED');
  $('sim-tools').classList.toggle('hidden', !(controller && state.mode === 'network-simulation'));
  if ($('sim-press')) $('sim-press').disabled = offline;
  if (controller) {
    setText($('pair-code-show'), state.pairing?.code || '');
    $('pair-open').disabled = offline || !holding;
    const pairDisabled = holding && !offline ? '' : 'disabled';
    setHtml($('pair-requests'), (state.pairing?.requests || []).map(r => `<div class="list-group-item d-flex flex-wrap align-items-center justify-content-between gap-2 px-0"><span>${escapeHtml(r.device)} 请求配对</span><span class="d-flex gap-2"><button data-act="approvePairing" data-id="${escapeHtml(r.id)}" class="btn btn-sm btn-primary" type="button" ${pairDisabled}>允许</button><button data-act="denyPairing" data-id="${escapeHtml(r.id)}" class="btn btn-sm btn-outline-secondary" type="button" ${pairDisabled}>拒绝</button></span></div>`).join(''));
    setHtml($('devices'), (state.devices || []).map(d => `<div class="list-group-item d-flex flex-wrap align-items-center justify-content-between gap-2 px-0"><span>已配对：${escapeHtml(d.name)}</span><button data-dev="${escapeHtml(d.id)}" class="btn btn-sm btn-outline-secondary" type="button" ${pairDisabled}>撤销</button></div>`).join(''));
  }

  updateMap(nav, goal);
}

async function loadMap() {
  if (map && state && state.nav.mapRevision === mapRevision) return;
  map = await api('/api/map', { token });
  mapRevision = map.revision;
}
async function refreshState() {
  state = await api('/api/state', { token });
  offline = false; pollFails = 0; setConn('online', '在线'); markFresh();
  render();
  return state;
}
async function waitMcu(target, timeoutMs) {
  const until = Date.now() + timeoutMs;
  while (Date.now() < until) {
    await refreshState();
    if (state?.nav?.mcuState === target) return true;
    await new Promise(r => setTimeout(r, 150));
  }
  return false;
}
async function poll() {
  const active = token;
  if (!active) return;
  try {
    const stateNow = await api('/api/state', { token: active });
    if (token !== active) return;
    state = stateNow;
    pollFails = 0; offline = false;
    setConn('online', '在线');
    markFresh();
    if (lease && !state.lease?.yours) dropLease();
    await loadMap(); render();
  } catch (e) {
    if (token !== active) return;
    if (e.status === 401) {
      offline = false;
      token = null; store.set('yachiyoToken', null); dropLease(); setConn('idle', '未登录'); show('pair');
    } else {
      pollFails += 1;
      if (pollFails >= 3) {
        offline = true;
        setConn('offline', '离线');
        if (state) render();
        else {
          message('与小车失去连接，正在重试…');
          setText($('state'), '离线');
          $('state').className = 'badge rounded-pill fs-6 px-3 py-2 bg-secondary-subtle text-secondary-emphasis';
          $('map-stale')?.classList.remove('hidden');
        }
      } else {
        message(e.message);
      }
    }
  }
}
let pollTimer = null;
function start() {
  offline = false; pollFails = 0;
  show('main');
  window.scrollTo(0, 0);
  clearInterval(pollTimer);
  poll();
  pollTimer = setInterval(() => { if (!document.hidden) poll(); }, 400);
}
if (token) start(); else { show('pair'); setConn('idle', '未登录'); }
window.addEventListener('resize', () => { robotMap?.invalidate(); initJoystick(); render(); });
window.addEventListener('themechange', () => {
  robotMap?.refreshTheme();
  updateMap(state?.nav, state?.pendingGoal || null);
  render();
});
