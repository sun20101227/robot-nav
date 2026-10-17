import { api, store, drawMap, stateText, flagsHtml } from '/remote/common.js';

const $ = id => document.getElementById(id);
let token = store.get('robotNavObserver'), map = null, revision = -1, state = null;

$('use').addEventListener('click', () => {
  const value = $('token').value.trim(); $('token').value = '';
  if (!/^[a-f0-9]{64}$/.test(value)) { $('login-error').textContent = '令牌格式不正确'; return; }
  token = value; store.set('robotNavObserver', token); begin();
});

function render() {
  const nav = state.nav;
  $('state').textContent = stateText(nav.state); $('state').className = `pill big ${nav.state}`;
  $('mode').textContent = state.mode === 'network-simulation' ? '网络仿真' : '实车';
  $('lease').textContent = state.lease ? `控制者：${state.lease.owner}` : '无人控制';
  $('reason').textContent = nav.reason;
  const flags = flagsHtml(nav.mcu); if ($('flags').dataset.html !== flags) { $('flags').dataset.html = flags; $('flags').innerHTML = flags; }
  const planar = Math.hypot(nav.command.linear, nav.command.lateral ?? 0);
  $('speed').textContent = `速度 ${(planar * 100).toFixed(1)} cm/s · 转向 ${(nav.command.angular).toFixed(2)} rad/s`;
  $('clearance').textContent = nav.minClearanceM == null ? '' : `最近净距 ${nav.minClearanceM.toFixed(2)} m`;
  $('goal').textContent = state.pendingGoal ? '语音助手提出了目标，等待人工采纳' : '';
  if (map) drawMap($('map'), map, nav, { pendingGoal: state.pendingGoal?.target });
}
async function poll() {
  try {
    state = await api('/api/state', { token });
    if (!map || state.mapRevision !== revision) { map = await api('/api/map', { token }); revision = map.revision; }
    render();
  } catch (e) {
    if (e.status === 401 || e.status === 403) { store.set('robotNavObserver', null); token = null; $('board').classList.add('hidden'); $('login').classList.remove('hidden'); $('login-error').textContent = '令牌无效'; }
    else $('reason').textContent = `连接中断：${e.message}`;
  }
}
function begin() { $('login').classList.add('hidden'); $('board').classList.remove('hidden'); poll(); setInterval(poll, 500); }
if (token) begin(); else $('login').classList.remove('hidden');
window.addEventListener('resize', () => state && render());
