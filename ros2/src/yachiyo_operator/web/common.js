// Shared helpers for the control page and the read-only display. No third-party code.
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

const STATE_TEXT = { LOCKED: '锁停', IDLE: '已清锁未启动', ARMED: '等待车上启动', RUNNING: '运行（待命）', NAVIGATING: '导航中', MANUAL: '手动遥控', ARRIVED: '已到达' };
export const stateText = (s) => STATE_TEXT[s] || s;

/** Decodes the occupancy grid once per revision into an offscreen canvas (0..100 cost, 255 unknown). */
export function gridImage(map) {
  if (!map?.cells) return null;
  const raw = atob(map.cells), img = new ImageData(map.width, map.height);
  const dark = matchMedia('(prefers-color-scheme: dark)').matches;
  for (let row = 0; row < map.height; row++) {
    for (let col = 0; col < map.width; col++) {
      const v = raw.charCodeAt(row * map.width + col);
      // Grid row 0 is the bottom (y up); the image row 0 is the top.
      const o = ((map.height - 1 - row) * map.width + col) * 4;
      let c;
      if (v === 255) c = dark ? [40, 52, 60] : [214, 221, 227];
      else if (v >= 99) c = dark ? [230, 237, 242] : [29, 43, 54];
      else if (v > 0) { const k = v / 99; c = dark ? [27 + 120 * k, 37 + 60 * k, 44] : [255, 255 - 90 * k, 255 - 170 * k]; }
      else c = dark ? [27, 37, 44] : [255, 255, 255];
      img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = 255;
    }
  }
  const off = document.createElement('canvas'); off.width = map.width; off.height = map.height;
  off.getContext('2d').putImageData(img, 0, 0);
  // World extent of the obstacles, so the view can zoom to where things are instead of the whole grid.
  let c0 = Infinity, r0 = Infinity, c1 = -Infinity, r1 = -Infinity;
  for (let i = 0; i < raw.length; i++) {
    const v = raw.charCodeAt(i);
    if (v >= 99 && v !== 255) { const col = i % map.width, row = (i - col) / map.width; c0 = Math.min(c0, col); c1 = Math.max(c1, col); r0 = Math.min(r0, row); r1 = Math.max(r1, row); }
  }
  const [ox, oy] = map.origin, res = map.resolution;
  off.occupied = c1 < 0 ? [] : [[ox + c0 * res, oy + r0 * res], [ox + (c1 + 1) * res, oy + (r1 + 1) * res]];
  return off;
}

