// Control page: phone (paired, role "remote") and on-board screen (role "controller").
// Preact + htm for the UI, Leaflet for the map, nipplejs for the stick, Notyf for messages (all in /vendor).
import { html, render, useState, useEffect, useRef, useMemo } from '/vendor/preact-htm.js';
import { Notyf } from '/vendor/notyf.js';
import { Session, api, store, isToken, fmt } from '/core.js';
import { Icon, useSession, useTicker, StatusStrip, ConnectionBanner, TrendChart, MapView } from '/ui.js';

// Chrome refuses (and logs) vibrate() before the first tap, e.g. a keyboard lock-stop on the on-board screen.
const buzz = (pattern) => {
  try { if (navigator.userActivation?.hasBeenActive !== false) navigator.vibrate?.(pattern); } catch { /* not supported */ }
};

const TOKEN_KEY = 'yachiyoToken';
const PRESETS = [0.10, 0.20, 0.30, 0.50, 1.00, 2.00, 3.50];
const round2 = (v) => Math.round(v * 100) / 100;
const toast = new Notyf({ duration: 3500, dismissible: true, ripple: false, position: { x: 'center', y: 'top' },
  types: [{ type: 'success', background: 'var(--go-solid)' }, { type: 'error', background: 'var(--danger-solid)', duration: 5000 }] });

// ---------- confirm dialog (promise based) ----------
let askConfirm = null;
function ConfirmHost() {
  const ref = useRef(null);
  const [req, setReq] = useState(null);
  askConfirm = (opts) => new Promise((resolve) => setReq({ ...opts, resolve }));
  useEffect(() => { if (req && !ref.current.open) ref.current.showModal(); }, [req]);
  const done = (ok) => { ref.current.close(); req?.resolve(ok); setReq(null); };
  return html`
    <dialog ref=${ref} class="confirm" onCancel=${(e) => { e.preventDefault(); done(false); }}>
      <div class="confirm-icon"><${Icon} name="circle-alert" size=${28} /></div>
      <h3>${req?.title}</h3>
      <p class="muted">${req?.text}</p>
      <div class="row end">
        <button type="button" onClick=${() => done(false)}>取消</button>
        <button type="button" class="danger" onClick=${() => done(true)}>${req?.yes || '确认'}</button>
      </div>
    </dialog>`;
}

