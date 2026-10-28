import { api, store, drawMap, stateText, flagsHtml, escapeHtml } from '/remote/common.js';

const $ = id => document.getElementById(id);
let token = store.get('robotNavToken');
let state = null, map = null, mapRevision = -1, transform = null;
let lease = null, sequence = 0, queue = Promise.resolve(), heartbeat = null;
let obstacleMode = false, firstCorner = null, simObstacleMode = false;
let manualTimer = null;
// Mecanum manual drive: the stick translates (vx forward, vy left), the hold buttons rotate.
const drive = { vx: 0, vy: 0, w: 0, stick: false, turn: 0 };
const simSwitches = { keyAllowed: true, estopOnline: true, estopReleased: true, camera: true };

// Only touch the DOM when content changes, so buttons stay tappable between polls.
function setHtml(el, html) { if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; } }
function show(view) { $('pair').classList.toggle('hidden', view !== 'pair'); $('main').classList.toggle('hidden', view !== 'main'); }
function message(text) { $('reason').textContent = text; }

// ---------- pairing ----------
$('pair-submit').addEventListener('click', async () => {
  const code = $('pair-code').value.trim(), device = $('pair-device').value.trim() || '手机';
  if (!/^[0-9]{6}$/.test(code)) { $('pair-status').textContent = '请输入 6 位数字配对码'; return; }
  try {
    const { requestId } = await api('/api/pair', { method: 'POST', body: { code, device } });
    $('pair-status').textContent = '已提交，请在车上平板点“允许”…';
    for (let i = 0; i < 120; i++) {
      await new Promise(r => setTimeout(r, 1000));
      const reply = await api('/api/pair/status', { method: 'POST', body: { requestId } });
      if (reply.status === 'approved') { token = reply.token; store.set('robotNavToken', token); start(); return; }
      if (reply.status === 'denied') { $('pair-status').textContent = '平板拒绝了配对'; return; }
    }
    $('pair-status').textContent = '等待超时，请重新配对';
  } catch (e) { $('pair-status').textContent = e.message; }
});
$('token-submit').addEventListener('click', () => {
  const value = $('token-input').value.trim(); $('token-input').value = '';
  if (!/^[a-f0-9]{64}$/.test(value)) { $('pair-status').textContent = '令牌格式不正确'; return; }
  token = value; store.set('robotNavToken', token); start();
});
$('forget').addEventListener('click', () => { release(); token = null; store.set('robotNavToken', null); show('pair'); });

// ---------- control lease ----------
function send(action, args = []) {
  const run = async () => {
    if (!lease) throw new Error('请先申请控制');
    sequence += 1;
    const data = await api('/api/control', { method: 'POST', token, body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence, action, args } });
    state = data; render(); return data;
  };
  queue = queue.then(run, run);
  return queue.catch(e => { message(e.message); if (e.status === 409) dropLease(); throw e; });
}
function dropLease() { lease = null; clearInterval(heartbeat); heartbeat = null; stopManual(); render(); }
async function acquire() {
  try {
    const owner = state?.you?.role === 'remote' ? '手机' : '车上平板';
    const data = await api('/api/lease', { method: 'POST', token, body: { owner } });
    lease = data; sequence = 0;
    clearInterval(heartbeat);
    heartbeat = setInterval(() => { if (lease && !document.hidden) send('heartbeat').catch(() => {}); }, Math.max(100, Math.floor(data.ttlMs / 3.3)));
    render();
  } catch (e) { message(e.message); }
}
function release() {
  if (!lease) return;
  sequence += 1;
  api('/api/control', { method: 'POST', token, keepalive: true, body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence, action: 'release', args: [] } }).catch(() => {});
  dropLease();
}
$('acquire').addEventListener('click', acquire);
$('release').addEventListener('click', release);
// Leaving the page (screen lock, app switch, tab hidden) gives control back; the car locks when the lease lapses.
document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
window.addEventListener('pagehide', release);

$('stop').addEventListener('click', async () => {
  try { state = await api('/api/stop', { method: 'POST', token, body: {} }); dropLease(); render(); } catch (e) { message(e.message); }
});
$('clear').addEventListener('click', () => send('clearFaults').catch(() => {}));
$('obstacle-gone').addEventListener('click', () => send('confirmObstacleGone').catch(() => {}));
$('plan').addEventListener('click', () => send('plan').catch(() => {}));
$('pause').addEventListener('click', () => send('pause').catch(() => {}));
$('goal-accept').addEventListener('click', () => state?.pendingGoal && send('acceptGoal', [state.pendingGoal.id]).catch(() => {}));

// ---------- slide to start ----------
(function slide() {
  const track = $('slide'), knob = track.querySelector('.knob');
  let dragging = false, startX = 0, offset = 0;
  const max = () => track.clientWidth - knob.clientWidth - 6;
  const set = x => { offset = Math.max(0, Math.min(max(), x)); knob.style.left = `${3 + offset}px`; };
  track.addEventListener('pointerdown', e => { if (track.classList.contains('disabled')) return; dragging = true; startX = e.clientX - offset; track.setPointerCapture(e.pointerId); });
  track.addEventListener('pointermove', e => { if (dragging) set(e.clientX - startX); });
  const end = () => {
    if (!dragging) return; dragging = false;
    if (offset >= max() - 4) {
      const args = state?.you?.role === 'remote' ? ['slide-confirmed'] : [];
      send('start', args).catch(() => {});
    }
    set(0);
  };
  track.addEventListener('pointerup', end); track.addEventListener('pointercancel', end);
})();