/** Draws grid, path, footprint, target and pending goal; returns the canvas -> world transform. */
export function drawMap(canvas, map, image, nav, extra = {}) {
  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const width = canvas.clientWidth || 600;
  // View: obstacles, robot, target and path plus a 1 m margin, at least 4 m across, inside the grid.
  const pts = [...(image?.occupied || []), ...(nav?.path || [])];
  if (nav?.pose) pts.push([nav.pose.x, nav.pose.y]);
  if (nav?.target) pts.push(nav.target);
  if (extra.pendingGoal) pts.push(extra.pendingGoal);
  if (!pts.length) pts.push([0, 0]);
  let minX = Math.min(...pts.map(p => p[0])) - 1, maxX = Math.max(...pts.map(p => p[0])) + 1;
  let minY = Math.min(...pts.map(p => p[1])) - 1, maxY = Math.max(...pts.map(p => p[1])) + 1;
  const grow = (lo, hi, span) => { const c = (lo + hi) / 2, h = Math.max(hi - lo, span) / 2; return [c - h, c + h]; };
  [minX, maxX] = grow(minX, maxX, 4); [minY, maxY] = grow(minY, maxY, 4);
  if (map?.cells) {
    const gx0 = map.origin[0], gy0 = map.origin[1], gx1 = gx0 + map.width * map.resolution, gy1 = gy0 + map.height * map.resolution;
    minX = Math.max(minX, gx0); maxX = Math.min(maxX, gx1); minY = Math.max(minY, gy0); maxY = Math.min(maxY, gy1);
  }
  // Keep the canvas between 0.6 and 1.2 times as tall as wide by widening the shorter axis.
  [minY, maxY] = grow(minY, maxY, (maxX - minX) * 0.6); [minX, maxX] = grow(minX, maxX, (maxY - minY) / 1.2);
  const spanX = maxX - minX, spanY = maxY - minY;
  const pad = 8, scale = (width - 2 * pad) / spanX;
  const height = Math.round(spanY * scale + 2 * pad);
  if (canvas.width !== Math.round(width * dpr) || canvas.height !== Math.round(height * dpr)) {
    canvas.width = Math.round(width * dpr); canvas.height = Math.round(height * dpr); canvas.style.height = `${height}px`;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const tx = x => pad + (x - minX) * scale, ty = y => height - pad - (y - minY) * scale;
  const css = getComputedStyle(document.documentElement);
  const color = name => css.getPropertyValue(name).trim();
  ctx.clearRect(0, 0, width, height);
  if (image) {
    const gw = map.width * map.resolution, gh = map.height * map.resolution;
    ctx.imageSmoothingEnabled = false; ctx.drawImage(image, tx(map.origin[0]), ty(map.origin[1] + gh), gw * scale, gh * scale);
  }
  else { ctx.fillStyle = color('--muted'); ctx.font = '13px system-ui'; ctx.fillText('等待地图（代价地图或 SLAM 地图）…', 12, 22); }
  // 1 m grid lines help judge distances on the rolling costmap.
  ctx.strokeStyle = 'rgba(90,107,119,.18)'; ctx.lineWidth = 1;
  for (let gx = Math.ceil(minX); gx <= maxX; gx++) { ctx.beginPath(); ctx.moveTo(tx(gx), 0); ctx.lineTo(tx(gx), height); ctx.stroke(); }
  for (let gy = Math.ceil(minY); gy <= maxY; gy++) { ctx.beginPath(); ctx.moveTo(0, ty(gy)); ctx.lineTo(width, ty(gy)); ctx.stroke(); }
  if (nav?.path?.length > 1) {
    ctx.beginPath(); nav.path.forEach((p, i) => i ? ctx.lineTo(tx(p[0]), ty(p[1])) : ctx.moveTo(tx(p[0]), ty(p[1])));
    ctx.strokeStyle = color('--accent'); ctx.lineWidth = 2.5; ctx.stroke();
  }
  const mark = (p, c, r = 6) => { ctx.beginPath(); ctx.arc(tx(p[0]), ty(p[1]), r, 0, 2 * Math.PI); ctx.fillStyle = c; ctx.fill(); };
  if (nav?.target) mark(nav.target, color('--ok'));
  if (extra.pendingGoal) mark(extra.pendingGoal, color('--warn'), 8);
  if (nav?.pose && map?.robot) {
    const { x, y, yaw } = nav.pose, r = map.robot;
    const poly = [[-r.axleFromRearM, -r.widthM / 2], [r.lengthM - r.axleFromRearM, -r.widthM / 2], [r.lengthM - r.axleFromRearM, r.widthM / 2], [-r.axleFromRearM, r.widthM / 2]]
      .map(([bx, by]) => [x + Math.cos(yaw) * bx - Math.sin(yaw) * by, y + Math.sin(yaw) * bx + Math.cos(yaw) * by]);
    ctx.beginPath(); poly.forEach((p, i) => i ? ctx.lineTo(tx(p[0]), ty(p[1])) : ctx.moveTo(tx(p[0]), ty(p[1]))); ctx.closePath();
    ctx.fillStyle = 'rgba(15,110,122,.35)'; ctx.fill(); ctx.strokeStyle = color('--accent'); ctx.lineWidth = 1.5; ctx.stroke();
    ctx.beginPath(); ctx.arc(tx(x), ty(y), r.envelopeRadiusM * scale, 0, 2 * Math.PI); ctx.setLineDash([4, 4]); ctx.stroke(); ctx.setLineDash([]);
    const nose = [x + Math.cos(yaw) * (r.lengthM - r.axleFromRearM), y + Math.sin(yaw) * (r.lengthM - r.axleFromRearM)];
    ctx.beginPath(); ctx.moveTo(tx(x), ty(y)); ctx.lineTo(tx(nose[0]), ty(nose[1])); ctx.strokeStyle = color('--ink'); ctx.lineWidth = 2; ctx.stroke();
  }
  return { toWorld: (cx, cy) => [minX + (cx - pad) / scale, minY + (height - pad - cy) / scale] };
}

export function flagsHtml(nav) {
  const mcu = nav?.mcu;
  if (!mcu) return '';
  const item = (ok, good, bad) => `<span class="${ok ? 'good' : 'bad'}">${ok ? good : bad}</span>`;
  const parts = [item(mcu.fresh, '下位机在线', '下位机离线'), item(mcu.estopReleased, '急停已释放', '急停按下或未知'), item(mcu.imuValid, '姿态正常', '姿态传感器无效')];
  if (mcu.batteryPercent && mcu.batteryPercent !== 'unknown') parts.push(`<span>电池 ${escapeHtml(mcu.batteryPercent)}%</span>`);
  if (nav.collision) parts.push(`<span class="bad">碰撞监控：${escapeHtml(nav.collision)}</span>`);
  if (nav.minClearanceM != null) parts.push(`<span>最近障碍 ${nav.minClearanceM.toFixed(2)} m</span>`);
  return parts.join('');
}

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