// ---------- sign in ----------
function SignIn({ onToken }) {
  const [mode, setMode] = useState('pair');
  const [code, setCode] = useState(''), [name, setName] = useState(''), [tok, setTok] = useState('');
  const [busy, setBusy] = useState(''), [err, setErr] = useState('');
  const pair = async (e) => {
    e.preventDefault(); setErr('');
    if (!/^[0-9]{6}$/.test(code)) return setErr('请输入 6 位数字配对码');
    try {
      setBusy('正在提交…');
      const { requestId } = await api('/api/pair', { method: 'POST', body: { code, device: name.trim() || '手机' } });
      setBusy('已提交，请在车上屏点“允许”…');
      for (let i = 0; i < 110; i++) {
        await new Promise((r) => setTimeout(r, 1000));
        const r = await api('/api/pair/status', { method: 'POST', body: { requestId } });
        if (r.status === 'approved') { toast.success('配对成功'); onToken(r.token); return; }
        if (r.status === 'denied') { setBusy(''); return setErr('车上屏拒绝了配对'); }
      }
      setBusy(''); setErr('等待超时，请重新配对');
    } catch (ex) { setBusy(''); setErr(ex.message); }
  };
  const useToken = (e) => {
    e.preventDefault();
    const v = tok.trim(); setTok('');
    if (!isToken(v)) return setErr('令牌格式不对（应为 64 位十六进制）');
    onToken(v);
  };
  return html`
    <main class="signin">
      <div class="brand-hero"><div class="logo"><${Icon} name="bot" size=${34} /></div><h1>八千代</h1><p class="muted">RoboMaster EP 遥控台</p></div>
      <div class="segmented">
        <button type="button" class=${mode === 'pair' ? 'on' : ''} onClick=${() => { setMode('pair'); setErr(''); }}><${Icon} name="smartphone" size=${16} />手机配对</button>
        <button type="button" class=${mode === 'token' ? 'on' : ''} onClick=${() => { setMode('token'); setErr(''); }}><${Icon} name="monitor" size=${16} />车上屏 / 电脑</button>
      </div>
      ${mode === 'pair' ? html`
        <form class="card stack" onSubmit=${pair}>
          <p class="muted small">在车上屏“设置”页点“开放配对”，输入屏上的 6 位数字，再请车上屏点“允许”。</p>
          <label>配对码<input class="code-input" inputmode="numeric" autocomplete="one-time-code" maxlength="6" placeholder="••••••"
            value=${code} onInput=${(e) => setCode(e.target.value.replace(/\D/g, ''))} /></label>
          <label>本机名称<input maxlength="40" placeholder="例如：小王的手机" value=${name} onInput=${(e) => setName(e.target.value)} /></label>
          <button class="primary big" type="submit" disabled=${Boolean(busy)}>${busy || '请求配对'}</button>
        </form>` : html`
        <form class="card stack" onSubmit=${useToken}>
          <p class="muted small">控制令牌在板上终端里查看（见操作卡），不要截图外发。</p>
          <label>控制令牌<input type="password" autocomplete="off" placeholder="64 位十六进制" value=${tok} onInput=${(e) => setTok(e.target.value)} /></label>
          <button class="primary big" type="submit">进入</button>
        </form>`}
      ${err && html`<p class="error-text" role="alert"><${Icon} name="circle-alert" size=${16} />${err}</p>`}
      ${stageUrl && html`<button type="button" class="ghost" onClick=${() => { location.href = stageUrl; }}><${Icon} name="monitor" size=${16} />回到八千代</button>`}
    </main>`;
}

// ---------- next step guide ----------
const STEPS = ['控制权', '清锁', '布防', '启动', '运行'];
function NextStep({ session, setTab }) {
  const s = session.state, nav = s.nav, mcu = nav.mcuState, mine = session.holding, controller = session.role === 'controller';
  let step = 0, title, hint, actions = [];
  const btn = (label, icon, onClick, cls = 'primary') => html`<button type="button" class=${cls} onClick=${onClick}><${Icon} name=${icon} size=${18} />${label}</button>`;
  if (!nav.mcu?.fresh) {
    title = '底盘离线'; hint = '检查 EP 电源、USB 连接和服务状态。底盘离线时不能清锁。';
  } else if (!mine) {
    if (s.lease) { title = `${s.lease.owner} 正在控制`; hint = '等对方交还控制，或控制租约到期后再申请。'; }
    else { title = '申请控制'; hint = '同一时间只有一个控制者；页面切到后台会自动交还。'; actions = [btn('申请控制', 'hand', () => session.acquire())]; }
  } else if (mcu === 'LOCKED') {
    step = 1; title = '人工清锁'; hint = '确认小车周围安全后清锁。清锁后仍不会动。';
    actions = [btn('人工清锁', 'lock-open', () => session.act('clearFaults'))];
  } else if (mcu === 'IDLE') {
    step = 2; title = '选择目标或手动驾驶'; hint = '导航：在地图上点目标，再滑动启动。手动：进入手动遥控。';
    actions = [btn('选目标', 'map-pin', () => setTab('nav'), ''), btn('手动遥控', 'gamepad-2', () => { session.act('startManual'); setTab('drive'); }, '')];
  } else if (mcu === 'ARMED') {
    step = 3; title = '在车上屏按启动';
    hint = controller ? '确认现场安全后按下“车上启动”；按下前小车不会动。' : '请到车上屏按“车上启动”；手机不能启动。';
    if (controller) actions = [btn('车上启动', 'play', () => { buzz(80); session.act('pressStart'); }, 'go big')];
  } else {
    step = 4; title = nav.state === 'NAVIGATING' ? '导航中' : nav.state === 'ARRIVED' ? '已到达目标' : '运行中';
    hint = nav.state === 'NAVIGATING' ? '可随时暂停或锁停。' : '按住摇杆驾驶，或在地图上选新目标后滑动。';
    actions = [btn('暂停', 'pause', () => session.act('pause'), '')];
  }
  return html`
    <section class="card next">
      <div class="steps" role="progressbar" aria-valuemin="1" aria-valuemax="5" aria-valuenow=${step + 1} aria-label="启动步骤">
        ${STEPS.map((label, i) => html`<span class=${i < step ? 'done' : i === step ? 'now' : ''} title=${label}></span>`)}
      </div>
      <div class="next-body">
        <div class="grow">
          <p class="next-kicker">第 ${step + 1}/5 步 · ${STEPS[step]}</p>
          <h2>${title}</h2>
          <p class="muted small">${hint}</p>
        </div>
      </div>
      ${actions.length > 0 && html`<div class="row next-actions">${actions}</div>`}
    </section>`;
}

