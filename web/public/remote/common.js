// Shared client helpers for the control page and the read-only display. No third-party code.
export const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) { try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* private mode */ } },
};

export async function api(path, { method = 'GET', body, token, keepalive = false } = {}) {
  const headers = { Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (method !== 'GET') { headers['Content-Type'] = 'application/json'; headers['X-Robot-Request'] = '1'; }
  const response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), cache: 'no-store', keepalive, credentials: 'omit' });
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) { const error = new Error(data?.error || `请求失败 ${response.status}`); error.status = response.status; throw error; }
  return data;
}

const STATE_TEXT = { IDLE: '待命', PLANNING: '规划中', READY: '路径就绪', STARTING: '正在启动', RUNNING: '运行中', PAUSED: '已暂停', ARRIVED: '已到达', LOCKED: '锁停' };
export const stateText = (s) => STATE_TEXT[s] || s;

/** Draws map, path, footprint, target, pending goal and obstacle points; returns world<->canvas transforms. */
export function drawMap(canvas, map, nav, extra = {}) {
  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600;
  const xs = map.boundary.map(p => p[0]), ys = map.boundary.map(p => p[1]);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const pad = 12, scale = (width - 2 * pad) / (maxX - minX);
  const height = Math.round((maxY - minY) * scale + 2 * pad);
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr); canvas.style.height = `${height}px`;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const tx = x => pad + (x - minX) * scale, ty = y => height - pad - (y - minY) * scale;
  const css = getComputedStyle(document.documentElement);
  const color = name => css.getPropertyValue(name).trim();
  ctx.clearRect(0, 0, width, height);
  const poly = (pts, fill, stroke) => {
    ctx.beginPath(); pts.forEach((p, i) => i ? ctx.lineTo(tx(p[0]), ty(p[1])) : ctx.moveTo(tx(p[0]), ty(p[1]))); ctx.closePath();
    if (fill) { ctx.fillStyle = fill; ctx.fill(); } if (stroke) { ctx.strokeStyle = stroke; ctx.lineWidth = 1.5; ctx.stroke(); }
  };
  poly(map.boundary, color('--panel'), color('--muted'));
  map.obstacles.forEach(o => poly(o, color('--muted'), null));
  ctx.fillStyle = color('--warn');
  map.tags.forEach(t => ctx.fillRect(tx(t.position[0]) - 2, ty(t.position[1]) - 2, 4, 4));
  if (nav?.path?.length > 1) {
    ctx.beginPath(); nav.path.forEach((p, i) => i ? ctx.lineTo(tx(p[0]), ty(p[1])) : ctx.moveTo(tx(p[0]), ty(p[1])));
    ctx.strokeStyle = color('--accent'); ctx.lineWidth = 2.5; ctx.stroke();
  }
  const mark = (p, c, r = 6) => { ctx.beginPath(); ctx.arc(tx(p[0]), ty(p[1]), r, 0, 2 * Math.PI); ctx.fillStyle = c; ctx.fill(); };
  if (nav?.target) mark(nav.target, color('--ok'));
  if (extra.pendingGoal) mark(extra.pendingGoal, color('--warn'), 8);
  (nav?.blockingPoints || []).forEach(p => mark(p, color('--danger'), 3));
  if (nav?.followTarget) mark(nav.followTarget, color('--accent'), 7);
  if (extra.draft) { poly(extra.draft, 'rgba(178,58,58,.25)', color('--danger')); }
  if (nav?.pose) {
    const { x, y, yaw } = nav.pose, r = map.robot;
    const body = [[-r.axleFromRearM, -r.widthM / 2], [r.lengthM - r.axleFromRearM, -r.widthM / 2], [r.lengthM - r.axleFromRearM, r.widthM / 2], [-r.axleFromRearM, r.widthM / 2]]
      .map(([bx, by]) => [x + Math.cos(yaw) * bx - Math.sin(yaw) * by, y + Math.sin(yaw) * bx + Math.cos(yaw) * by]);
    poly(body, 'rgba(15,110,122,.35)', color('--accent'));
    const nose = [x + Math.cos(yaw) * (r.lengthM - r.axleFromRearM), y + Math.sin(yaw) * (r.lengthM - r.axleFromRearM)];
    ctx.beginPath(); ctx.moveTo(tx(x), ty(y)); ctx.lineTo(tx(nose[0]), ty(nose[1])); ctx.strokeStyle = color('--ink'); ctx.lineWidth = 2; ctx.stroke();
  }
  return { toWorld: (cx, cy) => [minX + (cx - pad) / scale, minY + (height - pad - cy) / scale] };
}

export function flagsHtml(mcu) {
  if (!mcu) return '';
  const item = (ok, good, bad) => `<span class="${ok ? 'good' : 'bad'}">${ok ? good : bad}</span>`;
  return [item(mcu.fresh, '下位机在线', '下位机离线'), item(mcu.remoteStartKey, '钥匙：允许遥控启动', '钥匙：禁止遥控启动'),
    item(mcu.estopOnline, '无线急停在线', '无线急停离线'), item(mcu.estopReleased, '急停已释放', '急停按下')].join('');
}

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
