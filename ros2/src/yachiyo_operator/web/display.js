import { api, store, drawMap, gridImage, stateText, flagsHtml } from '/common.js';

const $ = id => document.getElementById(id);
let token = store.get('yachiyoObserver'), map = null, image = null, revision = -1, state = null;

$('use').addEventListener('click', () => {
  const value = $('token').value.trim(); $('token').value = '';
  if (!/^[a-f0-9]{64}$/.test(value)) { $('login-error').textContent = '令牌格式不正确'; return; }
  token = value; store.set('yachiyoObserver', token); begin();
});

function render() {
  const nav = state.nav;
  $('state').textContent = stateText(nav.state); $('state').className = `pill big ${nav.state}`;
  $('mode').textContent = state.mode === 'network-simulation' ? '仿真' : '实车';
  $('lease').textContent = state.lease ? `控制者：${state.lease.owner}` : '无人控制';
  $('reason').textContent = nav.reason;
  const flags = flagsHtml(nav); if ($('flags').dataset.html !== flags) { $('flags').dataset.html = flags; $('flags').innerHTML = flags; }
  $('speed').textContent = `速度 ${(nav.command.linear * 100).toFixed(1)} cm/s · 转向 ${nav.command.angular.toFixed(2)} rad/s`;
  $('goal').textContent = state.pendingGoal ? '语音助手提出了目标，等待人工采纳' : '';
  drawMap($('map'), map, image, nav, { pendingGoal: state.pendingGoal?.target });
}
async function poll() {
  try {
    state = await api('/api/state', { token });
    if (!map || state.nav.mapRevision !== revision) { map = await api('/api/map', { token }); revision = map.revision; image = gridImage(map); }
    render();
  } catch (e) {
    if (e.status === 401 || e.status === 403) { store.set('yachiyoObserver', null); token = null; $('board').classList.add('hidden'); $('login').classList.remove('hidden'); $('login-error').textContent = '令牌无效'; }
    else $('reason').textContent = `连接中断：${e.message}`;
  }
}
function begin() { $('login').classList.add('hidden'); $('board').classList.remove('hidden'); poll(); setInterval(poll, 500); }
if (token) begin(); else $('login').classList.remove('hidden');
window.addEventListener('resize', () => state && render());
