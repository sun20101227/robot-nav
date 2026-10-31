import { createRobotMap } from '/map.js';
import { api, store, stateText, stateClass, flagsHtml, initTheme, setText,
  STALE_FLAGS, mapSourceInfo, distanceToTarget } from '/common.js';

const $ = id => document.getElementById(id);
initTheme();

let token = store.get('yachiyoObserver');
let map = null, mapRevision = -1, state = null, offline = false, lastOk = 0;
let robotMap = null;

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

function clock() {
  const el = $('clock');
  if (!el) return;
  el.textContent = new Date().toLocaleTimeString('zh-CN', { hour12: false });
}

function ensureMap() {
  if (!robotMap) robotMap = createRobotMap('map');
}

$('use').addEventListener('click', () => {
  const value = $('token').value.trim(); $('token').value = '';
  if (!/^[a-f0-9]{64}$/.test(value)) { $('login-error').textContent = '令牌格式不正确'; return; }
  token = value; store.set('yachiyoObserver', token); $('login-error').textContent = ''; begin();
});
$('token').addEventListener('keydown', e => { if (e.key === 'Enter') $('use').click(); });

function render() {
  if (!state) return;
  const nav = state.nav;
  const shown = offline ? 'OFFLINE' : nav.state;
  setText($('state'), offline ? '离线' : stateText(nav.state));
  $('state').className = `badge rounded-pill fs-5 px-3 py-2 ${stateClass(shown)}`;
  setText($('mode'), state.mode === 'network-simulation' ? '仿真' : '实车');
  const leaseSeconds = state.lease ? Math.max(0, Number(state.lease.remainingMs) || 0) / 1000 : 0;
  setText($('lease'), state.lease ? `控制者：${state.lease.owner} · 租约 ${leaseSeconds.toFixed(1)} s` : '无人控制');
  setText($('reason'), offline ? '连接中断 · 显示最后一次数据' : (nav.reason || ''));
  $('map-stale').classList.toggle('hidden', !offline);
  $('board').classList.toggle('stale', offline);
  const hasGrid = Boolean(map && map.cells && map.width && map.height);
  $('map-empty').classList.toggle('hidden', hasGrid);
  const source = mapSourceInfo(map?.source);
  $('map-source').className = `badge rounded-pill ${source.cls}`;
  setText($('map-source'), source.text);
  setText($('updated'), offline ? '数据已过期'
    : (lastOk ? `数据更新：${new Date(lastOk).toLocaleTimeString('zh-CN', { hour12: false })}` : '数据更新：—'));

  const flags = offline ? STALE_FLAGS : flagsHtml(nav);
  if ($('flags').dataset.html !== flags) { $('flags').dataset.html = flags; $('flags').innerHTML = flags; }

  const mcu = nav.mcu || {};
  const pct = Number.parseInt(mcu.batteryPercent, 10);
  setText($('bat'), Number.isFinite(pct) ? `${pct}%` : '—');
  $('bat').classList.toggle('text-danger', Number.isFinite(pct) && pct <= 15);
  $('bat').classList.toggle('text-warning', Number.isFinite(pct) && pct > 15 && pct <= 30);
  if ($('bat-fill')) {
    $('bat-fill').style.width = Number.isFinite(pct) ? `${Math.max(0, Math.min(100, pct))}%` : '0%';
    $('bat-fill').className = `progress-bar ${!Number.isFinite(pct) || pct <= 15 ? 'bg-danger' : pct <= 30 ? 'bg-warning' : 'bg-success'}`;
  }
  setText($('pose'), nav.pose ? `${nav.pose.x.toFixed(2)}, ${nav.pose.y.toFixed(2)}` : '—');
  setText($('yaw'), nav.pose ? `${(nav.pose.yaw * 180 / Math.PI).toFixed(0)}°` : '—');
  const command = nav.command || { linear: 0, angular: 0 };
  setText($('speed'), `${(command.linear * 100).toFixed(1)} cm/s · ${command.angular.toFixed(2)} rad/s`);
  const target = nav.target;
  const distance = distanceToTarget(nav);
  const goalText = offline ? '—' : (target
    ? `(${target[0].toFixed(2)}, ${target[1].toFixed(2)})${distance != null ? ` · 距 ${distance.toFixed(2)} m` : ''}`
    : (state.pendingGoal ? '等待人工采纳' : '—'));
  setText($('goal'), goalText);

  robotMap?.update(map, nav, offline ? null : state.pendingGoal);
}

async function poll() {
  if (!token) return;
  try {
    state = await api('/api/state', { token });
    offline = false;
    lastOk = Date.now();
    setConn('online', '在线');
    if (!map || state.nav.mapRevision !== mapRevision) {
      map = await api('/api/map', { token });
      mapRevision = map.revision;
    }
    render();
  } catch (e) {
    if (e.status === 401 || e.status === 403) {
      offline = false;
      store.set('yachiyoObserver', null); token = null;
      $('board').classList.add('hidden'); $('login').classList.remove('hidden');
      $('login-error').textContent = '令牌无效或已过期';
      setConn('idle', '未登录');
      window.scrollTo(0, 0);
    } else {
      offline = true;
      setConn('offline', '离线');
      if (state) render();
      else {
        setText($('state'), '离线');
        $('state').className = 'badge rounded-pill fs-5 px-3 py-2 bg-secondary-subtle text-secondary-emphasis';
        setText($('reason'), '连接中断 · 显示最后一次数据');
        $('map-stale').classList.remove('hidden');
      }
    }
  }
}

function begin() {
  offline = false;
  $('login').classList.add('hidden');
  $('board').classList.remove('hidden');
  window.scrollTo(0, 0);
  requestAnimationFrame(() => { ensureMap(); robotMap?.invalidate(); });
  clock();
  poll();
  setInterval(poll, 500);
}
clock();
setInterval(clock, 1000);
if (token) begin(); else { $('login').classList.remove('hidden'); setConn('idle', '未登录'); }
window.addEventListener('resize', () => { robotMap?.invalidate(); state && render(); });
window.addEventListener('themechange', () => { robotMap?.refreshTheme(); state && render(); });