// ---------- slide to start ----------
function Slide({ enabled, onDone, label }) {
  const track = useRef(null), [x, setX] = useState(0), drag = useRef(null);
  const max = () => (track.current ? track.current.clientWidth - 60 : 1);
  const down = (e) => { if (!enabled) return; drag.current = e.clientX - x; e.currentTarget.setPointerCapture(e.pointerId); };
  const move = (e) => { if (drag.current != null) setX(Math.max(0, Math.min(max(), e.clientX - drag.current))); };
  const up = () => { if (drag.current == null) return; drag.current = null; if (x >= max() - 6) onDone(); setX(0); };
  return html`
    <div ref=${track} class=${`slide ${enabled ? '' : 'off'}`} role="button" tabindex="0" aria-label=${label} aria-disabled=${!enabled}
         onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}
         onKeyDown=${(e) => { if (enabled && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); onDone(); } }}>
      <span class="slide-fill" style=${{ width: `${x + 56}px` }}></span>
      <span class="slide-label">${label}</span>
      <span class="slide-knob" style=${{ transform: `translateX(${x}px)` }}><${Icon} name="play" size=${22} /></span>
    </div>`;
}

// ---------- navigation tab ----------
function NavPanel({ session }) {
  const s = session.state, nav = s.nav, mine = session.holding, goal = s.pendingGoal;
  const [pick, setPick] = useState(null);
  const onPick = (p) => {
    if (!session.holding) { toast.error('先申请控制，再点地图选目标'); return; }
    setPick([round2(p[0]), round2(p[1])]);
  };
  const confirmPick = async () => { const p = pick; setPick(null); const r = await session.act('selectTarget', [p]); if (r) toast.success(`目标已设为 ${fmt.pt(p)}`); };
  const canSlide = mine && Boolean(nav.target) && nav.state !== 'NAVIGATING' && ['IDLE', 'RUNNING'].includes(nav.mcuState);
  return html`
    ${goal && html`
      <section class="card callout">
        <div class="row"><${Icon} name="radio" /><span class="grow">语音助手提议去 <b>${fmt.pt(goal.target)}</b>（${Math.ceil(goal.remainingMs / 1000)} 秒内有效）</span>
          <button type="button" class="primary" disabled=${!mine} onClick=${() => session.act('acceptGoal', [goal.id])}>采纳</button></div>
      </section>`}
    <section class="card flush">
      <${MapView} grid=${session.map} nav=${nav} pendingGoal=${goal?.target} pick=${pick} onPick=${onPick} />
      ${pick && html`
        <div class="pickbar">
          <${Icon} name="crosshair" /><span class="grow">设为目标 <b>${fmt.pt(pick)}</b>？</span>
          <button type="button" onClick=${() => setPick(null)}>取消</button>
          <button type="button" class="primary" onClick=${confirmPick}>设为目标</button>
        </div>`}
    </section>
    <section class="card stack">
      <${Slide} enabled=${canSlide} label=${nav.target ? '向右滑动：开始导航' : '先在地图上选目标'}
        onDone=${() => session.act('start', session.role === 'remote' ? ['slide-confirmed'] : [])} />
      <p class="muted small">滑动后小车进入布防，还要在车上屏按“车上启动”才会出发。</p>
    </section>`;
}

