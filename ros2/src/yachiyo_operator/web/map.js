// Robot map on Leaflet (vendor/leaflet.js, global L). World metres map 1:1 onto CRS.Simple units with
// latlng = [y, x]; zoom z shows 2^z px per metre. The occupancy grid is an image overlay decoded once per revision.
const L = window.L;
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const ll = (x, y) => L.latLng(y, x);

/** Occupancy grid (0..100 cost, 255 unknown) -> data URL, plus the bounds of the occupied cells. */
function gridImage(map) {
  const raw = atob(map.cells);
  const canvas = document.createElement('canvas');
  canvas.width = map.width; canvas.height = map.height;
  const ctx = canvas.getContext('2d'), img = ctx.createImageData(map.width, map.height);
  const hex = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16));
  const wall = hex(css('--map-wall')), unknown = hex(css('--map-unknown')), cost = hex(css('--map-cost'));
  let c0 = Infinity, r0 = Infinity, c1 = -1, r1 = -1;
  for (let i = 0; i < raw.length; i++) {
    const v = raw.charCodeAt(i), col = i % map.width, row = (i / map.width) | 0;
    const o = ((map.height - 1 - row) * map.width + col) * 4;       // grid row 0 is the bottom (y up)
    if (v === 255) img.data.set([...unknown, 255], o);
    else if (v >= 65) {
      img.data.set([...wall, 255], o);
      c0 = Math.min(c0, col); c1 = Math.max(c1, col); r0 = Math.min(r0, row); r1 = Math.max(r1, row);
    } else if (v > 0) img.data.set([...cost, Math.round(40 + 150 * v / 65)], o);
  }
  ctx.putImageData(img, 0, 0);
  const [ox, oy] = map.origin, r = map.resolution;
  const occupied = c1 < 0 ? null : [[ox + c0 * r, oy + r0 * r], [ox + (c1 + 1) * r, oy + (r1 + 1) * r]];
  return { url: canvas.toDataURL('image/png'), occupied };
}

const pin = (cls) => L.divIcon({ className: `pin ${cls}`, html: '<i></i>', iconSize: [30, 30], iconAnchor: [15, 15] });

export class RobotMap {
  constructor(el, { onPick } = {}) {
    this.map = L.map(el, { crs: L.CRS.Simple, zoomControl: false, attributionControl: false, minZoom: 2, maxZoom: 10,
      zoomSnap: 0.25, zoomDelta: 0.5, wheelPxPerZoomLevel: 90, inertia: true, boxZoom: false });
    this.map.setView([0, 0], 6);
    this.revision = null; this.occupied = null; this.fitted = false; this.follow = false; this.last = null;
    this.grid = L.imageOverlay('data:,', [[0, 0], [1, 1]], { className: 'grid-layer', interactive: false }).addTo(this.map);
    this.path = L.polyline([], { color: css('--accent'), weight: 4, opacity: 0.85 }).addTo(this.map);
    this.envelope = L.circle([0, 0], { radius: 0.35, color: css('--muted'), weight: 1, dashArray: '4 4', fill: false, interactive: false });
    this.body = L.polygon([], { color: css('--surface'), weight: 2, fillColor: css('--accent'), fillOpacity: 1, interactive: false });
    this.nose = L.polygon([], { stroke: false, fillColor: css('--surface'), fillOpacity: 1, interactive: false });
    // Fixed-size arrow on top of the true-size footprint: findable at any zoom (the EP is only 0.32 m long).
    this.car = L.marker([0, 0], { icon: L.divIcon({ className: 'pin car', html: '<i></i>', iconSize: [34, 34], iconAnchor: [17, 17] }),
      interactive: false, keyboard: false, zIndexOffset: 1000 });
    this.target = L.marker([0, 0], { icon: pin('target'), interactive: false, keyboard: false });
    this.pending = L.marker([0, 0], { icon: pin('pending'), interactive: false, keyboard: false });
    this.pick = L.marker([0, 0], { icon: pin('pick'), interactive: false, keyboard: false });
    if (onPick) this.map.on('click', (e) => onPick([e.latlng.lng, e.latlng.lat]));
    this.map.on('dragstart', () => { this.follow = false; });
    new ResizeObserver(() => this.map.invalidateSize()).observe(el);
  }

