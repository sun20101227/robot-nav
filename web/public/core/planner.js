import { validateMap } from './config.js';
import { distance, geometry, isPoint } from './geometry.js';

class MinHeap {
  constructor() { this.items = []; }
  push(item) {
    const items = this.items;
    let i = items.length;
    items.push(item);
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (items[parent].f <= item.f) break;
      items[i] = items[parent]; i = parent;
    }
    items[i] = item;
  }
  pop() {
    const items = this.items, first = items[0], last = items.pop();
    if (items.length) {
      let i = 0;
      while (i * 2 + 1 < items.length) {
        let child = i * 2 + 1;
        if (child + 1 < items.length && items[child + 1].f < items[child].f) child++;
        if (last.f <= items[child].f) break;
        items[i] = items[child]; i = child;
      }
      items[i] = last;
    }
    return first;
  }
}

export function isPointFree(map, point) {
  return validateMap(map).valid && geometry(map).pointFree(point);
}

export function isSegmentFree(map, a, b) {
  return validateMap(map).valid && geometry(map).segmentFree(a, b);
}

export function planPath(map, start, goal) {
  const checked = validateMap(map);
  const fail = error => ({ path: [], error });
  if (!checked.valid) return fail(`地图无效：${checked.errors.join('；')}`);
  if (!isPoint(start) || !isPoint(goal)) return fail('起点与目标必须为两个有限数字的坐标');
  const geo = geometry(map);
  if (!geo.pointFree(start)) return fail('起点不满足整车外廓与安全余量净空');
  if (!geo.pointFree(goal)) return fail('目标不满足整车外廓与安全余量净空');
  if (geo.segmentFree(start, goal)) return { path: [start.slice(), goal.slice()], error: null };
  const xs = map.boundary.map(p => p[0]), ys = map.boundary.map(p => p[1]);
  const minX = Math.min(...xs), minY = Math.min(...ys), resolution = map.resolutionM;
  const width = Math.ceil((Math.max(...xs) - minX) / resolution), height = Math.ceil((Math.max(...ys) - minY) / resolution);
  const center = id => [minX + (id % width + 0.5) * resolution, minY + (Math.floor(id / width) + 0.5) * resolution];
  const cell = p => [Math.floor((p[0] - minX) / resolution), Math.floor((p[1] - minY) / resolution)];
  const free = new Int8Array(width * height);
  function cellFree(x, y) {
    if (x < 0 || y < 0 || x >= width || y >= height) return false;
    const id = y * width + x;
    if (free[id] === 0) free[id] = geo.pointFree(center(id)) ? 1 : -1;
    return free[id] === 1;
  }
  const [sx, sy] = cell(start), [gx, gy] = cell(goal);
  if (!cellFree(sx, sy) || !cellFree(gx, gy)) return fail('起点或目标栅格净空不足，请调整位置或分辨率');
  const begin = sy * width + sx, end = gy * width + gx;
  if (!geo.segmentFree(start, center(begin)) || !geo.segmentFree(center(end), goal)) return fail('起点或目标无法安全连接栅格');
  const previous = new Int32Array(width * height).fill(-1), cost = new Float64Array(width * height).fill(Infinity);
  const closed = new Uint8Array(width * height), open = new MinHeap();
  cost[begin] = 0; open.push({ id: begin, g: 0, f: Math.hypot(gx - sx, gy - sy) });
  while (open.items.length) {
    const node = open.pop();
    if (closed[node.id] || node.g !== cost[node.id]) continue;
    if (node.id === end) {
      const raw = [goal.slice()];
      for (let id = end; id !== -1; id = previous[id]) raw.push(center(id));
      raw.push(start.slice()); raw.reverse();
      const result = [raw[0]];
      let anchor = 0;
      while (anchor < raw.length - 1) {
        let next = anchor + 1;
        while (next + 1 < raw.length && geo.segmentFree(raw[anchor], raw[next + 1])) next++;
        if (!geo.segmentFree(raw[anchor], raw[next])) return fail('连续路径碰撞复查失败');
        if (distance(result[result.length - 1], raw[next]) > 1e-12) result.push(raw[next]);
        anchor = next;
      }
      return { path: result, error: null };
    }
    closed[node.id] = 1;
    const x = node.id % width, y = Math.floor(node.id / width), a = center(node.id);
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      if (dx === 0 && dy === 0) continue;
      const nx = x + dx, ny = y + dy;
      if (!cellFree(nx, ny)) continue;
      if (dx !== 0 && dy !== 0 && (!cellFree(x + dx, y) || !cellFree(x, y + dy))) continue;
      const id = ny * width + nx;
      if (closed[id]) continue;
      const g = node.g + (dx === 0 || dy === 0 ? 1 : Math.SQRT2);
      if (g >= cost[id] || !geo.segmentFree(a, center(id))) continue;
      cost[id] = g; previous[id] = node.id;
      open.push({ id, g, f: g + Math.hypot(gx - nx, gy - ny) });
    }
  }
  return fail('无可行路径：障碍、边界或整车外廓净空阻断通行');
}
