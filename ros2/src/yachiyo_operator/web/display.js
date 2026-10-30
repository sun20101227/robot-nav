// Read-only status board (observer token): the 20-inch screen or any spectator device. Sends nothing but GETs.
import { $, store, api, isToken, stateLabel, stateTone, fmt, chips, replaceChildren, decodeGrid, drawMap } from '/lib.js';

const TOKEN_KEY = 'yachiyoObserver';
let token = store.get(TOKEN_KEY), state = null, map = null, grid = null, mapRevision = null, timer = null;

function show(which) {
  $('signin').classList.toggle('hidden', which !== 'signin');
  $('board').classList.toggle('hidden', which !== 'board');
}

$('token-go').addEventListener('click', () => {
  const value = $('token').value.trim(); $('token').value = '';
  if (!isToken(value)) { $('msg').textContent = '令牌格式不对（应为 64 位十六进制）'; return; }
  token = value; store.set(TOKEN_KEY, token); begin();
});

function render() {
  if (!state) return;
  const nav = state.nav;
  $('mode').textContent = state.mode === 'network-simulation' ? '仿真' : '实车';
  $('owner').textContent = state.lease ? `控制者：${state.lease.owner}` : '无人控制';
  $('state').textContent = stateLabel(nav.state); $('state').className = `state ${stateTone(nav.state)}`;
  $('reason').textContent = nav.reason ?? '';
  replaceChildren($('chips'), chips(nav));
  $('m-speed').textContent = nav.command ? nav.command.linear.toFixed(2) : '—';
  $('m-turn').textContent = nav.command ? nav.command.angular.toFixed(2) : '—';
  $('m-limit').textContent = state.speed ? state.speed.limitMps.toFixed(2) : '—';
  const goal = state.pendingGoal;
  $('goal').classList.toggle('hidden', !goal);
  if (goal) $('goal-at').textContent = fmt.point(goal.target);
  $('target').textContent = nav.target ? `目标 ${fmt.point(nav.target)}` : '未选目标';
  drawMap($('map'), map, grid, nav, goal?.target);
}

async function poll() {
  try {
    state = await api('/api/state', { token });
    if (state.nav.mapRevision !== mapRevision) { map = await api('/api/map', { token }); mapRevision = map.revision; grid = decodeGrid(map); }
    $('link').classList.remove('off');
    render();
  } catch (e) {
    $('link').classList.add('off');
    if (e.status === 401 || e.status === 403) {
      clearInterval(timer); token = null; store.set(TOKEN_KEY, null); show('signin'); $('msg').textContent = '令牌无效';
    } else {
      $('reason').textContent = e.message;
    }
  }
}
function begin() { show('board'); clearInterval(timer); poll(); timer = setInterval(poll, 500); }

matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => { grid = decodeGrid(map); render(); });
window.addEventListener('resize', render);
if (token) begin(); else show('signin');
