// Control page: phone (paired, role "remote") and on-board screen (role "controller").
// Safety rules live in the gateway; this page only asks. It holds the control lease with heartbeats, hands it back
// when hidden, never retries a motion command, and sends an explicit zero when the stick is let go.
import { $, store, api, isToken, stateLabel, stateTone, fmt, chips, replaceChildren, decodeGrid, drawMap } from '/lib.js';

const TOKEN_KEY = 'yachiyoToken';
const PRESETS = [0.10, 0.20, 0.30, 0.50, 1.00, 2.00, 3.50];

let token = store.get(TOKEN_KEY);
let state = null, map = null, grid = null, mapRevision = null, view = null;
let lease = null, seq = 0, queue = Promise.resolve(), beat = null, poller = null;
let flashText = '', flashUntil = 0, sliding = false;
const drive = { vx: 0, w: 0, timer: null };

const holding = () => Boolean(lease && state?.lease?.yours);
const role = () => state?.you?.role;
const round2 = (v) => Math.round(v * 100) / 100;

function flash(text) { flashText = text; flashUntil = Date.now() + 4000; showReason(); }
function showReason() {
  const on = Date.now() < flashUntil;
  $('reason').textContent = on ? flashText : (state?.nav?.reason ?? '');
  $('reason').classList.toggle('flash', on);
}
function show(which) {
  $('signin').classList.toggle('hidden', which !== 'signin');
  $('console').classList.toggle('hidden', which !== 'console');
  $('stopbar').classList.toggle('hidden', which !== 'console');   // lock-stop needs a token: only once signed in
}

// ---------- sign in ----------
$('pair-go').addEventListener('click', async () => {
  const code = $('pair-code').value.trim(), device = $('pair-name').value.trim() || '手机';
  const msg = (t) => { $('pair-msg').textContent = t; };
  if (!/^[0-9]{6}$/.test(code)) return msg('请输入 6 位数字配对码');
  try {
    const { requestId } = await api('/api/pair', { method: 'POST', body: { code, device } });
    msg('已提交，请在车上屏点“允许”…');
    for (let i = 0; i < 110; i++) {
      await new Promise((r) => setTimeout(r, 1000));
      const reply = await api('/api/pair/status', { method: 'POST', body: { requestId } });
      if (reply.status === 'approved') { signIn(reply.token); return; }
      if (reply.status === 'denied') return msg('车上屏拒绝了配对');
    }
    msg('等待超时，请重新配对');
  } catch (e) { msg(e.message); }
});
$('token-go').addEventListener('click', () => {
  const value = $('token').value.trim(); $('token').value = '';
  if (!isToken(value)) { $('pair-msg').textContent = '令牌格式不对（应为 64 位十六进制）'; return; }
  signIn(value);
});
function signIn(value) { token = value; store.set(TOKEN_KEY, token); start(); }
$('signout').addEventListener('click', () => { release(); token = null; store.set(TOKEN_KEY, null); stopPolling(); show('signin'); });

// ---------- control lease and commands ----------
function send(action, args = []) {
  const run = async () => {
    if (!lease) { const e = new Error('请先申请控制'); e.status = 0; throw e; }
    seq += 1;
    const data = await api('/api/control', { method: 'POST', token,
      body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence: seq, action, args } });
    state = data; render();
    return data;
  };
  const p = queue.then(run, run);
  queue = p.catch(() => {});
  return p.catch((e) => {
    flash(e.message);
    if (e.status === 409 && /会话/.test(e.message)) dropLease();
    throw e;
  });
}
const act = (action, args) => send(action, args).catch(() => {});

async function acquire() {
  try {
    const data = await api('/api/lease', { method: 'POST', token, body: { owner: role() === 'remote' ? '手机' : '车上屏' } });
    lease = data; seq = 0;
    clearInterval(beat);
    // Holding the stick renews the lease itself (manualDrive), so the heartbeat pauses meanwhile.
    beat = setInterval(() => { if (lease && !document.hidden && !drive.timer) act('heartbeat'); },
      Math.max(100, Math.floor(data.ttlMs / 3.3)));
    await poll();
  } catch (e) { flash(e.message); }
}
function release() {
  if (!lease) return;
  seq += 1;
  api('/api/control', { method: 'POST', token, keepalive: true,
    body: { bootId: lease.bootId, leaseId: lease.leaseId, sequence: seq, action: 'release', args: [] } }).catch(() => {});
  dropLease();
}
function dropLease() { lease = null; clearInterval(beat); beat = null; stopDrive(false); render(); }

