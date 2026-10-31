// Shared helpers for the control console and the read-only board.
// Third-party UI lives in /vendor; this file only adapts the robot data to it.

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

// ---------------------------------------------------------------------------
// Theme (Bootstrap 5.3 data-bs-theme)
// ---------------------------------------------------------------------------

const THEME_KEY = 'yachiyoTheme';

export function initTheme() {
  const root = document.documentElement;
  const button = document.getElementById('theme');
  const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
  const stored = store.get(THEME_KEY);

  const apply = (mode) => { root.dataset.bsTheme = mode; };
  const resolve = () => (stored === 'light' || stored === 'dark' ? stored : (systemDark.matches ? 'dark' : 'light'));
  apply(resolve());

  const isDark = () => root.dataset.bsTheme === 'dark';
  const sync = () => {
    if (!button) return;
    button.setAttribute('aria-pressed', String(isDark()));
    button.setAttribute('aria-label', isDark() ? '切换到浅色模式' : '切换到深色模式');
    button.title = button.getAttribute('aria-label');
  };
  sync();

  if (button) {
    button.addEventListener('click', () => {
      const next = isDark() ? 'light' : 'dark';
      apply(next);
      store.set(THEME_KEY, next);
      sync();
      window.dispatchEvent(new Event('themechange'));
    });
  }
  systemDark.addEventListener?.('change', () => {
    if (store.get(THEME_KEY)) return;      // an explicit choice wins over the system
    apply(systemDark.matches ? 'dark' : 'light');
    sync();
    window.dispatchEvent(new Event('themechange'));
  });
  return { isDark };
}

// ---------------------------------------------------------------------------
// Text
// ---------------------------------------------------------------------------

const STATE_TEXT = {
  LOCKED: '锁停', OFFLINE: '离线', IDLE: '已清锁未启动', ARMED: '等待车上启动',
  RUNNING: '运行（待命）', NAVIGATING: '导航中', MANUAL: '手动遥控',
  ARRIVED: '已到达', CANCELED: '已取消',
};
export const stateText = (s) => STATE_TEXT[s] || s || '未知';

/** Bootstrap subtle/emphasis pairs for the state badge. */
export function stateClass(state) {
  if (state === 'LOCKED') return 'bg-danger-subtle text-danger-emphasis';
  if (state === 'ARMED' || state === 'CANCELED') return 'bg-warning-subtle text-warning-emphasis';
  if (state === 'IDLE') return 'bg-info-subtle text-info-emphasis';
  if (state === 'RUNNING' || state === 'NAVIGATING' || state === 'MANUAL' || state === 'ARRIVED') {
    return 'bg-success-subtle text-success-emphasis';
  }
  return 'bg-secondary-subtle text-secondary-emphasis';
}

export function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/** Writes only when the text changed, so aria-live regions are not re-announced on every poll. */
export function setText(el, text) {
  if (!el) return;
  const value = text == null ? '' : String(text);
  if (el.dataset.text !== value) {
    el.dataset.text = value;
    el.textContent = value;
  }
}

export function flagsHtml(nav) {
  const mcu = nav?.mcu;
  if (!mcu) return '';
  const chip = (ok, good, bad) => {
    const cls = ok ? 'bg-success-subtle text-success-emphasis' : 'bg-danger-subtle text-danger-emphasis';
    return `<span class="badge rounded-pill ${cls}">${ok ? good : bad}</span>`;
  };
  const parts = [
    chip(mcu.fresh, '下位机在线', '下位机离线'),
    chip(mcu.estopReleased, '急停已释放', '急停按下或未知'),
    chip(mcu.imuValid, '姿态正常', '姿态无效'),
  ];
  if (mcu.batteryPercent && mcu.batteryPercent !== 'unknown') {
    parts.push(`<span class="badge rounded-pill bg-body-tertiary text-body-secondary border">电池 ${escapeHtml(mcu.batteryPercent)}%</span>`);
  }
  if (nav.collision) parts.push(`<span class="badge rounded-pill bg-danger-subtle text-danger-emphasis">碰撞监控：${escapeHtml(nav.collision)}</span>`);
  if (nav.minClearanceM != null) {
    parts.push(`<span class="badge rounded-pill bg-body-tertiary text-body-secondary border">最近障碍 ${nav.minClearanceM.toFixed(2)} m</span>`);
  }
  return parts.join('');
}