// ---------- map interaction ----------
$('obstacle-undo').addEventListener('click', () => send('removeObstacle').then(() => loadMap(true)).catch(() => {}));
$('obstacle-mode').addEventListener('click', () => { obstacleMode = !obstacleMode; simObstacleMode = false; firstCorner = null; render(); });
$('sim-obstacle').addEventListener('click', () => { simObstacleMode = !simObstacleMode; obstacleMode = false; firstCorner = null; render(); });
$('map').addEventListener('click', e => {
  if (!transform || !lease && !simObstacleMode) return;
  const rect = e.currentTarget.getBoundingClientRect();
  const [x, y] = transform.toWorld(e.clientX - rect.left, e.clientY - rect.top);
  if (obstacleMode || simObstacleMode) {
    if (!firstCorner) { firstCorner = [x, y]; render(); return; }
    const [x0, y0] = firstCorner; firstCorner = null;
    const poly = [[Math.min(x0, x), Math.min(y0, y)], [Math.max(x0, x), Math.min(y0, y)], [Math.max(x0, x), Math.max(y0, y)], [Math.min(x0, x), Math.max(y0, y)]];
    if (simObstacleMode) { simObstacleMode = false; api('/api/sim', { method: 'POST', token, body: { name: 'unknownObstacle', value: poly } }).then(d => { state = d; render(); }, err => message(err.message)); }
    else { obstacleMode = false; send('addObstacle', [poly]).then(() => loadMap(true)).catch(() => {}); }
    return;
  }
  send('selectTarget', [[x, y]]).catch(() => {});
});

// ---------- manual drive (hold to move, release stops; the server scales to the 0.10 m/s envelope) ----------
const pushDrive = () => send('manualDrive', [drive.vx, drive.w, drive.vy]).catch(() => stopManual());
function syncDrive() {
  const active = drive.stick || drive.turn !== 0;
  drive.w = drive.turn * 0.15;
  if (active && !manualTimer) { pushDrive(); manualTimer = setInterval(pushDrive, 100); }
  if (!active && manualTimer) { clearInterval(manualTimer); manualTimer = null; pushDrive(); } // explicit zero on release
}
function centreStick() { const s = $('joy').querySelector('.stick'); s.style.left = '58px'; s.style.top = '58px'; }
function stopManual() {
  clearInterval(manualTimer); manualTimer = null;
  Object.assign(drive, { vx: 0, vy: 0, w: 0, stick: false, turn: 0 }); centreStick();
}
$('manual-start').addEventListener('click', () => send('startManual').catch(() => {}));
$('follow-start').addEventListener('click', () => send('startFollow').catch(() => {}));
const canDrive = () => lease && state?.nav?.manual;
(function joystick() {
  const pad = $('joy'), stick = pad.querySelector('.stick');
  const update = e => {
    const r = pad.getBoundingClientRect(), cx = r.width / 2, cy = r.height / 2;
    let dx = e.clientX - r.left - cx, dy = e.clientY - r.top - cy; const d = Math.hypot(dx, dy), lim = 58;
    if (d > lim) { dx *= lim / d; dy *= lim / d; }
    stick.style.left = `${58 + dx}px`; stick.style.top = `${58 + dy}px`;
    // Screen up = forward (+x), screen left = body left (+y): any direction, including reverse and sideways.
    drive.vx = -dy / lim * 0.1; drive.vy = -dx / lim * 0.1;
  };
  const release = () => { drive.stick = false; drive.vx = 0; drive.vy = 0; centreStick(); syncDrive(); };
  pad.addEventListener('pointerdown', e => {
    if (!canDrive()) return; pad.setPointerCapture(e.pointerId); update(e); drive.stick = true; syncDrive();
  });
  pad.addEventListener('pointermove', e => { if (drive.stick) update(e); });
  pad.addEventListener('pointerup', release); pad.addEventListener('pointercancel', release);
})();
for (const [id, dir] of [['turn-left', 1], ['turn-right', -1]]) {
  const b = $(id);
  const release = () => { if (drive.turn === dir) { drive.turn = 0; syncDrive(); } };
  b.addEventListener('pointerdown', e => { if (!canDrive()) return; b.setPointerCapture(e.pointerId); drive.turn = dir; syncDrive(); });
  b.addEventListener('pointerup', release); b.addEventListener('pointercancel', release);
}