$('acquire').addEventListener('click', acquire);
$('release').addEventListener('click', release);
$('clear').addEventListener('click', () => act('clearFaults'));
$('pause').addEventListener('click', () => act('pause'));
$('goal-take').addEventListener('click', () => state?.pendingGoal && act('acceptGoal', [state.pendingGoal.id]));
$('car-start').addEventListener('click', () => act('pressStart'));
$('manual-on').addEventListener('click', () => act('startManual'));
$('pair-open').addEventListener('click', () => act('openPairing'));
$('sim-press').addEventListener('click', () =>
  api('/api/sim', { method: 'POST', token, body: { name: 'pressStart' } }).then((d) => { state = d; render(); }, (e) => flash(e.message)));
$('pair-requests').addEventListener('click', (e) => { const b = e.target.closest('button[data-act]'); if (b) act(b.dataset.act, [b.dataset.id]); });
$('devices').addEventListener('click', (e) => { const b = e.target.closest('button[data-dev]'); if (b) act('revokeDevice', [b.dataset.dev]); });

// Leaving the page (screen off, app switch) hands control back; the car locks when the lease lapses anyway.
document.addEventListener('visibilitychange', () => { if (document.hidden) release(); });
window.addEventListener('pagehide', release);

// Lock-stop needs no lease and is never rate limited.
$('stop').addEventListener('click', async () => {
  try { state = await api('/api/stop', { method: 'POST', token, body: {} }); dropLease(); flash('已锁停（软件锁停，不是实体急停）'); }
  catch (e) { flash(`锁停请求失败：${e.message}。请关闭 EP 电源！`); }
});

// ---------- confirm dialog ----------
function confirmBox(title, text, yes) {
  return new Promise((resolve) => {
    const d = $('confirm');
    $('confirm-title').textContent = title; $('confirm-text').textContent = text; $('confirm-yes').textContent = yes;
    const done = (ok) => { d.close(); $('confirm-yes').onclick = null; $('confirm-no').onclick = null; resolve(ok); };
    $('confirm-yes').onclick = () => done(true);
    $('confirm-no').onclick = () => done(false);
    d.oncancel = (e) => { e.preventDefault(); done(false); };
    d.showModal();
  });
}

// ---------- speed ----------
async function setSpeed(v) {
  const s = state?.speed;
  if (!s || !holding()) { flash('请先申请控制'); render(); return; }
  v = round2(Math.min(s.ceilingMps, Math.max(s.minMps, v)));
  if (v > s.confirmAboveMps) {
    const ok = await confirmBox(`速度上限调到 ${fmt.speed(v)}？`,
      '速度越高，停下需要的距离越长；现在没有物理急停。请确认周围没有人、随时能按锁停或关掉 EP 电源。', '确认提速');
    if (!ok) { render(); return; }
    await act('setSpeed', [v, 'high-speed-confirmed']);
  } else {
    await act('setSpeed', [v]);
  }
}
$('presets').addEventListener('click', (e) => { const b = e.target.closest('button[data-v]'); if (b) setSpeed(Number(b.dataset.v)); });
$('speed-slider').addEventListener('input', (e) => { sliding = true; $('speed-now').textContent = fmt.speed(Number(e.target.value)); });
$('speed-slider').addEventListener('change', (e) => { sliding = false; setSpeed(Number(e.target.value)); });

// ---------- map ----------
$('map').addEventListener('click', (e) => {
  if (!view) return;
  if (!holding()) { flash('先申请控制，再点地图选目标'); return; }
  const r = e.currentTarget.getBoundingClientRect();
  const [x, y] = view.toWorld(e.clientX - r.left, e.clientY - r.top);
  act('selectTarget', [[round2(x), round2(y)]]);
});

