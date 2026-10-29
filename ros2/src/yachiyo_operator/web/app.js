import { api, store, drawMap, gridImage, stateText, flagsHtml, escapeHtml } from '/common.js';

const $ = id => document.getElementById(id);
let token = store.get('yachiyoToken');
let state = null, map = null, image = null, mapRevision = -1, transform = null;
let lease = null, sequence = 0, queue = Promise.resolve(), heartbeat = null;
let manualTimer = null;
let pollFails = 0;
// Skid-steer: the stick's vertical axis is forward speed, the horizontal axis is turning. No lateral motion.
const drive = { vx: 0, vy: 0, w: 0, active: false };

// Only touch the DOM when content changes, so buttons stay tappable between polls.
function setHtml(el, html) { if (el.dataset.html !== html) { el.dataset.html = html; el.innerHTML = html; } }
function show(view) { $('pair').classList.toggle('hidden', view !== 'pair'); $('main').classList.toggle('hidden', view !== 'main'); }
function message(text) { $('reason').textContent = text; }
// A refusal (e.g. a target too close to an obstacle) stays readable for 4 s instead of being replaced by the next poll.
let notice = '', noticeUntil = 0;
function flash(text) { notice = text; noticeUntil = Date.now() + 4000; message(text); }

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
$('forget').addEventListener('click', () => { release(); token = null; store.set('yachiyoToken', null); show('pair'); });

// ---------- control lease ----------
function send(action, args = []) {
  const run = async () => {
    if (!lease) throw new Error('请先申请控制');
    sequence += 1;
    const data = await api('/api/control', { method: 'POST', token, body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence, action, args } });
    state = data; render(); return data;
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
    // While the stick is held, manualDrive renews the lease itself.
    heartbeat = setInterval(() => { if (lease && !document.hidden && !manualTimer) send('heartbeat').catch(() => {}); }, Math.max(100, Math.floor(data.ttlMs / 3.3)));
    render();
  } catch (e) { flash(e.message); }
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
  try { state = await api('/api/stop', { method: 'POST', token, body: {} }); dropLease(); render(); } catch (e) { flash(e.message); }
});
$('clear').addEventListener('click', () => send('clearFaults').catch(() => {}));
$('pause').addEventListener('click', () => send('pause').catch(() => {}));
$('goal-accept').addEventListener('click', () => state?.pendingGoal && send('acceptGoal', [state.pendingGoal.id]).catch(() => {}));
$('car-start').addEventListener('click', () => send('pressStart').catch(() => {}));
$('sim-press').addEventListener('click', () => api('/api/sim', { method: 'POST', token, body: { name: 'pressStart' } }).then(d => { state = d; render(); }, e => flash(e.message)));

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
    if (offset >= max() - 4) send('start', state?.you?.role === 'remote' ? ['slide-confirmed'] : []).catch(() => {});
    set(0);
  };
  track.addEventListener('pointerup', end); track.addEventListener('pointercancel', end);
})();

// ---------- map ----------
// 重定位：只在地图模式下用，点一下把 AMCL 的初始位姿放到那里（朝向沿用当前位姿）。
let relocMode = false;
$('reloc').addEventListener('click', () => {
  relocMode = !relocMode;
  $('reloc').classList.toggle('primary', relocMode);
  $('target-text').textContent = relocMode ? '点地图设置初始位姿' : '点地图选目标';
});
$('map').addEventListener('click', e => {
  if (!transform || !lease) return;
  const rect = e.currentTarget.getBoundingClientRect();
  const [x, y] = transform.toWorld(e.clientX - rect.left, e.clientY - rect.top);
  const rx = Math.round(x * 100) / 100, ry = Math.round(y * 100) / 100;
  if (relocMode) {
    const yaw = Math.round((state?.pose?.yaw ?? 0) * 1000) / 1000;
    send('setInitialPose', [rx, ry, yaw]).then(() => {
      relocMode = false; $('reloc').classList.remove('primary');
    }).catch(() => {});
    return;
  }
  send('selectTarget', [[rx, ry]]).catch(() => {});
});