// ---------- manual drive tab ----------
function DrivePanel({ session, active }) {
  const zone = useRef(null), canRef = useRef(false), activeRef = useRef(active);
  activeRef.current = active;
  const s = session.state, nav = s.nav, speed = s.speed, mine = session.holding;
  const canDrive = mine && Boolean(nav.manual);
  canRef.current = canDrive;
  const [live, setLive] = useState({ vx: 0, w: 0 });
  useEffect(() => {
    const accent = getComputedStyle(document.documentElement).getPropertyValue('--accent').trim();
    // Dynamic: the stick is centred where the finger lands and directions are measured from there. A static stick
    // caches its centre in page coordinates when created; created in a hidden tab or after any layout shift above
    // it, that centre is wrong and "forward" can come out as "backward".
    const mgr = window.nipplejs.create({ zone: zone.current, mode: 'dynamic', size: 170, color: accent, fadeTime: 120 });
    const cmd = { vx: 0, w: 0 };
    let timer = null;
    const push = () => session.send('manualDrive', [cmd.vx, cmd.w]).catch(() => halt());
    const halt = () => { clearInterval(timer); timer = null; session.driving = false; cmd.vx = 0; cmd.w = 0; setLive({ vx: 0, w: 0 }); };
    mgr.on('start', () => {
      if (!canRef.current) { toast.error(session.holding ? '先“进入手动遥控”，再在车上屏按启动' : '请先申请控制'); return; }
      session.driving = true; push(); timer = setInterval(push, 100);
    });
    mgr.on('move', (_, d) => {
      if (!timer) return;
      const sp = session.state.speed;
      cmd.vx = round2(d.vector.y * sp.limitMps);          // up = forward
      cmd.w = round2(-d.vector.x * sp.teleopRadps);       // left = turn left
      setLive({ vx: cmd.vx, w: cmd.w });
    });
    mgr.on('end', () => { if (timer) { halt(); push(); } });   // explicit zero: do not wait for the 0.3 s timeout

    // Keyboard (on-board screen / PC): hold arrows or WASD; releasing every key sends an explicit zero.
    const KEYS = { ArrowUp: [1, 0], KeyW: [1, 0], ArrowDown: [-1, 0], KeyS: [-1, 0],
                   ArrowLeft: [0, 1], KeyA: [0, 1], ArrowRight: [0, -1], KeyD: [0, -1] };
    const held = new Set();
    const typing = (e) => /^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName) || document.querySelector('dialog[open]');
    const fromKeys = () => {
      const sp = session.state.speed;
      let f = 0, t = 0;
      held.forEach((k) => { f += KEYS[k][0]; t += KEYS[k][1]; });
      cmd.vx = round2(Math.sign(f) * sp.limitMps); cmd.w = round2(Math.sign(t) * sp.teleopRadps);
      setLive({ vx: cmd.vx, w: cmd.w });
    };
    const down = (e) => {
      if (!KEYS[e.code] || !activeRef.current || typing(e)) return;
      e.preventDefault();
      if (e.repeat || held.has(e.code)) return;
      if (!canRef.current) { toast.error(session.holding ? '先“进入手动遥控”，再在车上屏按启动' : '请先申请控制'); return; }
      held.add(e.code); fromKeys();
      if (!timer) { session.driving = true; push(); timer = setInterval(push, 100); }
    };
    const up = (e) => {
      if (!held.delete(e.code)) return;
      if (held.size) { fromKeys(); return; }
      if (timer) { halt(); push(); }
    };
    const blur = () => { if (held.size) { held.clear(); if (timer) { halt(); push(); } } };
    window.addEventListener('keydown', down); window.addEventListener('keyup', up); window.addEventListener('blur', blur);
    return () => {
      window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); window.removeEventListener('blur', blur);
      const wasActive = Boolean(timer); halt(); if (wasActive) push(); mgr.destroy();
    };
  }, [session]);
  return html`
    <section class="card stack">
      <div class="row">
        <div class="readout"><b>${live.vx.toFixed(2)}</b><span>指令 m/s</span></div>
        <div class="readout"><b>${nav.command.linear.toFixed(2)}</b><span>实际 m/s</span></div>
        <div class="readout"><b>${live.w.toFixed(2)}</b><span>转向 rad/s</span></div>
      </div>
      <div class=${`joyzone ${canDrive ? '' : 'off'}`} ref=${zone} aria-label="摇杆：按住驾驶，松手即停">
        <div class="joy-hint"><${Icon} name="move" size=${30} /><span>在这里按住并拖动</span><span class="small">向上前进 · 向下后退 · 左右转向</span></div>
        ${!canDrive && html`<div class="joy-overlay">
          <${Icon} name="lock" size=${28} />
          <p>${!mine ? '请先申请控制' : nav.mcuState === 'IDLE' ? '点下面“进入手动遥控”，再在车上屏按启动' : nav.mcuState === 'ARMED' ? '已布防：在车上屏按“车上启动”' : nav.mcuState === 'LOCKED' ? '先人工清锁' : '导航中：先暂停再手动'}</p>
        </div>`}
      </div>
      <p class="muted small center">推满 = ${fmt.mps(speed.limitMps)}，转向 ${speed.teleopRadps.toFixed(2)} rad/s · 只前后和转向，不横移 · 松手即停 · 键盘：方向键或 WASD</p>
      <button type="button" disabled=${!mine || nav.mcuState !== 'IDLE'} onClick=${() => session.act('startManual')}><${Icon} name="gamepad-2" />进入手动遥控</button>
    </section>
    <section class="card stack">
      <h2><${Icon} name="gauge" size=${18} /> 最近 60 秒</h2>
      <${TrendChart} session=${session} />
    </section>`;
}

