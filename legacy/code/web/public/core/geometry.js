export const EPS = 1e-9;
export const isPoint = p => Array.isArray(p) && p.length === 2 &&
  Object.hasOwn(p, 0) && Object.hasOwn(p, 1) && Number.isFinite(p[0]) && Number.isFinite(p[1]);
export const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
export const edges = polygon => polygon.map((a, i) => [a, polygon[(i + 1) % polygon.length]]);
export const cross = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);

export function pointSegmentDistance(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const denominator = dx * dx + dy * dy;
  if (denominator <= 1e-20) return distance(p, a);
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / denominator));
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}

export function intersects(a, b, c, d) {
  const c1 = cross(a, b, c), c2 = cross(a, b, d), c3 = cross(c, d, a), c4 = cross(c, d, b);
  if (((c1 > 0 && c2 < 0) || (c1 < 0 && c2 > 0)) &&
      ((c3 > 0 && c4 < 0) || (c3 < 0 && c4 > 0))) return true;
  return pointSegmentDistance(c, a, b) <= EPS || pointSegmentDistance(d, a, b) <= EPS ||
    pointSegmentDistance(a, c, d) <= EPS || pointSegmentDistance(b, c, d) <= EPS;
}

export function segmentDistance(a, b, c, d) {
  if (intersects(a, b, c, d)) return 0;
  return Math.min(pointSegmentDistance(a, c, d), pointSegmentDistance(b, c, d),
    pointSegmentDistance(c, a, b), pointSegmentDistance(d, a, b));
}

export function inside(point, polygon) {
  let result = false;
  for (let i = 0; i < polygon.length; i++) {
    const a = polygon[i], b = polygon[(i + 1) % polygon.length];
    if (pointSegmentDistance(point, a, b) <= EPS) return true;
    if ((a[1] > point[1]) !== (b[1] > point[1]) &&
        point[0] < (b[0] - a[0]) * (point[1] - a[1]) / (b[1] - a[1]) + a[0]) result = !result;
  }
  return result;
}

export function polygonError(polygon) {
  const sides = edges(polygon);
  if (sides.some(([a, b]) => distance(a, b) <= 1e-6)) return '存在重合或过短边';
  const area = sides.reduce((sum, [a, b]) => sum + a[0] * b[1] - b[0] * a[1], 0);
  if (Math.abs(area) <= 1e-8) return '面积为零或过小';
  for (let i = 0; i < sides.length; i++) {
    const a = polygon[(i + polygon.length - 1) % polygon.length], b = polygon[i], c = polygon[(i + 1) % polygon.length];
    if (Math.abs(cross(a, b, c)) <= EPS &&
        (a[0] - b[0]) * (c[0] - b[0]) + (a[1] - b[1]) * (c[1] - b[1]) > EPS) return '相邻边折返重叠';
    for (let j = i + 1; j < sides.length; j++) {
      if (j === i + 1 || (i === 0 && j === sides.length - 1)) continue;
      if (intersects(...sides[i], ...sides[j])) return '多边形自相交或自接触';
    }
  }
  return null;
}

export function geometry(map) {
  const allEdges = [...edges(map.boundary), ...map.obstacles.flatMap(edges)];
  const clearance = map.vehicle.radiusM + map.vehicle.safetyMarginM;
  function pointFree(p) {
    return isPoint(p) && inside(p, map.boundary) && !map.obstacles.some(polygon => inside(p, polygon)) &&
      allEdges.every(([a, b]) => pointSegmentDistance(p, a, b) > clearance + EPS);
  }
  function segmentFree(a, b) {
    return pointFree(a) && pointFree(b) && allEdges.every(([c, d]) => segmentDistance(a, b, c, d) > clearance + EPS);
  }
  function bodyClearance(p) {
    if (!inside(p, map.boundary) || map.obstacles.some(polygon => inside(p, polygon))) return 0;
    return Math.max(0, Math.min(...allEdges.map(([a, b]) => pointSegmentDistance(p, a, b))) - map.vehicle.radiusM);
  }
  return { pointFree, segmentFree, bodyClearance };
}