// ---------- manual drive (hold to move, release stops; the server clamps to 0.10 m/s and 0.28 rad/s) ----------
// Drop stale 10 Hz ticks instead of queueing them: on a slow link the queue would keep driving after release.
// A zero command is never dropped.
let driveInFlight = false;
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
  if (!drive.active && manualTimer) { clearInterval(manualTimer); manualTimer = null; pushDrive(); } // explicit zero on release
}
function centreStick() { const s = $('joy').querySelector('.stick'); s.style.left = '58px'; s.style.top = '58px'; }
function stopManual() { clearInterval(manualTimer); manualTimer = null; Object.assign(drive, { vx: 0, vy: 0, w: 0, active: false }); centreStick(); }
$('manual-start').addEventListener('click', () => send('startManual').catch(() => {}));
$('jump-manual').addEventListener('click', () => $('manual').scrollIntoView({ behavior: 'smooth', block: 'start' }));
$('quick-start').addEventListener('click', async () => {
  // clear -> arm only. Starting stays a physical act: slide, then the button on the car.
  try {
    await send('clearFaults');
    await new Promise(r => setTimeout(r, 1500));
    await send('startManual');
    message('已清锁并布防；请在车上屏按启动');
  } catch (e) { /* send() shows the refusal */ }
});
const canDrive = () => Boolean(lease && state?.nav?.manual);
(function joystick() {
  const pad = $('joy'), stick = pad.querySelector('.stick');
  const update = e => {
    const r = pad.getBoundingClientRect(), cx = r.width / 2, cy = r.height / 2;
    let dx = e.clientX - r.left - cx, dy = e.clientY - r.top - cy; const d = Math.hypot(dx, dy), lim = 58;
    if (d > lim) { dx *= lim / d; dy *= lim / d; }
    stick.style.left = `${58 + dx}px`; stick.style.top = `${58 + dy}px`;
    let nx = -dy / lim, ny = -dx / lim;              // up = forward, left = strafe left (mecanum)
    if (Math.hypot(nx, ny) < 0.12) { nx = 0; ny = 0; }  // dead zone: no creep from a resting thumb
    drive.vx = Math.round(nx * 100) / 1000;          // max 0.10 m/s
    drive.vy = Math.round(ny * 100) / 1000;
    drive.w = 0;
  };
  const end = () => { drive.active = false; drive.vx = 0; drive.vy = 0; drive.w = 0; centreStick(); syncDrive(); };
  pad.addEventListener('pointerdown', e => { if (!canDrive()) return; pad.setPointerCapture(e.pointerId); update(e); drive.active = true; syncDrive(); });
  pad.addEventListener('pointermove', e => { if (drive.active) update(e); });
  pad.addEventListener('pointerup', end); pad.addEventListener('pointercancel', end);
})();

// Hold-to-turn buttons: pure rotation, the stick is zeroed while one is held.
(function turnButtons() {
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
})();

// ---------- on-board screen tools ----------
$('pair-open').addEventListener('click', () => send('openPairing').catch(() => {}));
$('pair-requests').addEventListener('click', e => { const b = e.target.closest('button[data-act]'); if (b) send(b.dataset.act, [b.dataset.id]).catch(() => {}); });
$('devices').addEventListener('click', e => { const b = e.target.closest('button[data-dev]'); if (b) send('revokeDevice', [b.dataset.dev]).catch(() => {}); });

