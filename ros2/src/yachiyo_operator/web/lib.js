// Shared by the control page (app.js) and the read-only display (display.js). No third-party code: the gateway's
// CSP only allows same-origin scripts.

export const $ = (id) => document.getElementById(id);

export const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) {
    try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* private mode */ }
  },
};

/** JSON request to the gateway. Throws an Error with .status and the gateway's own message. */
export async function api(path, { method = 'GET', body, token, keepalive = false } = {}) {
  const headers = { Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (method !== 'GET') { headers['Content-Type'] = 'application/json'; headers['X-Robot-Request'] = '1'; }
  let response;
  try {
    response = await fetch(path, {
      method, headers, keepalive, cache: 'no-store', credentials: 'omit',
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    const error = new Error('连不上小车（网络中断或服务未运行）');
    error.status = 0;
    throw error;
  }
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) {
    const error = new Error(data?.error || `请求失败（${response.status}）`);
    error.status = response.status;
    throw error;
  }
  return data;
}

export const isToken = (value) => /^[a-f0-9]{64}$/.test(value);

const STATES = {
  LOCKED: ['锁停', 'stop'], IDLE: ['已清锁', 'wait'], ARMED: ['等待车上启动', 'wait'],
  RUNNING: ['运行（待命）', 'go'], NAVIGATING: ['导航中', 'go'], MANUAL: ['手动驾驶', 'go'], ARRIVED: ['已到达', 'done'],
};
export const stateLabel = (s) => STATES[s]?.[0] ?? s ?? '—';
export const stateTone = (s) => STATES[s]?.[1] ?? 'wait';

export const fmt = {
  speed: (v) => `${Number(v).toFixed(2)} m/s`,
  point: (p) => `(${p[0].toFixed(2)}, ${p[1].toFixed(2)})`,
};

/** Status chips: link, e-stop, attitude, collision monitor, nearest obstacle. Returns DOM nodes (no innerHTML). */
export function chips(nav) {
  const out = [];
  const chip = (text, tone) => { const s = document.createElement('span'); s.className = `chip ${tone}`; s.textContent = text; out.push(s); };
  const mcu = nav?.mcu;
  if (!mcu) return out;
  chip(mcu.fresh ? '底盘在线' : '底盘离线', mcu.fresh ? 'ok' : 'bad');
  if (mcu.estopPresent === false) chip('未接急停', 'bad');
  else chip(mcu.estopReleased ? '急停已释放' : '急停按下或未知', mcu.estopReleased ? 'ok' : 'bad');
  chip(mcu.imuValid ? '姿态正常' : '姿态无效', mcu.imuValid ? 'ok' : 'bad');
  if (nav.collision) chip(`碰撞监控：${nav.collision}`, 'bad');
  if (mcu.tofLimit) chip(mcu.tofLimit, 'bad');
  else if (mcu.tofText) chip(`ToF ${mcu.tofText}`, 'plain');
  if (nav.minClearanceM != null) chip(`最近障碍 ${nav.minClearanceM.toFixed(2)} m`, nav.minClearanceM < 0.5 ? 'warn' : 'plain');
  return out;
}

export function replaceChildren(el, nodes) {
  const key = nodes.map((n) => n.className + n.textContent).join('|');
  if (el.dataset.key === key) return;            // untouched DOM keeps buttons tappable between polls
  el.dataset.key = key;
  el.replaceChildren(...nodes);
}

// ---------- map ----------

/** Decodes the grid once per revision into an offscreen canvas (0..100 cost, 255 unknown). */
export function decodeGrid(map) {
  if (!map?.cells) return null;
  const raw = atob(map.cells);
  const img = new ImageData(map.width, map.height);
  const dark = matchMedia('(prefers-color-scheme: dark)').matches;
  let c0 = Infinity, r0 = Infinity, c1 = -1, r1 = -1;
  for (let i = 0; i < raw.length; i++) {
    const v = raw.charCodeAt(i), col = i % map.width, row = (i / map.width) | 0;
    const o = ((map.height - 1 - row) * map.width + col) * 4;     // grid row 0 is the bottom (y up)
    let rgb, a = 255;
    if (v === 255) { rgb = dark ? [40, 44, 52] : [226, 230, 236]; }
    else if (v >= 65) { rgb = dark ? [235, 238, 243] : [28, 34, 44]; c0 = Math.min(c0, col); c1 = Math.max(c1, col); r0 = Math.min(r0, row); r1 = Math.max(r1, row); }
    else if (v > 0) { const k = v / 65; rgb = dark ? [60 + 120 * k, 70 + 40 * k, 60] : [255, 236 - 70 * k, 214 - 110 * k]; }
    else { rgb = [0, 0, 0]; a = 0; }
    img.data.set([...rgb, a], o);
  }
  const off = new OffscreenCanvas(map.width, map.height);
  off.getContext('2d').putImageData(img, 0, 0);
  const [ox, oy] = map.origin, r = map.resolution;
  off.bounds = c1 < 0 ? null : [[ox + c0 * r, oy + r0 * r], [ox + (c1 + 1) * r, oy + (r1 + 1) * r]];
  return off;
}

const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

/**
 * Draws the grid, path, robot (footprint + envelope), target and the assistant's pending goal, framed on what
 * matters (obstacles, robot, target, path) with a 1 m margin. Returns a canvas -> world transform for taps.
 */
export function drawMap(canvas, map, grid, nav, pendingGoal) {
  const dpr = window.devicePixelRatio || 1;
  const cssW = canvas.clientWidth || 320, cssH = canvas.clientHeight || 260;
  if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
    canvas.width = Math.round(cssW * dpr); canvas.height = Math.round(cssH * dpr);
  }
  const ctx = canvas.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, cssW, cssH);

  const pose = nav?.pose;
  const pts = [];
  if (grid?.bounds) pts.push(...grid.bounds);
  if (pose) pts.push([pose.x, pose.y]);
  if (nav?.target) pts.push(nav.target);
  if (pendingGoal) pts.push(pendingGoal);
  (nav?.path || []).forEach((p) => pts.push(p));
  if (!pts.length) pts.push([0, 0]);
  let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity];
  pts.forEach(([x, y]) => { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); });
  const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2;
  const span = Math.max(4, x1 - x0 + 2, (y1 - y0 + 2) * cssW / cssH);
  const scale = cssW / span;
  const tx = (x) => cssW / 2 + (x - cx) * scale;
  const ty = (y) => cssH / 2 - (y - cy) * scale;

  // 1 m grid
  ctx.strokeStyle = cssVar('--grid'); ctx.lineWidth = 1;
  for (let gx = Math.floor(cx - span); gx <= cx + span; gx++) { ctx.beginPath(); ctx.moveTo(tx(gx), 0); ctx.lineTo(tx(gx), cssH); ctx.stroke(); }
  for (let gy = Math.floor(cy - span); gy <= cy + span; gy++) { ctx.beginPath(); ctx.moveTo(0, ty(gy)); ctx.lineTo(cssW, ty(gy)); ctx.stroke(); }

  if (grid && map) {
    const w = map.width * map.resolution, h = map.height * map.resolution;
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(grid, tx(map.origin[0]), ty(map.origin[1] + h), w * scale, h * scale);
  }
  if (nav?.path?.length > 1) {
    ctx.strokeStyle = cssVar('--accent'); ctx.lineWidth = 3; ctx.setLineDash([]);
    ctx.beginPath(); nav.path.forEach((p, i) => (i ? ctx.lineTo(tx(p[0]), ty(p[1])) : ctx.moveTo(tx(p[0]), ty(p[1])))); ctx.stroke();
  }
  const marker = (p, color, dashed) => {
    ctx.strokeStyle = color; ctx.lineWidth = 3; ctx.setLineDash(dashed ? [5, 4] : []);
    ctx.beginPath(); ctx.arc(tx(p[0]), ty(p[1]), 9, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(tx(p[0]) - 13, ty(p[1])); ctx.lineTo(tx(p[0]) + 13, ty(p[1]));
    ctx.moveTo(tx(p[0]), ty(p[1]) - 13); ctx.lineTo(tx(p[0]), ty(p[1]) + 13); ctx.stroke(); ctx.setLineDash([]);
  };
  if (pendingGoal) marker(pendingGoal, cssVar('--warn'), true);
  if (nav?.target) marker(nav.target, cssVar('--go'), false);
  if (pose) {
    const robot = map?.robot || { lengthM: 0.32, widthM: 0.24, envelopeRadiusM: 0.35 };
    ctx.save();
    ctx.translate(tx(pose.x), ty(pose.y)); ctx.rotate(-pose.yaw);
    ctx.strokeStyle = cssVar('--muted'); ctx.lineWidth = 1; ctx.setLineDash([4, 4]);
    ctx.beginPath(); ctx.arc(0, 0, robot.envelopeRadiusM * scale, 0, Math.PI * 2); ctx.stroke(); ctx.setLineDash([]);
    // True scale, but never smaller than 22 px long so the car stays visible next to a target marker.
    const k = Math.max(1, 22 / (robot.lengthM * scale));
    const l = robot.lengthM * scale * k, w = robot.widthM * scale * k;
    ctx.fillStyle = cssVar('--accent'); ctx.fillRect(-l / 2, -w / 2, l, w);
    ctx.strokeStyle = cssVar('--surface'); ctx.lineWidth = 2; ctx.strokeRect(-l / 2, -w / 2, l, w);
    ctx.fillStyle = cssVar('--surface');
    ctx.beginPath(); ctx.moveTo(l / 2 - 2, 0); ctx.lineTo(l / 2 - Math.min(l, 14), -Math.min(w, 12) / 2);
    ctx.lineTo(l / 2 - Math.min(l, 14), Math.min(w, 12) / 2); ctx.closePath(); ctx.fill();
    ctx.restore();
  }
  return { toWorld: (px, py) => [cx + (px - cssW / 2) / scale, cy - (py - cssH / 2) / scale] };
}