// ---------- speed tab ----------
function SpeedPanel({ session }) {
  const s = session.state, sp = s.speed, mine = session.holding;
  const [drag, setDrag] = useState(null);
  const shown = drag ?? sp.limitMps;
  const apply = async (v) => {
    setDrag(null);
    v = round2(Math.min(sp.ceilingMps, Math.max(sp.minMps, v)));
    if (!session.holding) { toast.error('请先申请控制'); return; }
    if (v > sp.confirmAboveMps) {
      const ok = await askConfirm({ title: `速度上限调到 ${fmt.mps(v)}？`, yes: '确认提速',
        text: '速度越高，停下需要的距离越长；现在没有物理急停。请确认周围没有人，随时能按锁停或关 EP 电源。' });
      if (!ok) return;
      if (await session.act('setSpeed', [v, 'high-speed-confirmed'])) toast.success(`速度上限 ${fmt.mps(v)}`);
    } else if (await session.act('setSpeed', [v])) toast.success(`速度上限 ${fmt.mps(v)}`);
  };
  const pct = Math.min(1, shown / sp.ceilingMps);
  return html`
    <section class="card stack">
      <div class="gauge" style=${{ '--p': pct }}>
        <div class="gauge-inner"><b>${shown.toFixed(2)}</b><span>m/s 速度上限</span></div>
      </div>
      <div class="presets">${PRESETS.filter((v) => v <= sp.ceilingMps + 1e-9).map((v) => html`
        <button type="button" disabled=${!mine} class=${`${Math.abs(v - sp.limitMps) < 1e-6 ? 'on' : ''} ${v > sp.confirmAboveMps ? 'fast' : ''}`}
          onClick=${() => apply(v)}>${v.toFixed(2)}</button>`)}</div>
      <input type="range" min=${sp.minMps} max=${sp.ceilingMps} step="0.05" value=${shown} disabled=${!mine} aria-label="速度上限"
        onInput=${(e) => setDrag(Number(e.target.value))} onChange=${(e) => apply(Number(e.target.value))} />
      <div class="row muted small"><span class="grow">${sp.minMps.toFixed(2)}</span><span>默认 ${sp.defaultMps.toFixed(2)}</span><span class="grow right">${sp.ceilingMps.toFixed(2)}</span></div>
      <ul class="notes muted small">
        <li>导航和手动都按这个上限走；底盘节点会再把一次关。</li>
        <li>超过 ${sp.confirmAboveMps.toFixed(1)} m/s 要二次确认；每次开机恢复默认。</li>
        <li>没有物理急停之前，有人在场时不要超过 0.5 m/s。</li>
      </ul>
    </section>`;
}