// ---------- rendering ----------
function render() {
  if (!state) return;
  const nav = state.nav, holding = Boolean(lease && state.lease?.yours);
  $('mode').textContent = state.mode === 'network-simulation' ? '· 仿真' : '· 实车';
  $('state').textContent = stateText(nav.state); $('state').className = `pill ${nav.state}`;
  $('lease').textContent = state.lease ? `控制者：${state.lease.owner}${holding ? '（本机）' : ''}` : '无人控制';
  message(Date.now() < noticeUntil ? notice : nav.reason);
  setHtml($('flags'), flagsHtml(nav));
  $('press').classList.toggle('hidden', !(nav.startPending && nav.mcuState === 'ARMED'));
  $('acquire').disabled = Boolean(state.lease); $('release').disabled = !holding;
  for (const id of ['clear', 'pause', 'manual-start']) $(id).disabled = !holding;
  $('slide').classList.toggle('disabled', !holding || !nav.target || nav.state === 'NAVIGATING');
  $('target-text').textContent = relocMode ? '点地图设置初始位姿'
    : (nav.target ? `目标 (${nav.target[0].toFixed(2)}, ${nav.target[1].toFixed(2)})` : '点地图选目标');
  const mcu = nav.mcu || {};
  if ($('bat')) $('bat').textContent = mcu.batteryPercent ? `${mcu.batteryPercent}%` : '—';
  if ($('pose')) $('pose').textContent = nav.pose ? `x ${nav.pose.x.toFixed(2)}  y ${nav.pose.y.toFixed(2)}` : '—';
  if ($('yaw')) $('yaw').textContent = nav.pose ? `${(nav.pose.yaw * 180 / Math.PI).toFixed(0)}°` : '—';
  if ($('manual-state')) {
    const live = drive.active
      ? `前 ${drive.vx.toFixed(2)}  横 ${drive.vy.toFixed(2)}  转 ${drive.w.toFixed(2)}`
      : (nav.mcuState === 'RUNNING' ? '底盘可动' : (nav.mcuText || '底盘未启动'));
    $('manual-state').textContent = live;
  }
  $('joy').classList.toggle('disabled', !canDrive());
  const goal = state.pendingGoal;
  $('goal').classList.toggle('hidden', !goal);
  if (goal) { $('goal-text').textContent = `(${goal.target[0].toFixed(2)}, ${goal.target[1].toFixed(2)})，剩余 ${Math.ceil(goal.remainingMs / 1000)} 秒`; $('goal-accept').disabled = !holding; }
  const controller = state.you?.role === 'controller';
  $('controller-tools').classList.toggle('hidden', !controller);
  $('car-start').classList.toggle('hidden', !controller);
  $('car-start').disabled = !(holding && nav.mcuState === 'ARMED');
  $('sim-tools').classList.toggle('hidden', !(controller && state.mode === 'network-simulation'));
  if (controller) {
    $('pair-code-show').textContent = state.pairing?.code || '';
    $('pair-open').disabled = !holding;
    setHtml($('pair-requests'), (state.pairing?.requests || []).map(r => `<div><span>${escapeHtml(r.device)} 请求配对</span><span><button data-act="approvePairing" data-id="${escapeHtml(r.id)}" class="primary" type="button" ${holding ? '' : 'disabled'}>允许</button> <button data-act="denyPairing" data-id="${escapeHtml(r.id)}" type="button" ${holding ? '' : 'disabled'}>拒绝</button></span></div>`).join(''));
    setHtml($('devices'), (state.devices || []).map(d => `<div><span>已配对：${escapeHtml(d.name)}</span><button data-dev="${escapeHtml(d.id)}" type="button" ${holding ? '' : 'disabled'}>撤销</button></div>`).join(''));
  }
  transform = drawMap($('map'), map, image, nav, { pendingGoal: goal?.target });
}

async function loadMap() {
  if (map && state && state.nav.mapRevision === mapRevision) return;
  map = await api('/api/map', { token }); mapRevision = map.revision; image = gridImage(map);
}
async function poll() {
  if (!token) return;
  try {
    state = await api('/api/state', { token });
    pollFails = 0;
    if (lease && !state.lease?.yours) dropLease();
    await loadMap(); render();
  } catch (e) {
    if (e.status === 401) { token = null; store.set('yachiyoToken', null); dropLease(); show('pair'); }
    else {
      pollFails += 1;
      message(pollFails >= 3 ? '与小车失去连接，正在重试…' : e.message);
    }
  }
}
let pollTimer = null;
function start() { show('main'); clearInterval(pollTimer); poll(); pollTimer = setInterval(() => { if (!document.hidden) poll(); }, 400); }
if (token) start(); else show('pair');
window.addEventListener('resize', render);