  show(layer, on, at) {
    if (on) { if (at) layer.setLatLng(at); if (!this.map.hasLayer(layer)) layer.addTo(this.map); }
    else if (this.map.hasLayer(layer)) layer.remove();
  }

  /** Redraw from the gateway's map + nav state. pick: an unconfirmed tap [x, y] or null. */
  update(grid, nav, pendingGoal, pick) {
    if (grid?.cells && grid.revision !== this.revision) this.setGrid(grid);
    this.last = { grid, nav };
    const pose = nav?.pose;
    this.path.setLatLngs((nav?.path || []).map(([x, y]) => ll(x, y)));
    if (pose) {
      const robot = grid?.robot || { lengthM: 0.32, widthM: 0.24, envelopeRadiusM: 0.35 };
      const c = Math.cos(pose.yaw), s = Math.sin(pose.yaw);
      const at = (fx, fy) => ll(pose.x + fx * c - fy * s, pose.y + fx * s + fy * c);
      const hl = robot.lengthM / 2, hw = robot.widthM / 2;
      this.body.setLatLngs([at(hl, hw), at(hl, -hw), at(-hl, -hw), at(-hl, hw)]);
      this.nose.setLatLngs([at(hl * 0.9, 0), at(hl * 0.25, hw * 0.55), at(hl * 0.25, -hw * 0.55)]);
      this.envelope.setLatLng(ll(pose.x, pose.y)).setRadius(robot.envelopeRadiusM);
      [this.envelope, this.body, this.nose].forEach((l) => { if (!this.map.hasLayer(l)) l.addTo(this.map); });
      this.show(this.car, true, ll(pose.x, pose.y));
      const arrow = this.car.getElement()?.firstElementChild;
      if (arrow) arrow.style.transform = `rotate(${-pose.yaw}rad)`;     // screen y points down: negate the yaw
      if (this.follow) this.map.panTo(ll(pose.x, pose.y), { animate: false });
    }
    this.show(this.target, Boolean(nav?.target), nav?.target && ll(nav.target[0], nav.target[1]));
    this.show(this.pending, Boolean(pendingGoal), pendingGoal && ll(pendingGoal[0], pendingGoal[1]));
    this.show(this.pick, Boolean(pick), pick && ll(pick[0], pick[1]));
    if (!this.fitted && (this.occupied || pose)) { this.fit(); this.fitted = true; }
  }

  setGrid(grid) {
    const { url, occupied } = gridImage(grid);
    const [ox, oy] = grid.origin, w = grid.width * grid.resolution, h = grid.height * grid.resolution;
    this.grid.setUrl(url); this.grid.setBounds(L.latLngBounds(ll(ox, oy), ll(ox + w, oy + h)));
    this.revision = grid.revision; this.occupied = occupied;
  }

  /** Frame obstacles, robot, target and path with a margin. */
  fit() {
    const pts = [];
    if (this.occupied) pts.push(...this.occupied);
    const nav = this.last?.nav;
    if (nav?.pose) pts.push([nav.pose.x, nav.pose.y]);
    if (nav?.target) pts.push(nav.target);
    (nav?.path || []).forEach((p) => pts.push(p));
    if (!pts.length) return;
    const b = L.latLngBounds(pts.map(([x, y]) => ll(x, y))).pad(0.15);
    this.map.fitBounds(b, { maxZoom: 7, animate: false });
  }

  locate() {
    const pose = this.last?.nav?.pose;
    if (pose) this.map.setView(ll(pose.x, pose.y), Math.max(this.map.getZoom(), 6.5));
  }

  /** Theme changed: grid colours are baked into the image, path colours into the layers. */
  restyle() {
    this.path.setStyle({ color: css('--accent') });
    this.body.setStyle({ color: css('--surface'), fillColor: css('--accent') });
    this.nose.setStyle({ fillColor: css('--surface') });
    this.envelope.setStyle({ color: css('--muted') });
    if (this.last?.grid?.cells) this.setGrid(this.last.grid);
  }
}