// ---------- event log ----------
const LOG_ICON = { lease: 'hand', speed: 'gauge', 'goal-proposed': 'radio', navigate: 'navigation', 'mcu-lock': 'lock',
                   pairing: 'smartphone', stop: 'octagon-x', 'lease-expired': 'wifi-off', control: 'check' };
// "control" events carry the gateway's action name.
const ACTION_TEXT = { clearFaults: '人工清锁', startManual: '进入手动遥控', pressStart: '车上启动', start: '滑动启动',
  plan: '规划路线', pause: '暂停（取消导航）', release: '交还控制', stop: '页面锁停', selectTarget: '选择目标',
  acceptGoal: '采纳语音助手的提议', openPairing: '开放手机配对', approvePairing: '允许手机配对', denyPairing: '拒绝手机配对',
  revokeDevice: '撤销已配对设备', setSpeed: '调整速度上限' };
const logText = (e) => (e.type === 'control' ? ACTION_TEXT[e.message] || e.message : e.message);
function EventLog({ session, active }) {
  const [log, setLog] = useState(null);
  useTicker(5000);
  useEffect(() => {
    if (!active) return undefined;
    const load = () => session.logs().then(setLog, () => {});
    load();
    const id = setInterval(load, 3000);
    return () => clearInterval(id);
  }, [active, session]);
  const ago = (ms) => {
    const s = Math.max(0, (log.nowMs - ms) / 1000);
    return s < 60 ? `${s.toFixed(0)} 秒前` : s < 3600 ? `${(s / 60).toFixed(0)} 分钟前` : `${(s / 3600).toFixed(1)} 小时前`;
  };
  return html`
    <section class="card stack">
      <h2><${Icon} name="scan" size=${18} /> 事件日志</h2>
      ${!log ? html`<p class="muted small">加载中…</p>` : log.logs.length === 0 ? html`<p class="muted small">暂无事件</p>` : html`
        <ol class="log">${[...log.logs].reverse().slice(0, 40).map((e) => html`
          <li><span class="log-icon"><${Icon} name=${LOG_ICON[e.type] || 'circle-alert'} size=${16} /></span>
            <span class="grow">${logText(e)}</span><span class="muted small nowrap">${ago(e.atMs)}</span></li>`)}</ol>`}
    </section>`;
}