export const STALE_FLAGS = '<span class="badge rounded-pill bg-danger-subtle text-danger-emphasis">数据已过期 · 显示最后一次状态</span>';

/** Badge label/classes for the map source reported by /api/map. */
export function mapSourceInfo(source) {
  if (source === 'map') return { text: 'SLAM 地图', cls: 'bg-success-subtle text-success-emphasis' };
  if (source === 'costmap') return { text: '滚动代价地图', cls: 'bg-info-subtle text-info-emphasis' };
  return { text: '地图未就绪', cls: 'bg-secondary-subtle text-secondary-emphasis' };
}

/** Straight-line distance from the current pose to the selected target, in metres. */
export function distanceToTarget(nav) {
  if (!nav?.pose || !Array.isArray(nav.target) || nav.target.length !== 2) return null;
  return Math.hypot(nav.target[0] - nav.pose.x, nav.target[1] - nav.pose.y);
}

// ---------------------------------------------------------------------------
// Occupancy grid for Leaflet
// ---------------------------------------------------------------------------

export function cssColor(name, fallback = '') {
  const value = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return value || fallback;
}

function hexToRgb(value, fallback) {
  const m = /^#([0-9a-f]{3}|[0-9a-f]{6})$/i.exec(String(value).trim());
  if (!m) return fallback;
  let h = m[1];
  if (h.length === 3) h = h.split('').map(c => c + c).join('');
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function mix(a, b, k) {
  const t = Math.max(0, Math.min(1, k));
  return [
    Math.round(a[0] + (b[0] - a[0]) * t),
    Math.round(a[1] + (b[1] - a[1]) * t),
    Math.round(a[2] + (b[2] - a[2]) * t),
  ];
}

/** Occupancy grid -> PNG data URL, coloured from the current theme tokens. */
export function gridDataUrl(map) {
  if (!map?.cells || !map.width || !map.height || !Array.isArray(map.origin)) return null;
  const free = hexToRgb(cssColor('--map-free', '#ffffff'), [255, 255, 255]);
  const wall = hexToRgb(cssColor('--map-wall', '#22313c'), [34, 49, 60]);
  const unknown = hexToRgb(cssColor('--map-unknown', '#cbd4db'), [203, 212, 219]);
  const inflate = hexToRgb(cssColor('--map-inflate', '#b7dde4'), [183, 221, 228]);

  const raw = atob(map.cells);
  const canvas = document.createElement('canvas');
  canvas.width = map.width;
  canvas.height = map.height;
  const ctx = canvas.getContext('2d');
  if (!ctx) return null;
  const img = ctx.createImageData(map.width, map.height);
  for (let row = 0; row < map.height; row++) {
    for (let col = 0; col < map.width; col++) {
      const v = raw.charCodeAt(row * map.width + col);
      // Grid row 0 is the bottom (y up); the image row 0 is the top.
      const o = ((map.height - 1 - row) * map.width + col) * 4;
      let c;
      if (v === 255) c = unknown;
      else if (v >= 99) c = wall;
      else if (v > 0) c = mix(inflate, wall, v / 99);
      else c = free;
      img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2]; img.data[o + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);

  // 1 m grid baked into the overlay: no extra Leaflet layer, no ordering problems.
  const grid = cssColor('--map-grid', 'rgba(0,0,0,.1)');
  const x0 = map.origin[0], y0 = map.origin[1], res = map.resolution;
  ctx.strokeStyle = grid;
  ctx.lineWidth = 1;
  for (let m = Math.ceil(x0); m <= x0 + map.width * res; m++) {
    const col = Math.round((m - x0) / res) + .5;
    ctx.beginPath(); ctx.moveTo(col, 0); ctx.lineTo(col, map.height); ctx.stroke();
  }
  for (let m = Math.ceil(y0); m <= y0 + map.height * res; m++) {
    const row = Math.round((m - y0) / res);
    const imgRow = map.height - 1 - row + .5;
    ctx.beginPath(); ctx.moveTo(0, imgRow); ctx.lineTo(map.width, imgRow); ctx.stroke();
  }
  return canvas.toDataURL('image/png');
}

/** [[south, west], [north, east]] in Leaflet CRS.Simple coordinates (= metres), or null without a grid. */
export function mapBounds(map) {
  if (!map || !Array.isArray(map.origin) || !map.width || !map.height || !map.resolution) return null;
  const [x0, y0] = map.origin;
  return [[y0, x0], [y0 + map.height * map.resolution, x0 + map.width * map.resolution]];
}
