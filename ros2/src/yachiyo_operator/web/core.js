// Gateway client shared by the control page and the status board. No UI here.
// The gateway owns every safety rule; this only asks. The session holds the control lease with heartbeats,
// hands it back when the page is hidden, never retries a motion command and serialises commands by sequence.

export const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, value) {
    try { value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch { /* private mode */ }
  },
};

export const isToken = (v) => /^[a-f0-9]{64}$/.test(v);

export async function api(path, { method = 'GET', body, token, keepalive = false } = {}) {
  const headers = { Accept: 'application/json' };
  if (token) headers.Authorization = `Bearer ${token}`;
  if (method !== 'GET') { headers['Content-Type'] = 'application/json'; headers['X-Robot-Request'] = '1'; }
  let res;
  try {
    res = await fetch(path, { method, headers, keepalive, cache: 'no-store', credentials: 'omit',
      body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw Object.assign(new Error('连不上小车（网络中断或服务未运行）'), { status: 0 });
  }
  let data = null;
  try { data = await res.json(); } catch { /* empty body */ }
  if (!res.ok) throw Object.assign(new Error(data?.error || `请求失败（${res.status}）`), { status: res.status });
  return data;
}

export const STATES = {
  LOCKED: { label: '锁停', tone: 'stop' }, IDLE: { label: '已清锁', tone: 'wait' }, ARMED: { label: '等待车上启动', tone: 'wait' },
  RUNNING: { label: '运行 · 待命', tone: 'go' }, NAVIGATING: { label: '导航中', tone: 'go' }, MANUAL: { label: '手动驾驶', tone: 'go' },
  ARRIVED: { label: '已到达', tone: 'done' },
};
export const stateInfo = (s) => STATES[s] ?? { label: s ?? '—', tone: 'wait' };
export const fmt = {
  mps: (v) => `${Number(v).toFixed(2)} m/s`,
  pt: (p) => `(${p[0].toFixed(2)}, ${p[1].toFixed(2)})`,
};

/** Status chips from the gateway's view of the base: [{text, tone}] with tone ok | bad | warn | plain. */
export function chipsOf(nav) {
  const m = nav?.mcu, out = [];
  if (!m) return out;
  out.push(m.fresh ? { text: '底盘在线', tone: 'ok' } : { text: '底盘离线', tone: 'bad' });
  out.push(m.estopPresent === false ? { text: '未接急停', tone: 'bad' }
    : m.estopReleased ? { text: '急停已释放', tone: 'ok' } : { text: '急停按下或未知', tone: 'bad' });
  out.push(m.imuValid ? { text: '姿态正常', tone: 'ok' } : { text: '姿态无效', tone: 'bad' });
  if (nav.collision) out.push({ text: `碰撞监控：${nav.collision}`, tone: 'bad' });
  if (m.tofLimit) out.push({ text: m.tofLimit, tone: 'bad' });
  else if (m.tofText) out.push({ text: `ToF ${m.tofText}`, tone: 'plain' });
  if (nav.minClearanceM != null) out.push({ text: `最近障碍 ${nav.minClearanceM.toFixed(2)} m`, tone: nav.minClearanceM < 0.5 ? 'warn' : 'plain' });
  return out;
}

/** Polls /api/state (and /api/map when its revision changes) and, for controllers, holds the lease. */
export class Session {
  constructor(token, { onSignedOut, onError } = {}) {
    this.token = token;
    this.state = null; this.map = null; this.online = false;
    this.lastOk = 0;                 // Date.now() of the last successful poll (connection banner)
    this.history = [];               // recent telemetry for the trend chart: {t, v, w, lim, clr}
    this.lease = null; this.seq = 0; this.queue = Promise.resolve(); this.beat = null; this.poller = null;
    this.driving = false;
    this.listeners = new Set();
    this.onSignedOut = onSignedOut ?? (() => {}); this.onError = onError ?? (() => {});
    this._hidden = () => { if (document.hidden) this.release(); };
    this._pagehide = () => this.release();
  }

  subscribe(fn) { this.listeners.add(fn); return () => this.listeners.delete(fn); }
  emit() { this.listeners.forEach((fn) => fn(this)); }
  get holding() { return Boolean(this.lease && this.state?.lease?.yours); }
  get role() { return this.state?.you?.role; }

  start(intervalMs = 400) {
    // Leaving the page (screen off, app switch) hands control back; the car locks when the lease lapses anyway.
    document.addEventListener('visibilitychange', this._hidden);
    window.addEventListener('pagehide', this._pagehide);
    this.poll();
    this.poller = setInterval(() => { if (!document.hidden) this.poll(); }, intervalMs);
  }
  stopPolling() {
    clearInterval(this.poller); this.poller = null;
    document.removeEventListener('visibilitychange', this._hidden);
    window.removeEventListener('pagehide', this._pagehide);
  }

  async poll() {
    try {
      const s = await api('/api/state', { token: this.token });
      this.state = s; this.online = true; this.lastOk = Date.now();
      this.record(s);
      if (this.lease && !s.lease?.yours) this.dropLease();
      if (!this.map || this.map.revision !== s.nav.mapRevision) this.map = await api('/api/map', { token: this.token });
    } catch (e) {
      this.online = false;
      if (e.status === 401 || e.status === 403) { this.dropLease(); this.stopPolling(); this.onSignedOut(e); return; }
    }
    this.emit();
  }

  record(s) {
    const n = s.nav;
    this.history.push({ t: Date.now() / 1000, v: n.command?.linear ?? 0, w: n.command?.angular ?? 0,
      lim: s.speed?.limitMps ?? null, clr: n.minClearanceM ?? null });
    const cut = Date.now() / 1000 - 180;                     // keep three minutes
    while (this.history.length && this.history[0].t < cut) this.history.shift();
  }

  logs() { return api('/api/logs', { token: this.token }); }

  /** One command under the lease, in order. Errors are reported and rethrown; motion is never retried. */
  send(action, args = []) {
    const run = async () => {
      if (!this.lease) throw Object.assign(new Error('请先申请控制'), { status: 0 });
      this.seq += 1;
      const s = await api('/api/control', { method: 'POST', token: this.token,
        body: { bootId: this.lease.bootId, leaseId: this.lease.leaseId, sequence: this.seq, action, args } });
      this.state = s; this.emit();
      return s;
    };
    const p = this.queue.then(run, run);
    this.queue = p.catch(() => {});
    return p.catch((e) => {
      if (e.status === 409 && /会话/.test(e.message)) this.dropLease();
      this.onError(e);
      throw e;
    });
  }
  act(action, args) { return this.send(action, args).catch(() => null); }

  async acquire() {
    try {
      const lease = await api('/api/lease', { method: 'POST', token: this.token,
        body: { owner: this.role === 'remote' ? '手机' : '车上屏' } });
      this.lease = lease; this.seq = 0;
      clearInterval(this.beat);
      // While the stick is held, manualDrive renews the lease itself, so the heartbeat pauses meanwhile.
      this.beat = setInterval(() => { if (this.lease && !document.hidden && !this.driving) this.act('heartbeat'); },
        Math.max(100, Math.floor(lease.ttlMs / 3.3)));
      await this.poll();
    } catch (e) { this.onError(e); }
  }
  release() {
    if (!this.lease) return;
    this.seq += 1;
    api('/api/control', { method: 'POST', token: this.token, keepalive: true,
      body: { bootId: this.lease.bootId, leaseId: this.lease.leaseId, sequence: this.seq, action: 'release', args: [] } })
      .catch(() => {});
    this.dropLease();
  }
  dropLease() { this.lease = null; clearInterval(this.beat); this.beat = null; this.driving = false; this.emit(); }

  /** Lock-stop: no lease needed, never rate limited. */
  async lockStop() {
    const s = await api('/api/stop', { method: 'POST', token: this.token, body: {} });
    this.state = s; this.dropLease();
    return s;
  }
  async simPress() {
    this.state = await api('/api/sim', { method: 'POST', token: this.token, body: { name: 'pressStart' } });
    this.emit();
  }
}