// ---------- settings tab ----------
function ToolsPanel({ session, onSignOut, active }) {
  const s = session.state, mine = session.holding, controller = session.role === 'controller';
  const pairing = s.pairing;
  return html`
    ${controller && html`
      <section class="card stack">
        <h2><${Icon} name="smartphone" size=${18} /> 手机配对</h2>
        <div class="row"><span class="code grow">${pairing?.code || '——————'}</span>
          <button type="button" disabled=${!mine} onClick=${() => session.act('openPairing')}>开放配对 60 秒</button></div>
        ${(pairing?.requests || []).map((r) => html`
          <div class="item"><span class="grow">${r.device} 请求配对</span>
            <button type="button" disabled=${!mine} onClick=${() => session.act('denyPairing', [r.id])}>拒绝</button>
            <button type="button" class="primary" disabled=${!mine} onClick=${() => session.act('approvePairing', [r.id])}>允许</button></div>`)}
      </section>
      <section class="card stack">
        <h2><${Icon} name="wifi" size=${18} /> 已配对设备</h2>
        ${(s.devices || []).length ? s.devices.map((d) => html`
          <div class="item"><span class="grow">${d.name}<span class="muted small"> · ${Math.round(d.lastSeenAgoMs / 1000)} 秒前在线</span></span>
            <button type="button" disabled=${!mine} onClick=${() => session.act('revokeDevice', [d.id])}>撤销</button></div>`)
          : html`<p class="muted small">暂无</p>`}
      </section>`}
    ${s.mode === 'network-simulation' && controller && html`
      <section class="card stack"><h2><${Icon} name="zap" size=${18} /> 仿真</h2>
        <button type="button" onClick=${() => session.simPress().catch((e) => toast.error(e.message))}>模拟：车上启动按钮</button></section>`}
    <section class="card stack">
      <h2><${Icon} name="settings" size=${18} /> 本机</h2>
      <p class="muted small">身份：${controller ? '车上屏（可启动、可配对）' : '手机（不能启动）'} · ${s.mode === 'network-simulation' ? '仿真' : '实车'}</p>
      <button type="button" onClick=${onSignOut}><${Icon} name="log-out" />退出本机登录</button>
      <p class="muted small">车上屏 / 电脑快捷键：Esc 或空格 = 锁停；手动页按住方向键或 WASD 驾驶。</p>
    </section>
    <${EventLog} session=${session} active=${active} />`;
}

// ---------- shell ----------
const TABS_LEFT = [['nav', '导航', 'navigation'], ['drive', '手动', 'gamepad-2']];
const TABS_RIGHT = [['speed', '速度', 'gauge'], ['tools', '设置', 'settings']];

/** Keep the screen on while this device holds control (the browser only allows it on https / localhost). */
function useWakeLock(on) {
  useEffect(() => {
    if (!on || !navigator.wakeLock) return undefined;
    let lock = null, alive = true;
    const take = () => navigator.wakeLock.request('screen').then((l) => { if (alive) lock = l; else l.release(); }, () => {});
    take();
    const again = () => { if (!document.hidden) take(); };
    document.addEventListener('visibilitychange', again);
    return () => { alive = false; document.removeEventListener('visibilitychange', again); lock?.release().catch(() => {}); };
  }, [on]);
}

// The on-board screen normally shows the voice stage (a separate app on this board); it opens this page with
// #stage=<its URL>. Only a loopback http(s) origin is accepted, so the link cannot send anyone to another site.
const stageUrl = (() => {
  const loopback = (value) => {
    try {
      const u = new URL(value);
      return /^https?:$/.test(u.protocol) && ['127.0.0.1', 'localhost', '[::1]'].includes(u.hostname) ? `${u.origin}/` : null;
    } catch { return null; }
  };
  const m = /^#stage=(.+)$/.exec(location.hash);
  let url = m ? loopback(decodeURIComponent(m[1])) : null;
  try { if (url) sessionStorage.setItem('stageUrl', url); else url = loopback(sessionStorage.getItem('stageUrl') || ''); } catch { /* private mode */ }
  if (m) history.replaceState(null, '', location.pathname + location.search);
  return url;
})();