// ---------- slide to start ----------
(function slide() {
  const track = $('slide'), knob = track.querySelector('.knob');
  let dragging = false, startX = 0, offset = 0;
  const max = () => track.clientWidth - knob.clientWidth - 8;
  const set = (x) => { offset = Math.max(0, Math.min(max(), x)); knob.style.left = `${4 + offset}px`; track.setAttribute('aria-valuenow', String(Math.round(offset / max() * 100))); };
  const fire = () => act('start', role() === 'remote' ? ['slide-confirmed'] : []);
  track.addEventListener('pointerdown', (e) => {
    if (track.classList.contains('disabled')) { flash(holding() ? '先在地图上选目标' : '请先申请控制'); return; }
    dragging = true; startX = e.clientX - offset; track.setPointerCapture(e.pointerId);
  });
  track.addEventListener('pointermove', (e) => { if (dragging) set(e.clientX - startX); });
  const end = () => { if (!dragging) return; dragging = false; if (offset >= max() - 4) fire(); set(0); };
  track.addEventListener('pointerup', end);
  track.addEventListener('pointercancel', end);
  track.addEventListener('keydown', (e) => { if ((e.key === 'Enter' || e.key === ' ') && !track.classList.contains('disabled')) { e.preventDefault(); fire(); } });
})();

// ---------- manual drive: hold to move, release stops ----------
const canDrive = () => holding() && Boolean(state?.nav?.manual);
function pushDrive() { send('manualDrive', [drive.vx, drive.w]).catch(() => stopDrive(false)); }
function stopDrive(sendZero) {
  if (drive.timer) { clearInterval(drive.timer); drive.timer = null; }
  drive.vx = 0; drive.w = 0;
  const s = $('joy').querySelector('.stick'); s.style.left = '64px'; s.style.top = '64px';
  if (sendZero) pushDrive();                       // explicit zero: do not wait for the 0.3 s timeout
}
(function joystick() {
  const pad = $('joy'), stick = pad.querySelector('.stick');
  let active = false;
  const update = (e) => {
    const r = pad.getBoundingClientRect(), lim = r.width / 2 - 36;
    let dx = e.clientX - r.left - r.width / 2, dy = e.clientY - r.top - r.height / 2;
    const d = Math.hypot(dx, dy);
    if (d > lim) { dx *= lim / d; dy *= lim / d; }
    stick.style.left = `${64 + dx}px`; stick.style.top = `${64 + dy}px`;
    const s = state?.speed;
    drive.vx = round2((-dy / lim) * (s?.limitMps ?? 0.1));            // up = forward
    drive.w = round2((-dx / lim) * (s?.teleopRadps ?? 0.3));           // left = turn left
  };
  pad.addEventListener('pointerdown', (e) => {
    if (!canDrive()) { flash(holding() ? '先点“进入手动遥控”，再在车上屏按启动' : '请先申请控制'); return; }
    active = true; pad.setPointerCapture(e.pointerId); update(e);
    if (!drive.timer) { pushDrive(); drive.timer = setInterval(pushDrive, 100); }
  });
  pad.addEventListener('pointermove', (e) => { if (active) update(e); });
  const end = () => { if (!active) return; active = false; stopDrive(true); };
  pad.addEventListener('pointerup', end);
  pad.addEventListener('pointercancel', end);
})();

// ---------- tabs ----------
document.querySelector('.tabs').addEventListener('click', (e) => {
  const b = e.target.closest('button[data-tab]'); if (!b) return;
  document.querySelectorAll('.tabs button').forEach((t) => t.setAttribute('aria-selected', String(t === b)));
  document.querySelectorAll('.tabpanel').forEach((p) => p.classList.toggle('hidden', p.id !== `tab-${b.dataset.tab}`));
  render();
});

// ---------- rendering ----------
function button(text, attrs, cls = '') {
  const b = document.createElement('button'); b.type = 'button'; b.textContent = text; if (cls) b.className = cls;
  Object.entries(attrs).forEach(([k, v]) => { b.dataset[k] = v; });
  b.disabled = !holding();
  return b;
}
function item(label, ...buttons) {
  const row = document.createElement('div'); row.className = 'item';
  const span = document.createElement('span'); span.textContent = label;
  const box = document.createElement('span'); box.className = 'row'; box.append(...buttons);
  row.append(span, box); return row;
}