// ---------- tablet-only tools ----------
$('pair-open').addEventListener('click', () => send('openPairing').catch(() => {}));
document.querySelectorAll('[data-sim]').forEach(b => b.addEventListener('click', () => {
  const name = b.dataset.sim;
  simSwitches[name] = !simSwitches[name];
  api('/api/sim', { method: 'POST', token, body: { name, value: simSwitches[name] } }).then(d => { state = d; render(); }, e => message(e.message));
}));
$('sim-clear').addEventListener('click', () => api('/api/sim', { method: 'POST', token, body: { name: 'clearUnknown' } }).catch(e => message(e.message)));
$('pair-requests').addEventListener('click', e => { const b = e.target.closest('button[data-act]'); if (b) send(b.dataset.act, [b.dataset.id]).catch(() => {}); });
$('devices').addEventListener('click', e => { const b = e.target.closest('button[data-dev]'); if (b) send('revokeDevice', [b.dataset.dev]).catch(() => {}); });

// ---------- rendering ----------
function render() {
  if (!state) return;
  const nav = state.nav, holding = Boolean(lease && state.lease?.yours);
  $('mode').textContent = state.mode === 'network-simulation' ? '· 仿真' : '· 实车';
  $('state').textContent = stateText(nav.state); $('state').className = `pill ${nav.state}`;
  $('lease').textContent = state.lease ? `控制者：${state.lease.owner}${holding ? '（本机）' : ''}` : '无人控制';
  message(nav.reason + (nav.localization && nav.state !== 'RUNNING' ? `（定位：${nav.localization}）` : ''));
  setHtml($('flags'), flagsHtml(nav.mcu));
  $('acquire').disabled = Boolean(state.lease); $('release').disabled = !holding;
  for (const id of ['clear', 'plan', 'pause', 'obstacle-mode']) $(id).disabled = !holding;
  // An unknown-obstacle stop is resolved by drawing the obstacle into the map, or (for a person who has walked
  // away) by confirming it is gone; the server re-checks lidar and ultrasonics before accepting.
  $('obstacle-gone').classList.toggle('hidden', !(nav.state === 'LOCKED' && (nav.faults || []).includes('obstacle')));
  $('obstacle-gone').disabled = !holding;
  $('obstacle-undo').disabled = !holding || !(map?.operatorObstacles > 0);
  $('slide').classList.toggle('disabled', !holding || !['READY', 'PAUSED'].includes(nav.state));
  $('tap-mode').textContent = simObstacleMode ? '仿真：点两个角放置未知障碍' : obstacleMode ? '画障碍：点两个对角' : '点地图选目标';
  const goal = state.pendingGoal;
  $('goal').classList.toggle('hidden', !goal);
  if (goal) { $('goal-text').textContent = `(${goal.target[0].toFixed(2)}, ${goal.target[1].toFixed(2)})，剩余 ${Math.ceil(goal.remainingMs / 1000)} 秒`; $('goal-accept').disabled = !holding; }
  $('manual').classList.toggle('hidden', !map?.manualEnabled);
  $('manual-start').disabled = !holding;
  $('follow').classList.toggle('hidden', !map?.followEnabled);
  $('follow-start').disabled = !holding || nav.follow;
  $('follow-info').textContent = `胸牌编号 ${map?.followTagId ?? ''}${nav.follow ? ' · 跟随中' : ''}${nav.followTarget ? ' · 已看到' : ''}`;
  const controller = state.you?.role === 'controller';
  $('controller-tools').classList.toggle('hidden', !controller);
  $('sim-tools').classList.toggle('hidden', !(controller && state.mode === 'network-simulation'));
  if (controller) {
    $('pair-code-show').textContent = state.pairing?.code || '';
    $('pair-open').disabled = !holding;
    setHtml($('pair-requests'), (state.pairing?.requests || []).map(r => `<div><span>${escapeHtml(r.device)} 请求配对</span><span><button data-act="approvePairing" data-id="${escapeHtml(r.id)}" class="primary" type="button" ${holding ? '' : 'disabled'}>允许</button> <button data-act="denyPairing" data-id="${escapeHtml(r.id)}" type="button" ${holding ? '' : 'disabled'}>拒绝</button></span></div>`).join(''));
    setHtml($('devices'), (state.devices || []).map(d => `<div><span>已配对：${escapeHtml(d.name)}</span><button data-dev="${escapeHtml(d.id)}" type="button" ${holding ? '' : 'disabled'}>撤销</button></div>`).join(''));
  }
  if (map) transform = drawMap($('map'), map, nav, { pendingGoal: goal?.target, draft: firstCorner ? [firstCorner, firstCorner, firstCorner] : null });
}

async function loadMap(force = false) {
  if (!force && map && state && state.mapRevision === mapRevision) return;
  map = await api('/api/map', { token }); mapRevision = map.revision;
}
async function poll() {
  if (!token) return;
  try {
    state = await api('/api/state', { token });
    if (lease && !state.lease?.yours) dropLease();
    await loadMap(); render();
  } catch (e) {
    message(e.message);
    if (e.status === 401) { token = null; store.set('robotNavToken', null); dropLease(); show('pair'); }
  }
}
let pollTimer = null;
function start() { show('main'); clearInterval(pollTimer); poll(); pollTimer = setInterval(() => { if (!document.hidden) poll(); }, 300); }
if (token) start(); else show('pair');
window.addEventListener('resize', render);