function Console({ session, onSignOut }) {
  useSession(session);
  const [tab, setTab] = useState('nav');
  const s = session.state;
  if (!s) return html`<div class="splash"><div class="spinner"></div><p>正在连接小车…</p></div>`;
  const mine = session.holding;
  useWakeLock(mine);
  const stop = async () => {
    buzz([60, 40, 60]);
    try { await session.lockStop(); toast.success('已锁停（软件锁停，不是实体急停）'); }
    catch (e) { toast.error(`锁停请求失败：${e.message}。请关闭 EP 电源！`); }
  };
  const stopRef = useRef(stop);
  stopRef.current = stop;
  useEffect(() => {
    // Esc or Space anywhere (except while typing or in a dialog): lock-stop. For the on-board screen and PCs.
    const key = (e) => {
      if ((e.code !== 'Escape' && e.code !== 'Space') || e.repeat) return;
      if (e.code === 'Space' && /^(INPUT|TEXTAREA|SELECT|BUTTON)$/.test(e.target?.tagName)) return;
      if (document.querySelector('dialog[open]')) return;
      e.preventDefault();
      stopRef.current();
    };
    window.addEventListener('keydown', key);
    return () => window.removeEventListener('keydown', key);
  }, []);
  const tabBtn = ([id, label, icon]) => html`
    <button type="button" class=${tab === id ? 'on' : ''} onClick=${() => setTab(id)} aria-current=${tab === id ? 'page' : null}>
      <${Icon} name=${icon} size=${22} /><span>${label}</span></button>`;
  return html`
    <header class="topbar">
      <div class="logo small"><${Icon} name="bot" size=${20} /></div>
      <b>八千代</b><span class=${`badge ${s.mode === 'network-simulation' ? 'sim' : 'real'}`}>${s.mode === 'network-simulation' ? '仿真' : '实车'}</span>
      <span class="grow"></span>
      ${stageUrl && html`<button type="button" class="ghost small" title="回到八千代舞台（会先交还控制）"
        onClick=${async () => { if (mine) await session.release().catch(() => {}); location.href = stageUrl; }}><${Icon} name="monitor" size=${16} />八千代</button>`}
      ${mine && html`<button type="button" class="ghost small" onClick=${() => session.release()}><${Icon} name="hand" size=${16} />交还控制</button>`}
      <span class=${`link ${session.online ? 'on' : 'off'}`} title=${session.online ? '已连接' : '连接中断'}><${Icon} name=${session.online ? 'wifi' : 'wifi-off'} size=${18} /></span>
    </header>
    <${ConnectionBanner} session=${session} />
    <${StatusStrip} s=${s} />
    <main class="content">
      <${NextStep} session=${session} setTab=${setTab} />
      <div class="panel" hidden=${tab !== 'nav'}><${NavPanel} session=${session} /></div>
      <div class="panel" hidden=${tab !== 'drive'}><${DrivePanel} session=${session} active=${tab === 'drive'} /></div>
      <div class="panel" hidden=${tab !== 'speed'}><${SpeedPanel} session=${session} /></div>
      <div class="panel" hidden=${tab !== 'tools'}><${ToolsPanel} session=${session} onSignOut=${onSignOut} active=${tab === 'tools'} /></div>
    </main>
    <nav class="tabbar">
      ${TABS_LEFT.map(tabBtn)}
      <button type="button" class="tab-stop" onClick=${stop} aria-label="锁停（Esc）"><span><${Icon} name="octagon-x" size=${30} /></span>锁停</button>
      ${TABS_RIGHT.map(tabBtn)}
    </nav>`;
}

function App() {
  const [token, setToken] = useState(store.get(TOKEN_KEY));
  const session = useMemo(() => token && new Session(token, {
    onSignedOut: () => { store.set(TOKEN_KEY, null); setToken(null); toast.error('登录已失效，请重新配对或输入令牌'); },
    onError: (e) => toast.error(e.message),
  }), [token]);
  useEffect(() => {
    if (!session) return undefined;
    session.start();
    return () => { session.release(); session.stopPolling(); };
  }, [session]);
  const signOut = () => { store.set(TOKEN_KEY, null); setToken(null); };
  return html`${session ? html`<${Console} session=${session} onSignOut=${signOut} />` : html`<${SignIn} onToken=${(t) => { store.set(TOKEN_KEY, t); setToken(t); }} />`}
    <${ConfirmHost} />`;
}

const root = document.getElementById('app');
root.replaceChildren();   // drop the static splash so Preact does not adopt (and later strand) it
render(html`<${App} />`, root);