function render() {
  if (!state) return;
  const nav = state.nav, mine = holding(), speed = state.speed, controller = role() === 'controller';
  $('mode').textContent = state.mode === 'network-simulation' ? '仿真' : '实车';
  $('state').textContent = stateLabel(nav.state); $('state').className = `state ${stateTone(nav.state)}`;
  $('owner').textContent = state.lease ? `控制者：${state.lease.owner}${state.lease.yours ? '（本机）' : ''}` : '无人控制';
  showReason();
  replaceChildren($('chips'), chips(nav));
  $('m-speed').textContent = nav.command ? nav.command.linear.toFixed(2) : '—';
  $('m-turn').textContent = nav.command ? nav.command.angular.toFixed(2) : '—';
  $('m-limit').textContent = speed ? speed.limitMps.toFixed(2) : '—';

  $('acquire').disabled = Boolean(state.lease);
  $('release').disabled = !mine;
  $('clear').disabled = !mine;

  if (speed) {
    if (!sliding) $('speed-now').textContent = fmt.speed(speed.limitMps);
    $('speed-range').textContent = `${speed.minMps.toFixed(2)}–${speed.ceilingMps.toFixed(2)} m/s，默认 ${speed.defaultMps.toFixed(2)}`;
    const presets = PRESETS.filter((v) => v <= speed.ceilingMps + 1e-9)
      .map((v) => button(v.toFixed(2), { v: String(v) }, `${Math.abs(v - speed.limitMps) < 1e-6 ? 'on' : ''} ${v > speed.confirmAboveMps ? 'fast' : ''}`.trim()));
    replaceChildren($('presets'), presets);
    $('presets').querySelectorAll('button').forEach((b) => { b.disabled = !mine; });
    const sl = $('speed-slider');
    sl.min = String(speed.minMps); sl.max = String(speed.ceilingMps); sl.disabled = !mine;
    if (!sliding) sl.value = String(speed.limitMps);
  }

  const goal = state.pendingGoal;
  $('goal').classList.toggle('hidden', !goal);
  if (goal) { $('goal-at').textContent = fmt.point(goal.target); $('goal-left').textContent = String(Math.ceil(goal.remainingMs / 1000)); $('goal-take').disabled = !mine; }
  $('target').textContent = nav.target ? `目标 ${fmt.point(nav.target)}` : (mine ? '点地图选目标' : '持有控制后点地图选目标');
  $('slide').classList.toggle('disabled', !mine || !nav.target || nav.state === 'NAVIGATING');
  const armed = nav.mcuState === 'ARMED';
  $('armed').classList.toggle('hidden', !armed);
  $('car-start').classList.toggle('hidden', !controller);
  $('car-start').disabled = !(mine && armed);
  $('pause').disabled = !mine;

  $('manual-on').disabled = !mine;
  $('joy').classList.toggle('disabled', !canDrive());
  if (speed) $('joy-limit').textContent = `摇杆推满：${fmt.speed(speed.limitMps)}，转向 ${speed.teleopRadps.toFixed(2)} rad/s`;

  $('tools-tab').classList.toggle('hidden', !controller);
  if (controller) {
    $('pair-show').textContent = state.pairing?.code || '——';
    $('pair-open').disabled = !mine;
    replaceChildren($('pair-requests'), (state.pairing?.requests || []).map((r) =>
      item(`${r.device} 请求配对`, button('允许', { act: 'approvePairing', id: r.id }, 'primary'), button('拒绝', { act: 'denyPairing', id: r.id }))));
    const devs = (state.devices || []).map((d) => item(`${d.name}`, button('撤销', { dev: d.id })));
    if (devs.length) replaceChildren($('devices'), devs);
    else { const p = document.createElement('p'); p.className = 'muted small'; p.textContent = '暂无'; replaceChildren($('devices'), [p]); }
    $('sim').classList.toggle('hidden', state.mode !== 'network-simulation');
    document.querySelectorAll('#pair-requests button, #devices button').forEach((b) => { b.disabled = !mine; });
  }
  if (!$('tab-nav').classList.contains('hidden')) view = drawMap($('map'), map, grid, nav, goal?.target);
}

// ---------- polling ----------
async function loadMap() {
  if (state && state.nav.mapRevision === mapRevision) return;
  map = await api('/api/map', { token }); mapRevision = map.revision; grid = decodeGrid(map);
}
async function poll() {
  if (!token) return;
  try {
    state = await api('/api/state', { token });
    if (lease && !state.lease?.yours) dropLease();
    await loadMap();
    $('link').classList.remove('off');
    render();
  } catch (e) {
    $('link').classList.add('off');
    if (e.status === 401) { token = null; store.set(TOKEN_KEY, null); dropLease(); stopPolling(); show('signin'); $('pair-msg').textContent = '登录已失效，请重新配对'; }
    else flash(e.message);
  }
}
function stopPolling() { clearInterval(poller); poller = null; }
function start() { show('console'); stopPolling(); poll(); poller = setInterval(() => { if (!document.hidden) poll(); }, 400); }

matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { grid = decodeGrid(map); render(); });
window.addEventListener('resize', render);
if (token) start(); else show('signin');
